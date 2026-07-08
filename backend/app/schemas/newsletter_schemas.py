from pydantic import BaseModel, ConfigDict
from typing import Optional
from datetime import datetime
from enum import Enum
from uuid import UUID

class StatusEnum(str, Enum):
    draft = "draft"
    published = "published"

class SendStatusEnum(str, Enum):
    not_sent = "not_sent"
    sending = "sending"
    sent = "sent"
    failed = "failed"

class NewsletterBase(BaseModel):
    title: str
    content: str
    status: StatusEnum
    slug: str

class NewsletterCreate(NewsletterBase):
    thumbnail: Optional[str] = None

class NewsletterUpdate(NewsletterBase):
    title: Optional[str] = None
    content: Optional[str] = None
    status: Optional[StatusEnum] = None
    thumbnail: Optional[str] = None

class NewsletterSchema(NewsletterBase):
    uuid: UUID
    thumbnail: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    published_at: Optional[datetime]
    send_status: SendStatusEnum
    total_recipients: int
    sent_count: int
    failed_count: int

    model_config = ConfigDict(from_attributes=True)

class NewsletterSendStatusSchema(BaseModel):
    send_status: SendStatusEnum
    total_recipients: int
    sent_count: int
    failed_count: int

    model_config = ConfigDict(from_attributes=True)