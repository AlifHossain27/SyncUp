from sqlalchemy import Column, String, Text, DateTime, Enum, Integer, func
from sqlalchemy.dialects.postgresql import UUID
from app.db.database import Base
import uuid
import enum

class StatusEnum(str, enum.Enum):
    draft = "draft"
    published = "published"

class SendStatusEnum(str, enum.Enum):
    not_sent = "not_sent"
    sending = "sending"
    sent = "sent"
    failed = "failed"

class Newsletter(Base):
    __tablename__ = "newsletters"

    uuid = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, unique=True)
    title = Column(String, unique=True, nullable=False)
    content = Column(Text, nullable=False)
    status = Column(Enum(StatusEnum), default=StatusEnum.draft, nullable=False)
    slug = Column(String, unique=True, nullable=False)
    thumbnail = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    published_at = Column(DateTime(timezone=True), nullable=True)

    # Email send tracking
    send_status = Column(Enum(SendStatusEnum), default=SendStatusEnum.not_sent, nullable=False)
    total_recipients = Column(Integer, default=0, nullable=False)
    sent_count = Column(Integer, default=0, nullable=False)
    failed_count = Column(Integer, default=0, nullable=False)