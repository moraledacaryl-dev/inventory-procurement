from sqlalchemy import Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class KitchenPlaybook(Base):
    """Owner-published reading reference, never a production formula."""
    __tablename__ = "kitchen_playbooks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    edition: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON)
