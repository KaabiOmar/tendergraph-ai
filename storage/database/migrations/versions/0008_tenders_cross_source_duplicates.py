"""tenders: eForms notice identifier and cross-source duplicates (TED / BOAMP)

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-30 23:20:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenders", sa.Column("notice_identifier", sa.String(length=64), nullable=True))
    op.add_column("tenders", sa.Column("duplicate_of_id", sa.UUID(), nullable=True))
    op.create_index(
        op.f("ix_tenders_notice_identifier"), "tenders", ["notice_identifier"], unique=False
    )
    op.create_foreign_key(
        "fk_tenders_duplicate_of_id_tenders",
        "tenders",
        "tenders",
        ["duplicate_of_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_tenders_duplicate_of_id_tenders", "tenders", type_="foreignkey")
    op.drop_index(op.f("ix_tenders_notice_identifier"), table_name="tenders")
    op.drop_column("tenders", "duplicate_of_id")
    op.drop_column("tenders", "notice_identifier")
