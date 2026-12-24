"""Atomic actual-yield execution using the existing stock/lot ledgers."""
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
from zoneinfo import ZoneInfo
from sqlalchemy import select
from app.models.inventory import Item, UnitOfMeasure, StockMovement
from app.models.inventory_operations import InventoryLot, LotBalance
from app.models.production import ProductionLotMovement
from app.services.count_entry import checked_quantity, count_unit_choices
from app.services.inventory import InventoryError, _balance, post_document
from app.services.material_bom import physical_requirements
from app.services.ingredient_identity_import import is_identity_only_item


def fingerprint(payload):
    def normalize(value):
        if isinstance(value,Decimal):return str(value.normalize())
        if isinstance(value,(date,datetime)):return value.isoformat()
        if isinstance(value,dict):return {k:normalize(v) for k,v in sorted(value.items())}
        if isinstance(value,list):return [normalize(v) for v in value]
        return value
    data=payload.model_dump(warnings=False)
    data['materials']=sorted(data['materials'],key=lambda row:row['item_id'])
    for material in data['materials']:material['lots']=sorted(material['lots'],key=lambda row:row['lot_id'])
    data['co_products']=sorted(data['co_products'],key=lambda row:row['item_id'])
    return hashlib.sha256(json.dumps(normalize(data),sort_keys=True).encode()).hexdigest()


def validate_co_products(db, output_id, products, ingredients):
    values=[p.model_dump(mode='json') if hasattr(p,'model_dump') else p for p in products]
    ids=[p['item_id'] for p in values]
    if len(ids)!=len(set(ids)) or output_id in ids or set(ids).intersection(ingredients):
        raise InventoryError('Co-products must be distinct outputs and cannot also be inputs')
    if sum((Decimal(p['cost_share']) for p in values),Decimal(0))>=1:
        raise InventoryError('Co-product cost shares must leave a positive share for the primary output')
    for item_id in ids:
        item=db.get(Item,item_id)
        if not item or not item.is_active or not item.track_stock:
            raise InventoryError('Co-products require active physical stock items')
    return values


def in_base_unit(db,item,quantity,unit_id):
    if unit_id and unit_id!=item.base_unit_id:
        choice=next((c for c in count_unit_choices(db,[item])[item.id] if c['unit_id']==unit_id),None)
        if not choice:raise InventoryError('No verified compatible item conversion for this unit')
        quantity*=Decimal(choice['multiplier'])
    checked_quantity(quantity,db.get(UnitOfMeasure,item.base_unit_id).precision)
    return quantity


def consume_lots(db,batch,item,quantity,allocations):
    rows=db.execute(select(LotBalance,InventoryLot).join(InventoryLot,InventoryLot.id==LotBalance.lot_id).where(
        InventoryLot.item_id==item.id,LotBalance.location_id==batch.location_id).order_by(InventoryLot.id).with_for_update()).all()
    if not rows and not allocations:return []
    if sum((Decimal(b.quantity) for b,_ in rows),Decimal(0))!=Decimal(_balance(db,item.id,batch.location_id).quantity):
        raise InventoryError('Lot and physical stock totals differ; reconcile before production')
    if sum((Decimal(a.quantity) for a in allocations),Decimal(0))!=quantity:
        raise InventoryError('Explicit input lot allocations must equal actual base-unit consumption')
    if len({a.lot_id for a in allocations})!=len(allocations):raise InventoryError('Duplicate input lot allocation')
    by_id={lot.id:(balance,lot) for balance,lot in rows};details=[]
    today=datetime.now(ZoneInfo('Asia/Manila')).date()
    for allocation in sorted(allocations,key=lambda a:a.lot_id):
        pair=by_id.get(allocation.lot_id)
        if not pair:raise InventoryError('Input lot does not belong to this item and location')
        balance,lot=pair
        if lot.status!='active' or (lot.expiry_date and lot.expiry_date<today):
            raise InventoryError('Expired, held or quarantined lots cannot enter production')
        amount=checked_quantity(Decimal(allocation.quantity))
        if amount<=0 or Decimal(balance.quantity)<amount:raise InventoryError('Insufficient input lot quantity')
        balance.quantity=Decimal(balance.quantity)-amount
        details.append({'lot_id':lot.id,'quantity':str(amount),'lot_number':lot.lot_number})
    return details


def receive_lot(db,batch,item,output,cost):
    if item.material_kind=='semi_finished' and (not output.lot_number or not output.manufactured_date or not output.expiry_date):
        raise InventoryError('Prepared stock requires a batch label, actual manufacture date and verified expiry date')
    if not output.lot_number:
        if output.manufactured_date or output.expiry_date:raise InventoryError('Dates require an output lot number')
        return None
    if not output.manufactured_date or (output.expiry_date and output.expiry_date<output.manufactured_date):
        raise InventoryError('Output lot dates are incomplete or inconsistent')
    if db.scalar(select(InventoryLot.id).where(InventoryLot.item_id==item.id,InventoryLot.lot_number==output.lot_number)):
        raise InventoryError('Output lot label already exists; do not pool production batches')
    lot=InventoryLot(item_id=item.id,lot_number=output.lot_number,manufactured_date=output.manufactured_date,expiry_date=output.expiry_date,status='active')
    db.add(lot);db.flush()
    quantity=Decimal(output.quantity)-Decimal(output.waste_quantity)
    db.add(LotBalance(lot_id=lot.id,location_id=batch.location_id,quantity=quantity))
    db.add(ProductionLotMovement(batch_id=batch.id,lot_id=lot.id,location_id=batch.location_id,quantity=quantity,unit_cost=cost))
    return {'lot_id':lot.id,'lot_number':lot.lot_number,'manufactured_date':str(lot.manufactured_date),
            'expiry_date':str(lot.expiry_date) if lot.expiry_date else None,'unit_cost':str(cost)}


def execute_actual(db,batch,recipe,payload,actor_id,main_output):
    requirements=physical_requirements(db,recipe,batch.planned_quantity)
    supplied={m.item_id:m for m in payload.materials}
    if len(supplied)!=len(payload.materials) or set(supplied)!=set(requirements):
        raise InventoryError('Provide each immediate physical material exactly once, including expanded non-stocked components')
    shares=validate_co_products(db,recipe.output_item_id,recipe.co_products,set(requirements))
    expected={p['item_id']:Decimal(p['cost_share']) for p in shares}
    if len({o.item_id for o in payload.co_products})!=len(payload.co_products) or {o.item_id for o in payload.co_products}!=set(expected):
        raise InventoryError('Actual co-products must match the approved recipe outputs exactly')
    outputs=[main_output,*payload.co_products]
    keys={(i,batch.location_id) for i in set(requirements)|{o.item_id for o in outputs}}
    balances={key:_balance(db,*key) for key in sorted(keys)}
    entries=[];materials=[];total=Decimal(0)
    for item_id in sorted(requirements):
        material=supplied[item_id];item=db.get(Item,item_id)
        quantity=in_base_unit(db,item,Decimal(material.actual_quantity),material.unit_id)
        if quantity<=0:raise InventoryError('Physical recipe inputs require positive actual consumption')
        if quantity>Decimal(balances[item_id,batch.location_id].quantity):
            raise InventoryError('Insufficient physical material stock; reconcile through an authorized adjustment first')
        cost=Decimal(balances[item_id,batch.location_id].average_cost)
        if is_identity_only_item(item) and cost<=0:
            raise InventoryError('Ingredient cost not verified; record a positive verified stock receipt before consumption.')
        if cost==0 and not material.zero_cost_evidence:
            raise InventoryError('Material valuation is unknown; verify its receipt cost or document an actual zero-cost reason')
        lots=consume_lots(db,batch,item,quantity,material.lots)
        for lot in lots:
            db.add(ProductionLotMovement(batch_id=batch.id,lot_id=lot['lot_id'],location_id=batch.location_id,quantity=-Decimal(lot['quantity']),unit_cost=cost))
        total+=quantity*cost
        entries.append({'item_id':item_id,'location_id':batch.location_id,'quantity':-quantity,'unit_cost':cost,'reason':'production actual consumption','lot_managed_externally':True})
        materials.append({'item_id':item_id,'planned_quantity':str(requirements[item_id]),'actual_quantity':str(quantity),
            'quantity_variance':str(quantity-requirements[item_id]),'unit_cost':str(cost),'actual_cost':str(quantity*cost),'lots':lots})
        materials[-1]['zero_cost_evidence']=material.zero_cost_evidence
    expected[recipe.output_item_id]=1-sum(expected.values(),Decimal(0))
    output_details=[]
    for output in outputs:
        item=db.get(Item,output.item_id)
        if not item or not item.is_active or not item.track_stock:raise InventoryError('Output must be active physical stock')
        precision=db.get(UnitOfMeasure,item.base_unit_id).precision
        quantity=checked_quantity(Decimal(output.quantity),precision);waste=checked_quantity(Decimal(output.waste_quantity),precision)
        if output.unit_id and output.unit_id!=item.base_unit_id:raise InventoryError('Output yield and waste must use the output item base unit')
        good=quantity-waste
        if good<=0:raise InventoryError('Output waste must be lower than total output')
        cost=total*expected[item.id]/good
        lot=receive_lot(db,batch,item,output,cost)
        entries.append({'item_id':item.id,'location_id':batch.location_id,'quantity':good,'unit_cost':cost,'reason':'production good output','lot_managed_externally':True})
        output_details.append({'item_id':item.id,'total_quantity':str(quantity),'good_quantity':str(good),
            'waste_quantity':str(waste),'allocated_cost_share':str(expected[item.id]),'allocated_cost':str(total*expected[item.id]),
            'cost_per_unit':str(cost),'lot':lot})
    document=post_document(db,kind='production',actor_id=actor_id,entries=entries,reference=batch.batch_number,
        notes=payload.notes or batch.notes,idempotency_key=f'production-execution:{batch.id}',commit=False)
    movement_values=db.scalars(select(StockMovement.book_value_delta).where(StockMovement.document_id==document.id)).all()
    rounding=sum((Decimal(value) for value in movement_values),Decimal(0))
    if abs(rounding)>Decimal('0.01'):
        raise InventoryError('Output unit-cost precision leaves a material valuation difference; review units and cost allocation before posting')
    good=Decimal(main_output.quantity)-Decimal(main_output.waste_quantity)
    return document,{'recipe_id':recipe.id,'recipe_version':recipe.version,'source_reference':recipe.source_reference,
        'formulation_role':recipe.formulation_role,'total_output_quantity':str(main_output.quantity),'good_output_quantity':str(good),
        'output_waste_quantity':str(main_output.waste_quantity),'yield_variance':str(good-Decimal(batch.planned_quantity)),
        'total_actual_cost':str(total),'cost_per_good_output_unit':str(total*expected[recipe.output_item_id]/good),
        'materials':materials,'outputs':output_details,'location_id':batch.location_id,
        'valuation_rounding_difference':str(rounding),
        'valuation_basis':'Weighted-average inventory materials; non-stocked utilities and overhead excluded'}
