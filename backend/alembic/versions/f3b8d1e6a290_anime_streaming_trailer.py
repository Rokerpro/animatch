"""anime.streaming_links and anime.trailer_url from AniList

Revision ID: f3b8d1e6a290
Revises: e7c4a2d9b813
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f3b8d1e6a290"
down_revision: str | Sequence[str] | None = "e7c4a2d9b813"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "anime",
        sa.Column("streaming_links", sa.JSON(), server_default="[]", nullable=False),
    )
    op.add_column("anime", sa.Column("trailer_url", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("anime") as batch:
        batch.drop_column("trailer_url")
        batch.drop_column("streaming_links")
