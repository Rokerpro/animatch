"""Append-only log of what signed-in users were shown and did with it.

Training data for future recommendation models. Rows are never updated;
deleting a user cascades to their events.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

REC_EVENT_TYPES = (
    "impression",
    "view",
    "add_to_list",
    "status_change",
    "rate",
    "progress",
    "remove_from_list",
    "not_interested",
    "undo_not_interested",
)
REC_SURFACES = ("for_you", "similar", "quiz", "ask", "new")


class RecEvent(Base):
    __tablename__ = "rec_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    anime_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # Impressions only: which page, which batch, which slot, which engine.
    surface: Mapped[str | None] = mapped_column(String(16), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    engine_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # New status, rating or episode count, as text. On similar impressions, the seed title's id.
    value: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_rec_events_user_created", "user_id", "created_at"),
        Index("ix_rec_events_created", "created_at"),
    )
