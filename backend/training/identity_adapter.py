"""Private mapping for the older training schema. Never change shared item metadata."""
import re
import unicodedata
from sqlalchemy import Column, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Session
from sqlalchemy.pool import StaticPool
from app.db.base import Base
from app.models.classification import OperationalDimension
from app.models.inventory import Item as LegacyItem, UnitOfMeasure


def normalized_name(value: str) -> str:
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


class PracticeBase(DeclarativeBase):
    pass


# The private database holds only purchased sample ingredients.
for table in Base.metadata.tables.values():
    table.to_metadata(PracticeBase.metadata)


class Item(PracticeBase):
    __table__ = PracticeBase.metadata.tables[LegacyItem.__tablename__]
    __table__.append_column(Column("material_kind", String(32), nullable=False))


def new_database():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    PracticeBase.metadata.create_all(engine)
    with Session(engine) as db:
        for kind, code, behavior in (("workspace", "fnb", "fnb"),
                                     ("record_class", "consumable", "stock_consumable"),
                                     ("item_type", "ingredient", "ingredient")):
            db.add(OperationalDimension(id=code, name=code, dimension_type=kind, code=code,
                behavior_key=behavior, workspace_id="fnb" if kind == "item_type" else None,
                parent_id="consumable" if kind == "item_type" else None))
        db.add_all([UnitOfMeasure(code=unit, name=unit) for unit in ("G", "ML")])
        db.commit()
    return engine
