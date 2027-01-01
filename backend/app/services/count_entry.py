"""Count-safe unit choices. Never infer density, pack size or edible yield."""
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.inventory import CountException, Item, UnitOfMeasure
from app.models.inventory_operations import UnitConversion
from app.models.audit_log import AuditLog

METRIC = {"G": ("mass", Decimal("1")), "KG": ("mass", Decimal("1000")),
          "ML": ("volume", Decimal("1")), "L": ("volume", Decimal("1000"))}


def check_count_actor(user_id: str, expected_actor: str | None) -> None:
    """An interactive count must not be attributed to a replacement employee.

    This is an additional stale-form guard; existing API clients may omit the
    header and continue using their independent authenticated bearer/session.
    """
    if expected_actor is not None and expected_actor != user_id:
        raise HTTPException(409, "Your signed-in account changed. Reopen Counts before saving.")


def has_pending_observations(db: Session, count_id: str) -> bool:
    return db.scalar(select(CountException.id).where(CountException.count_session_id == count_id,
                                                      CountException.status == "pending").limit(1)) is not None


def entered_by(db:Session,count_id:str,user_id:str)->bool:
    return db.scalar(select(AuditLog.id).where(AuditLog.entity_type=="count_session",
        AuditLog.entity_id==count_id,AuditLog.action.in_(["count.entries_saved", "count.exception_reported"]),AuditLog.actor_user_id==user_id).limit(1)) is not None


def count_unit_choices(db: Session, items: list[Item]) -> dict[str, list[dict]]:
    units = {u.id: u for u in db.scalars(select(UnitOfMeasure)).all()}
    conversions = db.scalars(select(UnitConversion).where(
        UnitConversion.item_id.in_([item.id for item in items]), UnitConversion.is_active.is_(True)
    )).all() if items else []
    result = {}
    for item in items:
        base = units[item.base_unit_id]
        base_metric = METRIC.get(base.code.upper())
        choices = {base.id: {"unit_id": base.id, "code": base.code, "multiplier": "1", "evidence": "item base unit"}}
        if base_metric:
            for unit in units.values():
                metric = METRIC.get(unit.code.upper())
                if unit.is_active and metric and metric[0] == base_metric[0]:
                    choices[unit.id] = {"unit_id": unit.id, "code": unit.code,
                                        "multiplier": str(metric[1] / base_metric[1]), "evidence": "exact metric conversion"}
        for conversion in conversions:
            if conversion.item_id != item.id or Decimal(conversion.multiplier) <= 0:
                continue
            if conversion.to_unit_id == base.id:
                source_id, factor = conversion.from_unit_id, Decimal(conversion.multiplier)
            elif conversion.from_unit_id == base.id:
                source_id, factor = conversion.to_unit_id, Decimal("1") / Decimal(conversion.multiplier)
            else:
                continue
            source = units[source_id]
            # Configured mass/volume or piece/mass conversions do not carry
            # density/yield evidence in this schema. Keep them out of counts.
            metric = METRIC.get(source.code.upper())
            if source_id in choices or not source.is_active or metric:
                continue
            if source.code.upper() in {"PC", "PCS", "EA", "EACH"} and base_metric:
                continue
            choices[source.id] = {"unit_id": source.id, "code": source.code, "multiplier": str(factor),
                                  "evidence": "existing item conversion; supervisor must verify pack label"}
        result[item.id] = list(choices.values())
    return result


def checked_quantity(value: Decimal | None, precision: int = 4) -> Decimal | None:
    if value is None:
        return None
    if not value.is_finite() or value < 0 or value >= Decimal("100000000000000"):
        raise ValueError("Count must be a finite nonnegative quantity below 100000000000000")
    if value != value.quantize(Decimal(1).scaleb(-min(precision, 4))):
        raise ValueError(f"Count exceeds the base unit precision ({min(precision, 4)} decimal places)")
    return value
