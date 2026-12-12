"""application date and notes

Revision ID: 10db8ca8a8ce
Revises: 9dc9be38cd10
Create Date: 2026-12-12 11:52:22.585216

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "10db8ca8a8ce"
down_revision: str | Sequence[str] | None = "9dc9be38cd10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """applied_at (timestamp) becomes applied_on (date), keeping any values;
    autogenerate saw a drop and an add, which would lose them."""
    op.alter_column(
        "applications",
        "applied_at",
        new_column_name="applied_on",
        type_=sa.Date(),
        postgresql_using="applied_at::date",
    )
    op.add_column("applications", sa.Column("notes", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("applications", "notes")
    op.alter_column(
        "applications",
        "applied_on",
        new_column_name="applied_at",
        type_=sa.DateTime(timezone=True),
        postgresql_using="applied_on::timestamptz",
    )
