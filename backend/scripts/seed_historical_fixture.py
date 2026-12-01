"""Seed the CI historical schema without selecting columns added in later releases.

Only the synthetic seed_demo data is used. Production must use normal catalogue
and opening workflows. Reflection is deliberately limited to migration fixtures.
"""
import sys
from pathlib import Path
from types import SimpleNamespace
from sqlalchemy import MetaData, Table, select
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import seed_demo


def reflected_get_or_create(db,model,lookup,defaults=None):
    table=Table(model.__tablename__,MetaData(),autoload_with=db.connection())
    row=db.execute(select(table).filter_by(**lookup)).mappings().first()
    if row:return SimpleNamespace(**row),False
    values={**lookup,**(defaults or {})}
    for column in model.__table__.columns:
        if column.name in table.c and column.name not in values and column.default is not None:
            default=column.default
            values[column.name]=default.arg(None) if default.is_callable else default.arg
    values={key:value for key,value in values.items() if key in table.c}
    db.execute(table.insert().values(**values))
    row=db.execute(select(table).filter_by(**lookup)).mappings().one()
    return SimpleNamespace(**row),True


if __name__=='__main__':
    seed_demo.get_or_create=reflected_get_or_create
    seed_demo.main()
