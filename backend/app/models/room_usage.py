from datetime import datetime
from sqlalchemy import Boolean,DateTime,ForeignKey,Integer,JSON,String
from sqlalchemy.orm import Mapped,mapped_column
from app.db.base import Base
from app.models.inventory import utcnow

class RoomUsageConfiguration(Base):
    """Immutable owner-approved calibration version. No stock posting by configuration."""
    __tablename__="room_usage_configurations"
    revision:Mapped[int]=mapped_column(Integer,primary_key=True,autoincrement=False)
    enabled:Mapped[bool]=mapped_column(Boolean,default=False)
    location_id:Mapped[str]=mapped_column(String(36),ForeignKey("locations.id"))
    item_ids:Mapped[list]=mapped_column(JSON)
    authorized_by:Mapped[str]=mapped_column(String(36),ForeignKey("users.id"))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
