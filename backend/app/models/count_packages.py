"""Reusable physical package measurements scoped to a SKU and location."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.inventory import uid, utcnow


class CountPackageProfile(Base):
    __tablename__ = "count_package_profiles"
    __table_args__ = (UniqueConstraint("item_id", "location_id", "label_key", name="uq_count_package_identity"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"))
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"))
    package_label: Mapped[str] = mapped_column(String(80))
    label_key: Mapped[str] = mapped_column(String(240))
    full_gross_g: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    label_net_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    label_net_unit: Mapped[str | None] = mapped_column(String(2))
    label_net_weight_g: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    empty_tare_g: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    density_g_per_ml: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    density_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    density_verified_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    source_count_id: Mapped[str] = mapped_column(ForeignKey("count_sessions.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
