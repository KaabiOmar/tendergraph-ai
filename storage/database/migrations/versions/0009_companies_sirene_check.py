"""companies: last SIRENE check (administrative status, public values seen)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-01 00:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("sirene_active", sa.Boolean(), nullable=True))
    op.add_column(
        "companies", sa.Column("sirene_checked_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "companies",
        sa.Column(
            "sirene_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("companies", "sirene_snapshot")
    op.drop_column("companies", "sirene_checked_at")
    op.drop_column("companies", "sirene_active")
