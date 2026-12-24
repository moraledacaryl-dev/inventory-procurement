"""Owner-maintained request eligibility; never an inventory quantity or location."""
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class RequestDepartmentAssignment(Base):
    __tablename__ = "request_department_assignments"
    item_id: Mapped[str] = mapped_column(String(36), ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    department: Mapped[str] = mapped_column(String(32), primary_key=True)
