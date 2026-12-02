"""FEFO lot allocation for immediate POS components, in the sale transaction."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
from sqlalchemy import select
from app.models.inventory_operations import InventoryLot, LotBalance
from app.services.inventory import InventoryError, _balance


def allocate_sale_lots(db,entries):
    requirements=defaultdict(Decimal)
    for entry in entries:
        entry['lot_managed_externally']=True
        requirements[entry['item_id'],entry['location_id']]-=Decimal(entry['quantity'])
    evidence=[];today=datetime.now(ZoneInfo('Asia/Manila')).date()
    for (item_id,location_id),quantity in sorted(requirements.items()):
        physical=_balance(db,item_id,location_id)
        rows=db.execute(select(LotBalance,InventoryLot).join(InventoryLot,InventoryLot.id==LotBalance.lot_id).where(
            InventoryLot.item_id==item_id,LotBalance.location_id==location_id).order_by(InventoryLot.expiry_date.asc().nullslast(),InventoryLot.id).with_for_update()).all()
        if not rows:continue
        if sum((Decimal(b.quantity) for b,_ in rows),Decimal(0))!=Decimal(physical.quantity):
            raise InventoryError('POS component lot totals require reconciliation')
        remaining=quantity
        for balance,lot in rows:
            if lot.status!='active' or (lot.expiry_date and lot.expiry_date<today):continue
            take=min(max(Decimal(balance.quantity),Decimal(0)),remaining)
            if take:
                balance.quantity=Decimal(balance.quantity)-take;remaining-=take
                evidence.append({'item_id':item_id,'location_id':location_id,'lot_id':lot.id,'quantity':str(take)})
        if remaining:raise InventoryError('Insufficient usable, unexpired component lots for this sale')
    return evidence
