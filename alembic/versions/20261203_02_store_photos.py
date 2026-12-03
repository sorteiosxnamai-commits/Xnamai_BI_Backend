"""Store WebP thumbnails for the public catalog."""

import sqlalchemy as sa
from alembic import op

revision = "20261203_02"
down_revision = "20261203_01"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "store_photos",
        sa.Column("product_id", sa.String(80), primary_key=True),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("source", sa.String(1000), nullable=False),
        sa.Column("catalog_source", sa.String(1000)),
        sa.Column("webp", sa.LargeBinary(), nullable=False),
        if_not_exists=True,
    )


def downgrade():
    op.drop_table("store_photos")
