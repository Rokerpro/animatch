"""taste_cards (shareable taste cards and compatibility results)

Revision ID: e7c4a2d9b813
Revises: b5e1c7a93d42
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e7c4a2d9b813"
down_revision: str | Sequence[str] | None = "b5e1c7a93d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "taste_cards",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("slug", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("subject", sa.String(length=40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
        sa.UniqueConstraint("kind", "subject", name="uq_taste_cards_kind_subject"),
    )


def downgrade() -> None:
    op.drop_table("taste_cards")
