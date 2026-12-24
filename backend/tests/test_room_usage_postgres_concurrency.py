"""Runs against CI postgres service, never a live database. SQLite is intentionally skipped."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import threading
import pytest
from sqlalchemy import select, event
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import SessionLocal,engine
from app.models import Category,Item,Location,UnitOfMeasure,StockBalance,StockDocument,User
from app.models.inventory_operations import InventoryLot,LotBalance
from app.models.room_usage import RoomUsageConfiguration

@pytest.fixture
def bounded_pg_transactions():
    # Test-only timeouts apply to each transaction on every worker's independent
    # session. A regression must fail rather than wait indefinitely on a lock.
    def after_begin(session, transaction, connection):
        connection.exec_driver_sql("SET LOCAL lock_timeout = '8s'")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
    event.listen(SessionLocal, "after_begin", after_begin)
    try:
        yield
    finally:
        event.remove(SessionLocal, "after_begin", after_begin)

@pytest.mark.skipif(engine.dialect.name!="postgresql",reason="Requires real PostgreSQL transaction/advisory locking; backend-postgres CI runs this test")
def test_room_usage_serializes_competing_exact_lot_issues(client,monkeypatch,bounded_pg_transactions):
    monkeypatch.setenv("ROOM_USAGE_COMMAND_KEY","X"*32)
    with SessionLocal() as db:
        owner=db.scalar(select(User).where(User.role=="owner"))
        cat=Category(name="Room concurrency");unit=UnitOfMeasure(code="HKUNIT",name="Piece",precision=0)
        loc=Location(code="HKCONC",name="Housekeeping stock");db.add_all([cat,unit,loc]);db.flush()
        item=Item(sku="CONC-SOAP",name="Soap",category_id=cat.id,base_unit_id=unit.id,default_location_id=loc.id,item_type_id="745a580c-c962-59e1-8fe4-9443026b5681",record_class_id="056d0a00-d73f-5579-aaff-176b6f6bd16e")
        db.add(item);db.flush();lot=InventoryLot(item_id=item.id,lot_number="LOT-CONC");db.add(lot);db.flush()
        db.add_all([StockBalance(item_id=item.id,location_id=loc.id,quantity=10,average_cost=18),LotBalance(lot_id=lot.id,location_id=loc.id,quantity=10),RoomUsageConfiguration(revision=1,enabled=True,location_id=loc.id,item_ids=[item.id],authorized_by=owner.id)])
        iid,lid,lotid=item.id,loc.id,lot.id;db.commit()
    key={"X-Integration-API-Key":"X"*32};path="/api/v1/integrations/room-usage/issue"
    def body(turn,qty):
        return {"turnover_id":turn,"room_id":turn,"service_date":"2026-12-24","cycle":1,"operations_user_id":3,"operations_user_name":"Cleaner","approved_by_id":3,"approved_by_name":"Cleaner","approved_by_role":"housekeeper","configuration_revision":1,"lines":[{"item_id":iid,"lot_id":lotid,"quantity":str(qty),"unit":"HKUNIT"}]}
    def concurrent(first,second):
        barrier=threading.Barrier(2)
        def submit(payload):
            worker=TestClient(app)
            try:
                barrier.wait(timeout=10)
                return worker.post(path,json=payload,headers=key)
            finally:
                worker.close()
        pool=ThreadPoolExecutor(max_workers=2)
        a=pool.submit(submit,first);b=pool.submit(submit,second)
        try:
            return a.result(timeout=25),b.result(timeout=25)
        finally:
            # If an HTTP stack regression occurs outside the bounded PG queries,
            # don't defeat the deadline by calling context-manager shutdown(wait=True).
            pool.shutdown(wait=False,cancel_futures=True)
    a,b=concurrent(body(1,2),body(1,2));assert a.status_code==b.status_code==200
    assert a.json()==b.json()
    a,b=concurrent(body(2,1),body(2,2));assert sorted([a.status_code,b.status_code])==[200,409]
    winning_body=body(2,1 if a.status_code==200 else 2)
    assert client.post(path,json=winning_body,headers=key).status_code==200
    with SessionLocal() as db:
        remaining=Decimal(db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==iid,StockBalance.location_id==lid)))
        assert remaining in (Decimal(6),Decimal(7))
        assert db.scalar(select(LotBalance.quantity).where(LotBalance.lot_id==lotid))==remaining
    # Two different turnover keys compete for all remaining stock. Exactly one wins.
    a,b=concurrent(body(3,remaining),body(4,remaining));assert sorted([a.status_code,b.status_code])==[200,409]
    winner=body(3 if a.status_code==200 else 4,remaining)
    result=client.post(path,json=winner,headers=key);assert result.status_code==200
    assert result.json()==(a.json() if a.status_code==200 else b.json())
    with SessionLocal() as db:
        assert db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==iid,StockBalance.location_id==lid))==0
        assert db.scalar(select(LotBalance.quantity).where(LotBalance.lot_id==lotid))==0
        assert len(db.scalars(select(StockDocument)).all())==3
