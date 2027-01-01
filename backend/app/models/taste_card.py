"""A shareable taste card or compatibility result, built from public lists."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class TasteCard(Base):
    __tablename__ = "taste_cards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)  # card | compat
    # Lowercase username, with an "anilist:" prefix for AniList, or two of those
    # sorted and joined by "|" for compat.
    subject: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("kind", "subject", name="uq_taste_cards_kind_subject"),
    )
