"""Persist the last successful public store catalog export."""

import sqlalchemy as sa
from alembic import op

revision = "20261203_01"
down_revision = "20261202_02"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "store_catalog_snapshot",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("items", sa.JSON(), nullable=False),
        if_not_exists=True,
    )


def downgrade():
    op.drop_table("store_catalog_snapshot")
