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
        soap=Item(sku="TESTSOAP",name="Soap",category_id=cat.id,base_unit_id=unit.id,default_location_id=loc.id,standard_cost=18,item_type_id="745a580c-c962-59e1-8fe4-9443026b5681",record_class_id="056d0a00-d73f-5579-aaff-176b6f6bd16e")
        towel=Item(sku="TESTTOWEL",name="Reusable towel",category_id=cat.id,base_unit_id=unit.id,default_location_id=loc.id,standard_cost=100)
        db.add_all([soap,towel]);db.flush()
        db.add_all([StockBalance(item_id=soap.id,location_id=loc.id,quantity=10,average_cost=18),StockBalance(item_id=soap.id,location_id=other.id,quantity=10,average_cost=18)])
        locid,otherid,itemid,blocked=loc.id,other.id,soap.id,towel.id;db.commit()
    config="/api/v1/room-usage-configuration"
    assert client.get(config).status_code==401
    login=client.post("/api/v1/auth/login",json={"email":"owner@example.com","password":"password123"})
    assert login.status_code==200,login.text
    auth={"Authorization":"Bearer "+login.json()["access_token"]}
    pconfig={"expected_revision":0,"enabled":True,"location_id":locid,"item_ids":[itemid],"physical_location_and_consumables_verified":True}
    assert client.put(config,headers=auth,json={**pconfig,"item_ids":[blocked]}).status_code==422
    assert client.put(config,headers=auth,json={**pconfig,"location_id":otherid}).status_code==422
    assert client.put(config,headers=auth,json={**pconfig,"physical_location_and_consumables_verified":False}).status_code==422
    assert client.put(config,headers=auth,json=pconfig).status_code==200
    assert client.put(config,headers=auth,json=pconfig).status_code==409
    assert client.get(config,headers=auth).json()["revision"]==1
    client.cookies.clear()
    key={"X-Integration-API-Key":"X"*32}
    base="/api/v1/integrations/room-usage"
    p={"turnover_id":12,"room_id":5,"service_date":"2026-12-24","cycle":1,"operations_user_id":3,"operations_user_name":"Room cleaner","approved_by_id":4,"approved_by_name":"Housekeeping lead","approved_by_role":"lead","configuration_revision":1,"lines":[{"item_id":itemid,"quantity":"3"}]}
    assert client.post(base+"/catalog").status_code==401
    response=client.post(base+"/catalog",headers=key)
    assert response.status_code==200,response.text
    assert response.json()=={"configuration_revision":1,"location":"HK","items":[{"id":itemid,"name":"Soap","unit":"PC","precision":0,"lot_required":False,"lots":[]}]}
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

    extra={**p,"usage_revision":2,"mode":"additional","reason":"Extra actual cleaning","original_record_id":first["record_id"],"lines":[{"item_id":itemid,"quantity":"2"}]}
    additional=issue(extra,200);assert issue(extra,200)==additional
    returned={**p,"usage_revision":3,"mode":"return","approved_by_role":"owner","reason":"Unused soap physically returned","original_record_id":first["record_id"],"lines":[{"item_id":itemid,"quantity":"1"}]}
    ret=issue(returned,200);assert issue(returned,200)==ret
    issue({**returned,"usage_revision":4,"lines":[{"item_id":itemid,"quantity":"5"}]},409)
    # Calibrate revision 2: old exact replay is still acknowledged, new stale commands blocked.
    assert client.put(config,headers=auth,json={**pconfig,"expected_revision":1}).status_code==200
    assert issue(p,200)==first
    issue({**p,"turnover_id":14},409)
    p={**p,"configuration_revision":2}
    from app.models.inventory_operations import InventoryLot,LotBalance
    with SessionLocal() as db:
        lot=InventoryLot(item_id=itemid,lot_number="SYNTHETIC-LOT")
        db.add(lot);db.flush();lotid=lot.id;db.add(LotBalance(lot_id=lot.id,location_id=locid,quantity=5));db.commit()
    issue({**p,"turnover_id":14},409)
    with SessionLocal() as db:
        assert db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==itemid,StockBalance.location_id==locid))==Decimal(5)
        assert db.scalar(select(LotBalance.quantity))==Decimal(5)

    actual={**p,"turnover_id":14,"lines":[{"item_id":itemid,"quantity":"2","lot_id":lotid}]}
    posted=issue(actual,200);assert issue(actual,200)==posted
    ret={**actual,"usage_revision":2,"mode":"return","approved_by_role":"owner","reason":"Unused sealed amenity returned","original_record_id":posted["record_id"],"lines":[{"item_id":itemid,"quantity":"1","lot_id":lotid}]}
    assert issue(ret,200)==issue(ret,200)
    with SessionLocal() as db:
        assert db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==itemid,StockBalance.location_id==locid))==Decimal(4)
        assert db.scalar(select(LotBalance.quantity))==Decimal(4)

    worker={**actual,"turnover_id":15,"approved_by_role":"housekeeper","approved_by_id":3,
            "approved_by_name":"Room cleaner","lines":[{**actual["lines"][0],"unit":"PC"}]}
    issue({**worker,"approved_by_id":4},403)
    issue({**worker,"mode":"return"},403)
    for qty,unit,status in [("5","PC",409),("1.5","PC",422),("1","KG",409)]:
        issue({**worker,"lines":[{**worker["lines"][0],"quantity":qty,"unit":unit}]},status)
    receipt=issue(worker,200)
    assert issue(worker,200)==receipt
    issue({**worker,"lines":[{**worker["lines"][0],"quantity":"1"}]},409)
    with SessionLocal() as db:
        assert db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==itemid,StockBalance.location_id==locid))==2
        assert db.scalar(select(LotBalance.quantity))==2
        assert json.loads(db.get(StockDocument,receipt["record_id"]).notes)["approved_by_role"]=="housekeeper"
