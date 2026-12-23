import json
from decimal import Decimal
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models import Category, Item, Location, UnitOfMeasure, StockBalance, StockDocument

def test_room_usage(client, monkeypatch):
    monkeypatch.setenv("ROOM_USAGE_COMMAND_KEY", "X"*32)
    with SessionLocal() as db:
        cat=Category(name="Room supplies");unit=UnitOfMeasure(code="PC",name="Piece",precision=0)
        loc=Location(code="HKTEST",name="HK");other=Location(code="KTEST",name="Kitchen")
        db.add_all([cat,unit,loc,other]);db.flush()
        soap=Item(sku="TESTSOAP",name="Soap",category_id=cat.id,base_unit_id=unit.id,default_location_id=loc.id,standard_cost=18)
        towel=Item(sku="TESTTOWEL",name="Reusable towel",category_id=cat.id,base_unit_id=unit.id,default_location_id=loc.id,standard_cost=100)
        db.add_all([soap,towel]);db.flush()
        db.add_all([StockBalance(item_id=soap.id,location_id=loc.id,quantity=10,average_cost=18),StockBalance(item_id=soap.id,location_id=other.id,quantity=10,average_cost=18)])
        locid,otherid,itemid,blocked=loc.id,other.id,soap.id,towel.id;db.commit()
    monkeypatch.setenv("ROOM_USAGE_APPROVED_CONSUMABLES_JSON",json.dumps({"location_id":locid,"item_ids":[itemid]}))
    key={"X-Integration-API-Key":"X"*32}
    base="/api/v1/integrations/room-usage"
    p={"turnover_id":12,"room_id":5,"service_date":"2026-12-24","cycle":1,"operations_user_id":3,"operations_user_name":"Room cleaner","approved_by_id":4,"approved_by_name":"Housekeeping lead","lines":[{"item_id":itemid,"quantity":"3"}]}
    assert client.post(base+"/catalog").status_code==401
    response=client.post(base+"/catalog",headers=key)
    assert response.status_code==200,response.text
    assert response.json()=={"location":"HK","items":[{"id":itemid,"name":"Soap","unit":"PC"}]}
    def issue(payload,status):
        response=client.post(base+"/issue",headers=key,json=payload)
        assert response.status_code==status,response.text
        return response.json()
    issue({**p,"approved_by_id":3},403)
    issue({**p,"lines":[{"item_id":blocked,"quantity":"1"}]},422)
    issue({**p,"lines":[{"item_id":itemid,"quantity":".5"}]},422)
    issue({**p,"lines":[{"item_id":itemid,"quantity":"11"}]},409)
    first=issue(p,200);assert set(first)=={"status","record_id"}
    assert issue(p,200)==first
    issue({**p,"lines":[{"item_id":itemid,"quantity":"1"}]},409)
    issue({**p,"turnover_id":13,"cycle":2,"lines":[{"item_id":itemid,"quantity":"1"}]},200)
    with SessionLocal() as db:
        assert db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==itemid,StockBalance.location_id==locid))==Decimal(6)
        assert db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==itemid,StockBalance.location_id==otherid))==Decimal(10)
        docs=db.scalars(select(StockDocument)).all()
        assert len(docs)==2
        for doc in docs:
            assert json.loads(doc.notes)["approved_by_id"]==4

    from app.models.inventory_operations import InventoryLot,LotBalance
    with SessionLocal() as db:
        lot=InventoryLot(item_id=itemid,lot_number="SYNTHETIC-LOT")
        db.add(lot);db.flush();db.add(LotBalance(lot_id=lot.id,location_id=locid,quantity=6));db.commit()
    issue({**p,"turnover_id":14},409)
    with SessionLocal() as db:
        assert db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==itemid,StockBalance.location_id==locid))==Decimal(6)
        assert db.scalar(select(LotBalance.quantity))==Decimal(6)
