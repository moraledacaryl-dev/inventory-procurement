from datetime import datetime, timezone
import uuid
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import mapped_column, Mapped
from app.db.base import Base

def uid():return str(uuid.uuid4())
def now():return datetime.now(timezone.utc)
class OperationsStockRequestGrant(Base):
    __tablename__='operations_stock_request_grants'
    __table_args__=(UniqueConstraint('operations_user_id','location_id',name='uq_ops_stock_request_grant'),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    operations_user_id:Mapped[int]=mapped_column(Integer,index=True)
    location_id:Mapped[str]=mapped_column(String(36),ForeignKey('locations.id'),index=True)
    department_name:Mapped[str]=mapped_column(String(100))
    display_name:Mapped[str]=mapped_column(String(120))
    enabled:Mapped[bool]=mapped_column(Boolean,default=False)
    revision:Mapped[int]=mapped_column(Integer,default=1)
    updated_by_user_id:Mapped[str]=mapped_column(String(36),ForeignKey('users.id'))
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now,onupdate=now)
