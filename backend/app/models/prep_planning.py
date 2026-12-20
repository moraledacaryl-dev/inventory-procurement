from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PrepBaseline(Base):
    __tablename__ = "prep_baselines"

    code: Mapped[str] = mapped_column(String(60), primary_key=True)
    edition: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON)


class PrepObservation(Base):
    __tablename__ = "prep_observations"
    __table_args__ = (
        Index("ix_prep_observations_code_created", "code", "created_at"),
        UniqueConstraint("location_id", "batch_key", name="uq_prep_location_batch"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(60))
    edition: Mapped[str] = mapped_column(String(60))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.id"))
    batch_key: Mapped[str] = mapped_column(String(60))
    actor: Mapped[str] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSON)


class PrepReviewReceipt(Base):
    """Acknowledge exactly one observation without authorizing stock posting."""
    __tablename__ = "prep_review_receipts"

    observation_id: Mapped[str] = mapped_column(ForeignKey("prep_observations.id"), primary_key=True)
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reviewer: Mapped[str] = mapped_column(String(150))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(String(500), default="")


class PrepCorrectionRequest(Base):
    __tablename__ = "prep_correction_requests"

    observation_id: Mapped[str] = mapped_column(ForeignKey("prep_observations.id"), primary_key=True)
    requested_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    requester: Mapped[str] = mapped_column(String(150))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(String(500))


class PrepCorrectionRevision(Base):
    __tablename__ = "prep_correction_revisions"

    observation_id: Mapped[str] = mapped_column(ForeignKey("prep_correction_requests.observation_id"), primary_key=True)
    submitted_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    submitter: Mapped[str] = mapped_column(String(150))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSON)


class PrepProductionDraft(Base):
    """Non-posting handoff, uniquely anchored to a reviewed physical prep log."""
    __tablename__ = "prep_production_drafts"

    observation_id: Mapped[str] = mapped_column(ForeignKey("prep_review_receipts.observation_id"), primary_key=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    creator: Mapped[str] = mapped_column(String(150))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
