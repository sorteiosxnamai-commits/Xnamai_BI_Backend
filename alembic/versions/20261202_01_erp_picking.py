"""Quadro de atendimento e separação do estoque.

Revision ID: 20261202_01
Revises: 20261125_01
"""

from alembic import op
import sqlalchemy as sa


revision = "20261202_01"
down_revision = "20261125_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "erp_attendances",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("protocol", sa.String(length=40), nullable=False),
        sa.Column("digisac_protocol", sa.String(length=40)),
        sa.Column("customer_external_id", sa.String(length=200)),
        sa.Column("customer_code", sa.String(length=80)),
        sa.Column("customer_name", sa.String(length=300)),
        sa.Column("nf_mark", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("sep_mark", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("conf_mark", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("prep_mark", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("ship_mark", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("delivered_mark", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("connection_id", "protocol", name="uq_erp_attendances_protocol"),
    )
    op.create_index("ix_erp_attendances_customer", "erp_attendances", ["connection_id", "customer_external_id"])
    op.create_table(
        "erp_attendance_orders",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("attendance_id", sa.BigInteger(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("order_external_id", sa.String(length=200), nullable=False),
        sa.UniqueConstraint("attendance_id", "position", name="uq_erp_attendance_orders_position"),
        sa.UniqueConstraint("attendance_id", "order_external_id", name="uq_erp_attendance_orders_order"),
    )
    op.create_index("ix_erp_attendance_orders_attendance", "erp_attendance_orders", ["attendance_id"])
    op.create_table(
        "erp_picking_sessions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("attendance_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
        sa.Column("elapsed_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("running_since", sa.DateTime(timezone=True)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("attendance_id", name="uq_erp_picking_sessions_attendance"),
    )
    op.create_table(
        "erp_picking_lines",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("order_external_id", sa.String(length=200), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("product_external_id", sa.String(length=200)),
        sa.Column("code", sa.String(length=100)),
        sa.Column("name", sa.String(length=400)),
        sa.Column("expected_qty", sa.Numeric(18, 4), nullable=False, server_default="0"),
        sa.Column("picked_qty", sa.Numeric(18, 4)),
        sa.Column("unit_price", sa.Numeric(18, 2)),
        sa.Column("location", sa.String(length=200)),
        sa.Column("shortage_note", sa.Text()),
        sa.Column("shortage_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint(
            "session_id", "order_external_id", "position", name="uq_erp_picking_lines_item",
        ),
    )
    op.create_index("ix_erp_picking_lines_session", "erp_picking_lines", ["session_id"])
    op.create_table(
        "erp_picking_events",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("detail", sa.Text()),
        sa.Column("operator", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_erp_picking_events_session", "erp_picking_events", ["session_id"])


def downgrade() -> None:
    op.drop_table("erp_picking_events")
    op.drop_table("erp_picking_lines")
    op.drop_table("erp_picking_sessions")
    op.drop_table("erp_attendance_orders")
    op.drop_table("erp_attendances")
