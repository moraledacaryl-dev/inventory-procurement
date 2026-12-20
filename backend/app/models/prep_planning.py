from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PrepBaseline(Base):
    __tablename__ = "prep_baselines"

    code: Mapped[str] = mapped_column(String(60), primary_key=True)
    edition: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON)


class PrepObservation(Base):
    __tablename__ = "prep_observations"
    __table_args__ = (Index("ix_prep_observations_code_created", "code", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(60))
    edition: Mapped[str] = mapped_column(String(60))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"))
    actor: Mapped[str] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSON)
