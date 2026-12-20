"""Материалы организации и неизменяемые снимки разбора конкретной заявки."""
import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Guide(Base):
    __tablename__ = "knowledge_guides"
    __table_args__ = (
        UniqueConstraint("series", "revision"),
        Index("ix_knowledge_scope", "organization_id", "equipment_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    equipment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("equipment.id"))
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    series: Mapped[uuid.UUID]
    revision: Mapped[int]
    data: Mapped[dict] = mapped_column(JSONB)
    media_id: Mapped[uuid.UUID | None]
    media_type: Mapped[str | None]
    signature: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class GuideLog(Base):
    __tablename__ = "knowledge_log"
    __table_args__ = (Index("ix_knowledge_request", "organization_id", "request_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    request_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_requests.id"))
    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id"))
    guide_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("knowledge_guides.id"))
    actor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    checked: Mapped[list[int]] = mapped_column(JSONB)
    note: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
