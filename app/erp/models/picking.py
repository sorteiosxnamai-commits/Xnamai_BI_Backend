"""Atendimento, quadro de status e separação do estoque.

O protocolo é local. O pedido continua o espelho do Mercos; a separação não
inventa um status comercial.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.erp.common import utcnow
from app.erp.db import ErpBase
from app.erp.models.core import BigId


class ErpAttendance(ErpBase):
    __tablename__ = "erp_attendances"
    __table_args__ = (
        UniqueConstraint("connection_id", "protocol", name="uq_erp_attendances_protocol"),
        Index("ix_erp_attendances_customer", "connection_id", "customer_external_id"),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    connection_id: Mapped[str] = mapped_column(String(64))
    protocol: Mapped[str] = mapped_column(String(40))
    digisac_protocol: Mapped[str | None] = mapped_column(String(40))
    customer_external_id: Mapped[str | None] = mapped_column(String(200))
    customer_code: Mapped[str | None] = mapped_column(String(80))
    customer_name: Mapped[str | None] = mapped_column(String(300))
    nf_mark: Mapped[str] = mapped_column(String(12), default="pending")
    sep_mark: Mapped[str] = mapped_column(String(12), default="pending")
    conf_mark: Mapped[str] = mapped_column(String(12), default="pending")
    prep_mark: Mapped[str] = mapped_column(String(12), default="pending")
    ship_mark: Mapped[str] = mapped_column(String(12), default="pending")
    delivered_mark: Mapped[str] = mapped_column(String(12), default="pending")
    tracking_token: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    estimated_boxes: Mapped[int | None] = mapped_column(Integer)
    estimated_minutes: Mapped[int | None] = mapped_column(Integer)
    delivery_latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    delivery_longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    delivery_captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_file: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    delivery_media_type: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ErpAttendanceOrder(ErpBase):
    __tablename__ = "erp_attendance_orders"
    __table_args__ = (
        UniqueConstraint("attendance_id", "position", name="uq_erp_attendance_orders_position"),
        UniqueConstraint("attendance_id", "order_external_id", name="uq_erp_attendance_orders_order"),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    attendance_id: Mapped[int] = mapped_column(BigId, index=True)
    position: Mapped[int] = mapped_column(Integer)
    order_external_id: Mapped[str] = mapped_column(String(200))


class ErpPickingSession(ErpBase):
    __tablename__ = "erp_picking_sessions"
    __table_args__ = (
        UniqueConstraint("attendance_id", name="uq_erp_picking_sessions_attendance"),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    attendance_id: Mapped[int] = mapped_column(BigId)
    status: Mapped[str] = mapped_column(String(20), default="open")
    elapsed_seconds: Mapped[int] = mapped_column(Integer, default=0)
    running_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ErpPickingLine(ErpBase):
    __tablename__ = "erp_picking_lines"
    __table_args__ = (
        UniqueConstraint(
            "session_id", "order_external_id", "position", name="uq_erp_picking_lines_item",
        ),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    session_id: Mapped[int] = mapped_column(BigId, index=True)
    order_external_id: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer)
    product_external_id: Mapped[str | None] = mapped_column(String(200))
    code: Mapped[str | None] = mapped_column(String(100))
    name: Mapped[str | None] = mapped_column(String(400))
    expected_qty: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0)
    picked_qty: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    location: Mapped[str | None] = mapped_column(String(200))
    shortage_note: Mapped[str | None] = mapped_column(Text)
    shortage_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)


class ErpPickingEvent(ErpBase):
    __tablename__ = "erp_picking_events"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    session_id: Mapped[int] = mapped_column(BigId, index=True)
    action: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(Text)
    operator: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
