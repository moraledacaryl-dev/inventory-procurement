"""Preserve a populated 0040 requisition, lines and dependent quote on SQLite and hosted PostgreSQL."""
import os,sys,subprocess,uuid
from pathlib import Path
from sqlalchemy import text
from app.db.session import engine

SEED=r'''
from datetime import datetime,timezone
from uuid import uuid4
from sqlalchemy import MetaData,Table
from app.db.session import SessionLocal
from app.models import User,Category,UnitOfMeasure,Location,Item,Supplier
from app.core.security import hash_password
with SessionLocal() as d:
 u=User(email='migration-legacy@example.com',full_name='Migration fixture',role='owner',password_hash=hash_password('password123'));c=Category(name='Migration fixture category');l=Location(code='MIG-SR-L',name='Migration store');unit=UnitOfMeasure(code='MIG-SR-U',name='Piece');sup=Supplier(code='MIG-SR-S',name='Migration supplier');d.add_all([u,c,l,unit,sup]);d.flush();i=Item(sku='MIG-SR-I',name='Migration fixture item',category_id=c.id,base_unit_id=unit.id);d.add(i);d.flush()
 def insert(table,**values):d.execute(Table(table,MetaData(),autoload_with=d.connection()).insert().values(**values))
 pr,quote=str(uuid4()),str(uuid4());now=datetime.now(timezone.utc)
 insert('purchase_requisitions',id=pr,requisition_number='MIG-SR-PR',department='Migration fixture',location_id=l.id,status='submitted',requested_by_user_id=u.id,created_at=now)
 insert('purchase_requisition_lines',id=str(uuid4()),requisition_id=pr,item_id=i.id,quantity=2,estimated_unit_cost=7)
 insert('supplier_quotations',id=quote,quotation_number='MIG-SR-Q',requisition_id=pr,supplier_id=sup.id,delivery_days=0,payment_terms_days=0,status='submitted',created_at=now)
 insert('supplier_quotation_lines',id=str(uuid4()),quotation_id=quote,item_id=i.id,quantity=2,unit_price=7);d.commit()
'''
VERIFY=r'''
from sqlalchemy import text
from app.db.session import SessionLocal
from app.models.procurement import PurchaseRequisition,SupplierQuotation
with SessionLocal() as d:
 row=d.query(PurchaseRequisition).filter_by(requisition_number='MIG-SR-PR').one();assert row.requested_by_user_id and row.operations_requester_id is None;assert len(row.lines)==1 and row.lines[0].quantity==2 and row.lines[0].estimated_unit_cost==7
 q=d.query(SupplierQuotation).filter_by(quotation_number='MIG-SR-Q').one();assert q.requisition_id==row.id and len(q.lines)==1
 if d.bind.dialect.name=='sqlite':assert d.execute(text('PRAGMA foreign_key_check')).fetchall()==[]
'''

def test_populated_stock_request_migration(tmp_path):
    env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'};schema=None;root=Path(__file__).resolve().parents[1]
    # The normal CI job already migrates the real PostgreSQL test service from
    # a populated historical migration. This second test uses its own schema
    # to prove specifically that the new requester constraint retains PR/quote.
    if engine.dialect.name=='postgresql':
        schema='ops_stock_migration_'+uuid.uuid4().hex
        with engine.begin() as connection:connection.execute(text(f'CREATE SCHEMA {schema}'))
        env['PGOPTIONS']='-c search_path='+schema
    else:env['DATABASE_URL']='sqlite:///'+str(tmp_path/'ops_stock_request_migration.sqlite')
    def run(*args):
        result=subprocess.run([sys.executable,*args],cwd=root,env=env,capture_output=True,text=True,timeout=150);assert result.returncode==0,result.stdout+'\n'+result.stderr
    try:
        run('-m','alembic','upgrade','0040_purchase_review_controls')
        run('-c',SEED)
        run('-m','alembic','upgrade','0041_operations_stock_requests')
        run('-c',VERIFY)
    finally:
        if schema:
            with engine.begin() as connection:connection.execute(text(f'DROP SCHEMA {schema} CASCADE'))


def test_offline_sqlite_stock_request_migration_preserves_schema_and_records(tmp_path):
    """The CI --sql path must produce executable SQL, not skip constraints."""
    import sqlite3
    db=tmp_path/'ops_stock_request_offline.sqlite'
    env={**os.environ,'DATABASE_URL':'sqlite:///'+str(db),'PYTHONDONTWRITEBYTECODE':'1'}
    root=Path(__file__).resolve().parents[1]
    def run(*args):
        result=subprocess.run([sys.executable,*args],cwd=root,env=env,capture_output=True,text=True,timeout=150)
        assert result.returncode==0,result.stdout+'\n'+result.stderr
        return result.stdout
    # Check the exact full offline command in CI as well as applying just
    # our generated revision to the populated legacy database.
    assert 'ck_pr_named_requester' in run('-m','alembic','upgrade','head','--sql')
    run('-m','alembic','upgrade','0040_purchase_review_controls')
    run('-c',SEED)
    sql=run('-m','alembic','upgrade','0040_purchase_review_controls:head','--sql')
    with sqlite3.connect(db) as connection:
        connection.executescript(sql)
        assert connection.execute('PRAGMA foreign_key_check').fetchall()==[]
        indexes=connection.execute('PRAGMA index_list(purchase_requisitions)').fetchall()
        assert {'ix_purchase_requisitions_location_id','ix_purchase_requisitions_operations_requester_id'} <= {row[1] for row in indexes}
        assert any(row[2] and connection.execute(f'PRAGMA index_info({row[1]})').fetchall()[0][2]=='requisition_number' for row in indexes)
        assert {row[3] for row in connection.execute('PRAGMA foreign_key_list(purchase_requisitions)')}=={'location_id','requested_by_user_id','approved_by_user_id'}
        import pytest
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE purchase_requisitions SET requested_by_user_id=NULL WHERE requisition_number='MIG-SR-PR'")
    run('-c',VERIFY)
