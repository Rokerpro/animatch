"""widen taste_cards.subject for prefixed AniList usernames

Revision ID: a6d2f9c4b781
Revises: f3b8d1e6a290
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a6d2f9c4b781"
down_revision: str | Sequence[str] | None = "f3b8d1e6a290"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("taste_cards") as batch:
        batch.alter_column(
            "subject",
            existing_type=sa.String(length=40),
            type_=sa.String(length=64),
            existing_nullable=False,
        )


def downgrade() -> None:
    # These rows would not fit; cards can be made again.
    op.execute("DELETE FROM taste_cards WHERE length(subject) > 40")
    with op.batch_alter_table("taste_cards") as batch:
        batch.alter_column(
            "subject",
            existing_type=sa.String(length=64),
            type_=sa.String(length=40),
            existing_nullable=False,
        )
