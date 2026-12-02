"""Tracking, estimates and delivery proof for ERP attendances."""

import sqlalchemy as sa
from alembic import op

revision = "20261202_02"
down_revision = "20261202_01"
branch_labels = None
depends_on = None

TABLE = "erp_attendances"
COLUMNS = (
    ("tracking_token", sa.String(64)),
    ("estimated_boxes", sa.Integer()),
    ("estimated_minutes", sa.Integer()),
    ("delivery_latitude", sa.Numeric(9, 6)),
    ("delivery_longitude", sa.Numeric(9, 6)),
    ("delivery_captured_at", sa.DateTime(timezone=True)),
    ("delivery_recorded_at", sa.DateTime(timezone=True)),
    ("delivery_file", sa.LargeBinary()),
    ("delivery_media_type", sa.String(20)),
)


def upgrade():
    for name, column_type in COLUMNS:
        op.add_column(TABLE, sa.Column(name, column_type, nullable=True))
    op.create_index("ix_erp_attendances_tracking_token", TABLE, ["tracking_token"], unique=True)


def downgrade():
    op.drop_index("ix_erp_attendances_tracking_token", table_name=TABLE)
    for name, _ in reversed(COLUMNS):
        op.drop_column(TABLE, name)
