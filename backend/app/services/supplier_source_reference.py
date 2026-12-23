"""Cross-path physical order and parcel reference safety, without inventing legacy references."""
import unicodedata
from fastapi import HTTPException
from sqlalchemy import select,text
from sqlalchemy.exc import IntegrityError
from app.models.expected_delivery import SupplierSourceReference,ExpectedDelivery,ExpectedDeliveryReceipt
from app.models.procurement import PurchaseOrder,GoodsReceipt

def normalize(value):
    return unicodedata.normalize('NFKC',str(value or '')).strip().casefold()

def claim_reference(db,*,supplier_id,kind,reference,source_kind,source_id,allow_same=False):
    key=normalize(reference)
    if not key or len(key)>240:raise HTTPException(422,'Valid supplier reference required')
    if db.bind.dialect.name=='postgresql':db.execute(text('select pg_advisory_xact_lock(hashtext(:key))'),{'key':f'supplier-source:{supplier_id}:{kind}:{key}'})
    registered=db.scalar(select(SupplierSourceReference).where(SupplierSourceReference.supplier_id==supplier_id,SupplierSourceReference.reference_kind==kind,SupplierSourceReference.normalized_reference==key))
    if registered:
        if allow_same and registered.source_kind==source_kind and registered.source_id==source_id:return
        raise HTTPException(409,'Supplier reference already recorded; resolve existing order or delivery, do not record twice')
    # Include pre-feature rows not yet in the registry. Never infer an external ref from internal PO number.
    if kind=='order':
        prior=[('expected_delivery',i,r) for i,r in db.execute(select(ExpectedDelivery.id,ExpectedDelivery.order_reference).where(ExpectedDelivery.supplier_id==supplier_id)).all()]
        prior += [('purchase_order',i,r) for i,r in db.execute(select(PurchaseOrder.id,PurchaseOrder.external_order_reference).where(PurchaseOrder.supplier_id==supplier_id,PurchaseOrder.external_order_reference.is_not(None))).all()]
        for typ,i,r in prior:
            if (typ,i)!=(source_kind,source_id) and normalize(r)==key:raise HTTPException(409,'Supplier order reference already recorded')
    elif kind=='parcel':
        old=db.scalars(select(GoodsReceipt.delivery_reference).join(PurchaseOrder,PurchaseOrder.id==GoodsReceipt.purchase_order_id).where(PurchaseOrder.supplier_id==supplier_id,GoodsReceipt.delivery_reference.is_not(None))).all()
        expected=db.scalars(select(ExpectedDeliveryReceipt.parcel_reference).join(ExpectedDelivery,ExpectedDelivery.id==ExpectedDeliveryReceipt.delivery_id).where(ExpectedDelivery.supplier_id==supplier_id)).all()
        if any(normalize(r)==key for r in [*old,*expected]):raise HTTPException(409,'Supplier parcel reference already recorded')
    else:raise ValueError('Invalid source reference kind')
    # Flush under the same transaction as the caller's new record/stock; unique conflict is fail closed on SQLite too.
    try:
        db.add(SupplierSourceReference(supplier_id=supplier_id,reference_kind=kind,normalized_reference=key,source_kind=source_kind,source_id=source_id));db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,'Supplier reference already recorded')
