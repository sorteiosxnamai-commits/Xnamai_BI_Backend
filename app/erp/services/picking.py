"""Quadro de status do pedido e separação no estoque.

O protocolo agrupa um ou mais pedidos do mesmo atendimento. A separação conta
o tempo aqui. O status de atendimento do pedido espelhado muda junto; a
publicação desse status ao Mercos ainda não existe.
"""

from base64 import b64decode
from binascii import Error as Base64Error
from datetime import datetime, timezone
from decimal import Decimal
from secrets import token_urlsafe
from uuid import uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.erp.audit import audit
from app.erp.auth import ErpUser
from app.erp.common import http_error, iso, money, quantity, utcnow
from app.erp.models.commercial import ErpCustomer, ErpSalesOrder, ErpSalesOrderItem
from app.erp.models.picking import (
    ErpAttendance,
    ErpAttendanceOrder,
    ErpPickingEvent,
    ErpPickingLine,
    ErpPickingSession,
)
from app.erp.schemas.commands import (
    AttendanceCreate, AttendanceEstimates, DeliveryProofInput, KanbanColumnInput, PickLineInput, StageMarkInput,
)

MARKS = ("nf", "sep", "conf", "prep", "ship", "delivered")
MARK_ATTR = {
    "nf": "nf_mark",
    "sep": "sep_mark",
    "conf": "conf_mark",
    "prep": "prep_mark",
    "ship": "ship_mark",
    "delivered": "delivered_mark",
}
MERCOS_NOTE = (
    "O status de atendimento foi atualizado neste ERP. "
    "A publicação desse status ao Mercos ainda não está ligada; o quadro local é a referência."
)


def _protocol(text: str | None) -> str:
    if text:
        cleaned = "".join(ch for ch in text.upper() if ch.isalnum() or ch == "-")[:40]
        if cleaned:
            return cleaned
    return f"ATD-{uuid4().hex[:8].upper()}"


def _elapsed(session: ErpPickingSession | None) -> int:
    if session is None:
        return 0
    total = session.elapsed_seconds or 0
    if session.running_since is not None:
        start = session.running_since
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        total += max(int((datetime.now(timezone.utc) - start).total_seconds()), 0)
    return total


def _pause(session: ErpPickingSession) -> None:
    session.elapsed_seconds = _elapsed(session)
    session.running_since = None


def _orders_of(db: Session, attendance_id: int) -> list[ErpAttendanceOrder]:
    return list(db.scalars(
        select(ErpAttendanceOrder)
        .where(ErpAttendanceOrder.attendance_id == attendance_id)
        .order_by(ErpAttendanceOrder.position)
    ))


def _sales(db: Session, connection_id: str, external_ids: list[str]) -> dict[str, ErpSalesOrder]:
    if not external_ids:
        return {}
    rows = db.scalars(
        select(ErpSalesOrder).where(
            ErpSalesOrder.connection_id == connection_id,
            ErpSalesOrder.external_id.in_(external_ids),
            ErpSalesOrder.source_deleted.is_(False),
        )
    ).all()
    return {row.external_id: row for row in rows}


def _find_order(db: Session, connection_id: str, number: str) -> ErpSalesOrder:
    text = number.strip()
    row = db.scalar(
        select(ErpSalesOrder).where(
            ErpSalesOrder.connection_id == connection_id,
            ErpSalesOrder.source_deleted.is_(False),
            or_(
                func.lower(ErpSalesOrder.number) == text.casefold(),
                ErpSalesOrder.external_id == text,
            ),
        ).order_by(ErpSalesOrder.id).limit(1)
    )
    if row is None:
        raise http_error(404, "order_not_found", f"Pedido {text} não encontrado")
    return row


def _find_customer(db: Session, connection_id: str, code: str | None, external_id: str | None) -> ErpCustomer | None:
    if external_id:
        row = db.scalar(
            select(ErpCustomer).where(
                ErpCustomer.connection_id == connection_id,
                ErpCustomer.external_id == external_id,
                ErpCustomer.source_deleted.is_(False),
            )
        )
        if row is not None:
            return row
    if not code:
        return None
    text = code.casefold()
    return db.scalar(
        select(ErpCustomer).where(
            ErpCustomer.connection_id == connection_id,
            ErpCustomer.source_deleted.is_(False),
            or_(
                func.lower(ErpCustomer.external_id) == text,
                func.lower(ErpCustomer.document) == text,
                func.lower(ErpCustomer.name) == text,
            ),
        ).limit(1)
    )


def _get(db: Session, connection_id: str, protocol: str) -> ErpAttendance:
    row = db.scalar(
        select(ErpAttendance).where(
            ErpAttendance.connection_id == connection_id,
            func.lower(ErpAttendance.protocol) == protocol.strip().casefold(),
        )
    )
    if row is None:
        row = db.scalar(
            select(ErpAttendance).where(
                ErpAttendance.connection_id == connection_id,
                func.lower(ErpAttendance.digisac_protocol) == protocol.strip().casefold(),
            )
        )
    if row is None:
        raise http_error(404, "attendance_not_found", "Atendimento não encontrado")
    return row


def _session(db: Session, attendance_id: int) -> ErpPickingSession | None:
    return db.scalar(select(ErpPickingSession).where(ErpPickingSession.attendance_id == attendance_id))


def _ensure_session(db: Session, attendance_id: int) -> ErpPickingSession:
    row = _session(db, attendance_id)
    if row is None:
        row = ErpPickingSession(attendance_id=attendance_id, status="open", elapsed_seconds=0)
        db.add(row)
        db.flush()
    return row


def _event(db: Session, session: ErpPickingSession, user: ErpUser, action: str, detail: str | None = None) -> None:
    db.add(ErpPickingEvent(
        session_id=session.id, action=action, detail=detail, operator=user.username, created_at=utcnow(),
    ))


def _sync_lines(db: Session, connection_id: str, attendance: ErpAttendance, session: ErpPickingSession) -> list[ErpPickingLine]:
    links = _orders_of(db, attendance.id)
    existing = {
        (line.order_external_id, line.position): line
        for line in db.scalars(select(ErpPickingLine).where(ErpPickingLine.session_id == session.id))
    }
    order_ids = [link.order_external_id for link in links]
    sales = _sales(db, connection_id, order_ids)
    db_orders = {row.external_id: row for row in sales.values()}
    for link in links:
        order = db_orders.get(link.order_external_id)
        if order is None:
            continue
        items = db.scalars(
            select(ErpSalesOrderItem)
            .where(ErpSalesOrderItem.order_id == order.id, ErpSalesOrderItem.excluded.is_(False))
            .order_by(ErpSalesOrderItem.position)
        ).all()
        for item in items:
            key = (order.external_id, item.position)
            if key in existing:
                continue
            line = ErpPickingLine(
                session_id=session.id,
                order_external_id=order.external_id,
                position=item.position,
                product_external_id=item.product_external_id,
                code=item.code,
                name=item.name,
                expected_qty=item.quantity or Decimal("0"),
                unit_price=item.unit_price if item.unit_price is not None else item.list_unit_price,
            )
            db.add(line)
            existing[key] = line
    db.flush()
    return list(existing.values())


def _set_fulfillment(db: Session, connection_id: str, attendance: ErpAttendance, status: str) -> None:
    ids = [link.order_external_id for link in _orders_of(db, attendance.id)]
    for order in _sales(db, connection_id, ids).values():
        order.fulfillment_status = status
        db.add(order)


def _marks(row: ErpAttendance) -> dict:
    return {key: getattr(row, MARK_ATTR[key]) for key in MARKS}


def _order_body(link: ErpAttendanceOrder, order: ErpSalesOrder | None) -> dict:
    return {
        "position": link.position,
        "orderId": link.order_external_id,
        "number": order.number if order else link.order_external_id,
        "netTotal": money(order.net_total) if order else None,
    }


def _line_body(line: ErpPickingLine) -> dict:
    expected = line.expected_qty or Decimal("0")
    picked = line.picked_qty
    missing = None
    if picked is not None and picked < expected:
        missing = expected - picked
    done = picked is not None and (picked >= expected or line.shortage_confirmed)
    return {
        "orderId": line.order_external_id,
        "position": line.position,
        "productId": line.product_external_id,
        "code": line.code,
        "name": line.name,
        "expectedQty": quantity(expected) or "0",
        "pickedQty": quantity(picked) if picked is not None else None,
        "unitPrice": money(line.unit_price),
        "location": line.location,
        "shortageNote": line.shortage_note,
        "shortageConfirmed": line.shortage_confirmed,
        "missingQty": quantity(missing) if missing is not None else None,
        "done": done,
    }


def _summary(lines: list[ErpPickingLine], orders: list[dict]) -> dict:
    expected_items = 0
    separated = 0
    missing = 0
    shortage_value = Decimal("0")
    for line in lines:
        expected = line.expected_qty or Decimal("0")
        if expected > 0:
            expected_items += 1
        picked = line.picked_qty
        if picked is None:
            continue
        if picked >= expected:
            separated += 1
        else:
            missing += 1
            if line.unit_price is not None:
                shortage_value += (expected - picked) * line.unit_price
    initial = Decimal("0")
    known = False
    for order in orders:
        if order["netTotal"]:
            initial += Decimal(order["netTotal"])
            known = True
    final = initial - shortage_value if known else None
    return {
        "orderCount": len(orders),
        "initialValue": money(initial) if known else None,
        "finalValue": money(final) if final is not None else None,
        "separatedItems": separated,
        "missingItems": missing,
        "expectedItems": expected_items,
        "shortageValue": money(shortage_value),
    }


def _progress(lines: list[ErpPickingLine]) -> dict:
    expected = sum((line.expected_qty or Decimal("0") for line in lines), Decimal("0"))
    picked = sum((line.picked_qty or Decimal("0") for line in lines if line.picked_qty is not None), Decimal("0"))
    percent = 0
    if expected > 0:
        percent = int(min(picked / expected, Decimal("1")) * 100)
    return {"expectedQty": quantity(expected) or "0", "pickedQty": quantity(picked) or "0", "percent": percent}


def _body(db: Session, connection_id: str, row: ErpAttendance, *, detail: bool) -> dict:
    links = _orders_of(db, row.id)
    sales = _sales(db, connection_id, [link.order_external_id for link in links])
    orders = [_order_body(link, sales.get(link.order_external_id)) for link in links]
    session = _session(db, row.id)
    lines = []
    events = []
    if session is not None and detail:
        lines = [
            _line_body(line)
            for line in sorted(
                _sync_lines(db, connection_id, row, session),
                key=lambda item: (item.order_external_id, item.position),
            )
        ]
        events = [
            {
                "action": event.action,
                "detail": event.detail,
                "operator": event.operator,
                "at": iso(event.created_at),
            }
            for event in db.scalars(
                select(ErpPickingEvent)
                .where(ErpPickingEvent.session_id == session.id)
                .order_by(ErpPickingEvent.id)
            )
        ]
    stored_lines = []
    if session is not None and not detail:
        stored_lines = list(db.scalars(select(ErpPickingLine).where(ErpPickingLine.session_id == session.id)))
    payload = {
        "protocol": row.protocol,
        "digisacProtocol": row.digisac_protocol,
        "customerId": row.customer_external_id,
        "customerCode": row.customer_code,
        "customerName": row.customer_name,
        "orders": orders,
        "marks": _marks(row),
        "status": session.status if session else "open",
        "elapsedSeconds": _elapsed(session),
        "running": bool(session and session.running_since),
        "path": f"/erp/pedidos/separacao/{row.protocol}",
        "shortages": sum(1 for line in stored_lines if line.shortage_confirmed),
    }
    if detail:
        line_models = list(db.scalars(select(ErpPickingLine).where(
            ErpPickingLine.session_id == session.id
        ))) if session else []
        payload["lines"] = lines
        payload["events"] = events
        payload["progress"] = _progress(line_models)
        payload["summary"] = _summary(line_models, orders)
        payload["mercosNote"] = MERCOS_NOTE
        payload["estimatedBoxes"] = row.estimated_boxes
        payload["estimatedMinutes"] = row.estimated_minutes
        payload["delivery"] = {
            "latitude": float(row.delivery_latitude),
            "longitude": float(row.delivery_longitude),
            "capturedAt": iso(row.delivery_captured_at),
            "recordedAt": iso(row.delivery_recorded_at),
        } if row.delivery_recorded_at is not None else None
    return payload


def _touch_sep(row: ErpAttendance, lines: list[ErpPickingLine]) -> None:
    if lines and all(
        line.picked_qty is not None and (line.picked_qty >= (line.expected_qty or 0) or line.shortage_confirmed)
        for line in lines
    ):
        row.sep_mark = "ok"
    elif any(line.picked_qty is not None for line in lines):
        row.sep_mark = "pending"


def summary(db: Session, connection_id: str) -> dict:
    rows = db.scalars(select(ErpAttendance).where(ErpAttendance.connection_id == connection_id)).all()
    counts = {"open": 0, "picking": 0, "conferring": 0, "done": 0, "shortages": 0}
    for row in rows:
        session = _session(db, row.id)
        status = session.status if session else "open"
        counts[status] = counts.get(status, 0) + 1
        if session is not None:
            counts["shortages"] += db.scalar(
                select(func.count()).select_from(ErpPickingLine).where(
                    ErpPickingLine.session_id == session.id,
                    ErpPickingLine.shortage_confirmed.is_(True),
                )
            ) or 0
    return counts


def list_board(db: Session, connection_id: str, query: str | None, status: str | None) -> dict:
    rows = db.scalars(
        select(ErpAttendance).where(ErpAttendance.connection_id == connection_id).order_by(ErpAttendance.id.desc())
    ).all()
    items = []
    needle = (query or "").strip().casefold()
    for row in rows:
        body = _body(db, connection_id, row, detail=False)
        if status and body["status"] != status:
            continue
        if needle:
            hay = " ".join([
                row.protocol,
                row.digisac_protocol or "",
                row.customer_code or "",
                row.customer_name or "",
                " ".join(str(order["number"] or "") for order in body["orders"]),
            ]).casefold()
            if needle not in hay:
                continue
        items.append(body)
    return {"summary": summary(db, connection_id), "items": items[:200]}


def create_attendance(
    db: Session, user: ErpUser, connection_id: str, body: AttendanceCreate,
) -> dict:
    customer = _find_customer(db, connection_id, body.customerCode, body.customerId)
    protocol = _protocol(body.digisacProtocol)
    if db.scalar(select(ErpAttendance).where(
        ErpAttendance.connection_id == connection_id, ErpAttendance.protocol == protocol,
    )):
        raise http_error(409, "protocol_exists", "Já existe atendimento com este protocolo")
    row = ErpAttendance(
        connection_id=connection_id,
        protocol=protocol,
        digisac_protocol=body.digisacProtocol,
        customer_external_id=customer.external_id if customer else body.customerId,
        customer_code=body.customerCode or (customer.external_id if customer else None),
        customer_name=customer.name if customer else None,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(row)
    db.flush()
    for number in body.orderNumbers:
        _link_order(db, connection_id, row, number)
    if row.customer_external_id is None:
        links = _orders_of(db, row.id)
        sales = _sales(db, connection_id, [link.order_external_id for link in links])
        first = next(iter(sales.values()), None)
        if first and first.customer_external_id:
            customer = _find_customer(db, connection_id, None, first.customer_external_id)
            row.customer_external_id = first.customer_external_id
            row.customer_code = row.customer_code or first.customer_external_id
            row.customer_name = customer.name if customer else row.customer_name
    audit(
        db, operator=user.username, action="attendance.create", connection_id=connection_id,
        resource="attendances", resource_id=row.protocol, result="ok",
    )
    return _body(db, connection_id, row, detail=True)


def _link_order(db: Session, connection_id: str, row: ErpAttendance, number: str) -> None:
    order = _find_order(db, connection_id, number)
    if row.customer_external_id and order.customer_external_id and row.customer_external_id != order.customer_external_id:
        raise http_error(409, "attendance_customer_mismatch", "O pedido pertence a outro cliente")
    if db.scalar(select(ErpAttendanceOrder).where(
        ErpAttendanceOrder.attendance_id == row.id,
        ErpAttendanceOrder.order_external_id == order.external_id,
    )):
        raise http_error(409, "order_already_linked", "Este pedido já está no atendimento")
    position = (db.scalar(
        select(func.max(ErpAttendanceOrder.position)).where(ErpAttendanceOrder.attendance_id == row.id)
    ) or 0) + 1
    db.add(ErpAttendanceOrder(
        attendance_id=row.id, position=position, order_external_id=order.external_id,
    ))
    db.flush()
    if row.customer_external_id is None and order.customer_external_id:
        customer = _find_customer(db, connection_id, None, order.customer_external_id)
        row.customer_external_id = order.customer_external_id
        row.customer_code = row.customer_code or order.customer_external_id
        row.customer_name = customer.name if customer else None


def add_order(db: Session, user: ErpUser, connection_id: str, protocol: str, number: str) -> dict:
    row = _locked_attendance(db, connection_id, protocol)
    session = _session(db, row.id)
    if row.delivered_mark == "ok" or (session and session.status not in ("open", "picking")):
        raise http_error(409, "attendance_already_processed", "Retorne o atendimento à separação para incluir pedidos")
    _link_order(db, connection_id, row, number)
    if session is not None:
        _touch_sep(row, _sync_lines(db, connection_id, row, session))
        if session.status == "picking":
            _set_fulfillment(db, connection_id, row, "picking")
        _event(db, session, user, "order", f"Pedido #{number} incluído")
    row.updated_at = utcnow()
    audit(
        db, operator=user.username, action="attendance.order", connection_id=connection_id,
        resource="attendances", resource_id=row.protocol, result="ok", detail={"order": number},
    )
    return _body(db, connection_id, row, detail=True)


def get_attendance(db: Session, connection_id: str, protocol: str) -> dict:
    return _body(db, connection_id, _get(db, connection_id, protocol), detail=True)


def _locked_attendance(db: Session, connection_id: str, protocol: str) -> ErpAttendance:
    row = _get(db, connection_id, protocol)
    return db.scalars(
        select(ErpAttendance).where(ErpAttendance.id == row.id)
        .with_for_update().execution_options(populate_existing=True)
    ).one()


def create_tracking_link(db: Session, connection_id: str, protocol: str) -> str:
    row = _locked_attendance(db, connection_id, protocol)
    if row.tracking_token is None:
        row.tracking_token = token_urlsafe(32)
    return row.tracking_token


def get_public_tracking(db: Session, connection_id: str, token: str) -> dict:
    row = db.scalar(select(ErpAttendance).where(
        ErpAttendance.connection_id == connection_id, ErpAttendance.tracking_token == token,
    ))
    if row is None:
        raise http_error(404, "tracking_not_found", "Acompanhamento não encontrado")
    session = _session(db, row.id)
    if row.delivered_mark == "ok":
        stage = "delivered"
    elif row.ship_mark == "ok":
        stage = "ship"
    elif row.prep_mark == "ok" or row.conf_mark == "ok":
        stage = "prep"
    else:
        stage = session.status if session and session.status in ("picking", "conferring") else "open"
    links = _orders_of(db, row.id)
    orders = _sales(db, connection_id, [link.order_external_id for link in links])
    numbers = [
        orders[link.order_external_id].number
        for link in links
        if link.order_external_id in orders
        and row.customer_external_id is not None
        and orders[link.order_external_id].customer_external_id == row.customer_external_id
        and orders[link.order_external_id].number
    ]
    return {"stage": stage, "orderNumbers": numbers}


def save_estimates(db: Session, user: ErpUser, connection_id: str, protocol: str, body: AttendanceEstimates) -> dict:
    row = _locked_attendance(db, connection_id, protocol)
    row.estimated_boxes = body.boxes
    row.estimated_minutes = body.minutes
    _event(db, _ensure_session(db, row.id), user, "estimates", f"Caixas: {body.boxes or '—'} · Minutos: {body.minutes or '—'}")
    return _body(db, connection_id, row, detail=True)


def record_delivery(db: Session, user: ErpUser, connection_id: str, protocol: str, body: DeliveryProofInput) -> dict:
    row = _locked_attendance(db, connection_id, protocol)
    if row.delivery_recorded_at is not None:
        raise http_error(409, "delivery_already_recorded", "O comprovante deste atendimento já foi registrado")
    try:
        photo = b64decode(body.fileBase64, validate=True)
    except (Base64Error, ValueError):
        raise http_error(422, "invalid_delivery_file", "Arquivo de entrega inválido") from None
    if not photo or len(photo) > 5 * 1024 * 1024:
        raise http_error(422, "invalid_delivery_file", "Envie um comprovante de até 5 MB")
    if photo.startswith(b"\xff\xd8\xff"):
        media_type = "image/jpeg"
    elif photo.startswith(b"\x89PNG\r\n\x1a\n"):
        media_type = "image/png"
    elif photo.startswith(b"%PDF-"):
        media_type = "application/pdf"
    else:
        raise http_error(422, "invalid_delivery_file", "Envie um arquivo JPG, PNG ou PDF")
    row.delivery_file = photo
    row.delivery_media_type = media_type
    row.delivery_latitude = Decimal(str(body.latitude))
    row.delivery_longitude = Decimal(str(body.longitude))
    row.delivery_captured_at = body.capturedAt
    row.delivery_recorded_at = utcnow()
    row.delivered_mark = "ok"
    session = _ensure_session(db, row.id)
    _pause(session)
    session.status = "done"
    session.finished_at = session.finished_at or utcnow()
    _set_fulfillment(db, connection_id, row, "done")
    _event(db, session, user, "delivery", "Comprovante de entrega registrado")
    return _body(db, connection_id, row, detail=True)


def get_delivery_file(db: Session, connection_id: str, protocol: str) -> tuple[bytes, str]:
    row = _get(db, connection_id, protocol)
    if row.delivery_file is None or row.delivery_media_type is None:
        raise http_error(404, "delivery_file_not_found", "Comprovante não encontrado")
    return row.delivery_file, row.delivery_media_type


def start_picking(db: Session, user: ErpUser, connection_id: str, protocol: str) -> dict:
    row = _locked_attendance(db, connection_id, protocol)
    if row.delivery_recorded_at is not None:
        raise http_error(409, "delivery_already_recorded", "A entrega deste atendimento já foi registrada")
    if not _orders_of(db, row.id):
        raise http_error(422, "attendance_empty", "Inclua ao menos um pedido antes de separar")
    session = _ensure_session(db, row.id)
    if session.status == "done":
        raise http_error(409, "picking_done", "Esta separação já foi encerrada")
    _sync_lines(db, connection_id, row, session)
    if session.running_since is None:
        session.running_since = utcnow()
    if session.started_at is None:
        session.started_at = utcnow()
    session.status = "picking"
    session.finished_at = None
    row.conf_mark = "pending"
    _set_fulfillment(db, connection_id, row, "picking")
    _event(db, session, user, "start", "Separação iniciada")
    audit(
        db, operator=user.username, action="picking.start", connection_id=connection_id,
        resource="attendances", resource_id=row.protocol, result="ok",
    )
    body = _body(db, connection_id, row, detail=True)
    body["mercosNote"] = MERCOS_NOTE
    return body


def finish_picking(db: Session, user: ErpUser, connection_id: str, protocol: str) -> dict:
    row = _locked_attendance(db, connection_id, protocol)
    if row.delivery_recorded_at is not None:
        raise http_error(409, "delivery_already_recorded", "A entrega deste atendimento já foi registrada")
    session = _session(db, row.id)
    if session is None or session.status == "open":
        raise http_error(422, "picking_not_started", "Inicie a separação antes de finalizar")
    lines = _sync_lines(db, connection_id, row, session)
    pending = [
        line for line in lines
        if line.picked_qty is None or (
            line.picked_qty < (line.expected_qty or 0) and not line.shortage_confirmed
        )
    ]
    if pending:
        raise http_error(422, "picking_incomplete", "Ainda há itens sem quantidade ou com falta não confirmada")
    _pause(session)
    session.status = "conferring"
    session.finished_at = utcnow()
    row.sep_mark = "ok"
    row.conf_mark = "pending"
    _set_fulfillment(db, connection_id, row, "conferring")
    _event(db, session, user, "finish", "Separação finalizada; status conferindo")
    audit(
        db, operator=user.username, action="picking.finish", connection_id=connection_id,
        resource="attendances", resource_id=row.protocol, result="ok",
        detail={"elapsedSeconds": session.elapsed_seconds},
    )
    body = _body(db, connection_id, row, detail=True)
    body["mercosNote"] = MERCOS_NOTE
    return body


def scan_line(
    db: Session, user: ErpUser, connection_id: str, protocol: str, body: PickLineInput,
) -> dict:
    row = _locked_attendance(db, connection_id, protocol)
    session = _session(db, row.id)
    if session is None or session.status not in ("picking", "conferring"):
        raise http_error(422, "picking_not_started", "Inicie a separação antes de lançar a quantidade")
    lines = _sync_lines(db, connection_id, row, session)
    line = next((item for item in lines if item.order_external_id == body.orderId and item.position == body.position), None)
    if line is None:
        raise http_error(404, "line_not_found", "Item não encontrado nesta separação")
    expected = line.expected_qty or Decimal("0")
    if body.quantity > expected:
        raise http_error(422, "quantity_above_order", "A quantidade não pode passar da quantidade do pedido")
    if body.quantity < expected and not (body.shortageNote and body.confirmShortage):
        raise http_error(
            422, "shortage_confirmation",
            "A quantidade é menor que a do pedido. Informe o que faltou e confirme.",
            expected=quantity(expected), picked=quantity(body.quantity),
        )
    line.location = body.location
    line.picked_qty = body.quantity
    if body.quantity < expected:
        line.shortage_note = body.shortageNote
        line.shortage_confirmed = True
        missing = expected - body.quantity
        value = (missing * line.unit_price) if line.unit_price is not None else None
        detail = f"Falta {quantity(missing)} de {line.name or line.code or 'item'}"
        if value is not None:
            detail += f" ({money(value)})"
        _event(db, session, user, "shortage", detail)
    else:
        line.shortage_note = None
        line.shortage_confirmed = False
        _event(db, session, user, "scan", f"{line.name or line.code or 'item'} · {body.location} · {quantity(body.quantity)}")
    _touch_sep(row, lines)
    db.add(line)
    return _body(db, connection_id, row, detail=True)


_COLUMN_DONE = {
    "open": (),
    "picking": (),
    "conferring": ("sep",),
    "prep": ("sep", "conf", "prep"),
    "ship": ("sep", "conf", "prep", "ship"),
    "delivered": ("sep", "conf", "prep", "ship", "delivered"),
}
_COLUMN_STATUS = {
    "open": "open",
    "picking": "picking",
    "conferring": "conferring",
    "prep": "conferring",
    "ship": "conferring",
    "delivered": "done",
}
_COLUMN_FULFILLMENT = {
    "open": "not_started",
    "picking": "picking",
    "conferring": "conferring",
    "prep": "conferring",
    "ship": "conferring",
    "delivered": "done",
}


def place_column(
    db: Session, user: ErpUser, connection_id: str, protocol: str, body: KanbanColumnInput,
) -> dict:
    """Move o atendimento no kanban. A coluna é a etapa atual; as anteriores ficam concluídas."""
    row = _locked_attendance(db, connection_id, protocol)
    if row.delivery_recorded_at is not None and body.column != "delivered":
        raise http_error(409, "delivery_already_recorded", "A entrega deste atendimento já foi registrada")
    session = _ensure_session(db, row.id)
    done = set(_COLUMN_DONE[body.column])
    for mark, attr in MARK_ATTR.items():
        if mark == "nf":
            continue
        setattr(row, attr, "ok" if mark in done else "pending")
    if body.column == "picking":
        if session.running_since is None:
            session.running_since = utcnow()
        if session.started_at is None:
            session.started_at = utcnow()
        session.finished_at = None
    else:
        _pause(session)
        if body.column == "delivered":
            session.finished_at = session.finished_at or utcnow()
    session.status = _COLUMN_STATUS[body.column]
    row.updated_at = utcnow()
    _set_fulfillment(db, connection_id, row, _COLUMN_FULFILLMENT[body.column])
    _event(db, session, user, "kanban", body.column)
    audit(
        db, operator=user.username, action="attendance.kanban", connection_id=connection_id,
        resource="attendances", resource_id=row.protocol, result="ok", detail={"column": body.column},
    )
    return _body(db, connection_id, row, detail=True)


def set_mark(
    db: Session, user: ErpUser, connection_id: str, protocol: str, body: StageMarkInput,
) -> dict:
    row = _locked_attendance(db, connection_id, protocol)
    if row.delivery_recorded_at is not None and body.stage == "delivered" and body.mark != "ok":
        raise http_error(409, "delivery_already_recorded", "A entrega deste atendimento já foi registrada")
    setattr(row, MARK_ATTR[body.stage], body.mark)
    row.updated_at = utcnow()
    session = _ensure_session(db, row.id)
    if body.stage == "conf" and body.mark == "ok":
        _pause(session)
        session.status = "done"
        session.finished_at = session.finished_at or utcnow()
        _set_fulfillment(db, connection_id, row, "done")
    _event(db, session, user, "stage", f"{body.stage}:{body.mark}")
    return _body(db, connection_id, row, detail=True)
