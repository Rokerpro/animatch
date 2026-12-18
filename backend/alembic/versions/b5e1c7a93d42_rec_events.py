"""rec_events (recommendation interaction log)

Revision ID: b5e1c7a93d42
Revises: d3a7b9c1e5f2
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b5e1c7a93d42"
down_revision: str | Sequence[str] | None = "d3a7b9c1e5f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rec_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("anime_id", sa.Integer(), nullable=False),
        sa.Column("surface", sa.String(length=16), nullable=True),
        sa.Column("request_id", sa.String(length=32), nullable=True),
        sa.Column("position", sa.Integer(), nullable=True),
        sa.Column("engine_version", sa.String(length=32), nullable=True),
        sa.Column("value", sa.String(length=32), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_rec_events_user_created", "rec_events", ["user_id", "created_at"]
    )
    op.create_index("ix_rec_events_created", "rec_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_rec_events_created", table_name="rec_events")
    op.drop_index("ix_rec_events_user_created", table_name="rec_events")
    op.drop_table("rec_events")
