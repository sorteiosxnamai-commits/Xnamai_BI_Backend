"""Quadro de atendimento e separação: tempo, quantidade e falta confirmada."""

from base64 import b64encode
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select

from app.erp.models import ErpCustomer, ErpSalesOrder, ErpSalesOrderItem
from tests.erp.helpers import bearer, client


def test_dispatch_tracking_estimates_and_delivery(erp_cfg, erp_session_factory):
    erp_cfg()
    _seed(erp_session_factory)
    c = client()
    headers = bearer()
    base = "/api/v1/erp"
    created = c.post(f"{base}/attendances", json={"orderNumbers": ["100"]}, headers=headers)
    assert created.status_code == 201, created.text
    path = f"{base}/attendances/{created.json()['protocol']}"
    estimates = c.put(f"{path}/estimates", json={"boxes": 2, "minutes": 15}, headers=headers)
    assert estimates.status_code == 200, estimates.text
    assert c.get(path, headers=headers).json()["estimatedMinutes"] == 15

    assert c.post(f"{path}/tracking").status_code == 401
    issued = c.post(f"{path}/tracking", headers=headers)
    assert issued.status_code == 200, issued.text
    token = issued.json()["token"]
    assert c.post(f"{path}/tracking", headers=headers).json()["token"] == token
    assert c.get(f"{base}/tracking/{created.json()['protocol']}").status_code == 404
    assert c.get(f"{base}/tracking/{token}").json() == {"stage": "open", "orderNumbers": ["100"]}
    assert c.post(f"{path}/picking/start", headers=headers).status_code == 200
    assert c.get(f"{base}/tracking/{token}").json() == {"stage": "picking", "orderNumbers": ["100"]}

    proof = b"%PDF-1.7\n"
    delivery = {
        "latitude": -23.55052,
        "longitude": -46.633308,
        "capturedAt": "2026-12-02T15:00:00-03:00",
        "fileBase64": b64encode(proof).decode(),
    }
    assert c.post(f"{path}/delivery", json={**delivery, "fileBase64": "abcd"}, headers=headers).status_code == 422
    assert c.get(f"{path}/delivery/file", headers=headers).status_code == 404
    recorded = c.post(f"{path}/delivery", json=delivery, headers=headers)
    assert recorded.status_code == 201, recorded.text
    assert recorded.json()["delivery"]["latitude"] == delivery["latitude"]
    assert c.get(f"{base}/tracking/{token}").json() == {"stage": "delivered", "orderNumbers": ["100"]}
    assert c.post(f"{path}/delivery", json=delivery, headers=headers).status_code == 409
    assert c.get(f"{path}/delivery/file").status_code == 401
    download = c.get(f"{path}/delivery/file", headers=headers)
    assert download.headers["content-type"] == "application/pdf"
    assert download.content == proof


def _seed(factory):
    with factory() as db:
        db.add(ErpCustomer(connection_id="test", external_id="c1", name="Mercado Central", document="123"))
        order = ErpSalesOrder(
            connection_id="test", external_id="10", number="100", kind="order",
            customer_external_id="c1", net_total=Decimal("50.00"), gross_total=Decimal("50.00"),
            issued_at=datetime(2026, 12, 2, tzinfo=timezone.utc), items_complete=True, item_count=1,
            fulfillment_status="not_started",
        )
        extra = ErpSalesOrder(
            connection_id="test", external_id="11", number="101", kind="order",
            customer_external_id="c1", net_total=Decimal("10.00"),
            issued_at=datetime(2026, 12, 2, tzinfo=timezone.utc), items_complete=True, item_count=1,
            fulfillment_status="not_started",
        )
        db.add(order)
        db.add(extra)
        db.flush()
        db.add(ErpSalesOrderItem(
            order_id=order.id, position=0, product_external_id="p1", code="CAN", name="Caneca",
            quantity=Decimal("10"), unit_price=Decimal("5.00"), total=Decimal("50.00"),
        ))
        db.add(ErpSalesOrderItem(
            order_id=extra.id, position=0, product_external_id="p2", code="TAMPA", name="Tampa",
            quantity=Decimal("2"), unit_price=Decimal("5.00"),
        ))
        db.commit()


def test_picking_board_scan_shortage_and_finish(erp_cfg, erp_session_factory):
    erp_cfg()
    _seed(erp_session_factory)
    c = client()
    created = c.post(
        "/api/v1/erp/attendances",
        json={"customerCode": "c1", "digisacProtocol": "digi-9", "orderNumbers": ["100"]},
        headers=bearer(),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["protocol"] == "DIGI-9"
    assert body["customerName"] == "Mercado Central"
    assert body["orders"][0]["position"] == 1
    protocol = body["protocol"]

    added = c.post(
        f"/api/v1/erp/attendances/{protocol}/orders",
        json={"orderNumber": "101"},
        headers=bearer(),
    )
    assert added.status_code == 200, added.text
    assert [item["position"] for item in added.json()["orders"]] == [1, 2]

    started = c.post(f"/api/v1/erp/attendances/{protocol}/picking/start", headers=bearer())
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "picking"
    assert started.json()["running"] is True
    line = next(item for item in started.json()["lines"] if item["code"] == "CAN")

    short = c.post(
        f"/api/v1/erp/attendances/{protocol}/picking/lines",
        json={"orderId": line["orderId"], "position": line["position"], "location": "A1", "quantity": "9"},
        headers=bearer(),
    )
    assert short.status_code == 422
    assert short.json()["detail"]["code"] == "shortage_confirmation"

    confirmed = c.post(
        f"/api/v1/erp/attendances/{protocol}/picking/lines",
        json={
            "orderId": line["orderId"], "position": line["position"], "location": "A1",
            "quantity": "9", "shortageNote": "Faltou no endereço", "confirmShortage": True,
        },
        headers=bearer(),
    )
    assert confirmed.status_code == 200, confirmed.text
    saved = next(item for item in confirmed.json()["lines"] if item["code"] == "CAN")
    assert saved["shortageConfirmed"] is True
    assert saved["missingQty"] == "1"

    blocked = c.post(f"/api/v1/erp/attendances/{protocol}/picking/finish", headers=bearer())
    assert blocked.status_code == 422

    other = next(item for item in confirmed.json()["lines"] if item["code"] == "TAMPA")
    full = c.post(
        f"/api/v1/erp/attendances/{protocol}/picking/lines",
        json={"orderId": other["orderId"], "position": other["position"], "location": "B2", "quantity": "2"},
        headers=bearer(),
    )
    assert full.status_code == 200, full.text

    finished = c.post(f"/api/v1/erp/attendances/{protocol}/picking/finish", headers=bearer())
    assert finished.status_code == 200, finished.text
    done = finished.json()
    assert done["status"] == "conferring"
    assert done["running"] is False
    assert done["marks"]["sep"] == "ok"
    assert done["summary"]["missingItems"] == 1
    assert done["summary"]["initialValue"] == "60.00"
    assert done["summary"]["shortageValue"] == "5.00"
    assert any(event["action"] == "shortage" for event in done["events"])

    board = c.get("/api/v1/erp/attendances?q=digi", headers=bearer())
    assert board.status_code == 200
    assert board.json()["items"][0]["protocol"] == "DIGI-9"
    assert board.json()["summary"]["conferring"] == 1

    with erp_session_factory() as db:
        order = db.scalar(select(ErpSalesOrder).where(ErpSalesOrder.external_id == "10"))
        assert order.fulfillment_status == "conferring"


def test_kanban_move_sets_the_current_column(erp_cfg, erp_session_factory):
    erp_cfg()
    _seed(erp_session_factory)
    c = client()
    created = c.post(
        "/api/v1/erp/attendances",
        json={"customerCode": "c1", "digisacProtocol": "digi-k", "orderNumbers": ["100"]},
        headers=bearer(),
    )
    assert created.status_code == 201, created.text
    protocol = created.json()["protocol"]

    prep = c.post(f"/api/v1/erp/attendances/{protocol}/column", json={"column": "prep"}, headers=bearer())
    assert prep.status_code == 200, prep.text
    assert prep.json()["status"] == "conferring"
    assert prep.json()["marks"]["prep"] == "ok"
    assert prep.json()["marks"]["ship"] == "pending"
    assert prep.json()["running"] is False

    delivered = c.post(
        f"/api/v1/erp/attendances/{protocol}/column", json={"column": "delivered"}, headers=bearer(),
    )
    assert delivered.status_code == 200, delivered.text
    assert delivered.json()["status"] == "done"
    assert delivered.json()["marks"]["delivered"] == "ok"

    reopened = c.post(f"/api/v1/erp/attendances/{protocol}/column", json={"column": "open"}, headers=bearer())
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["status"] == "open"
    assert reopened.json()["marks"]["prep"] == "pending"
    assert reopened.json()["marks"]["delivered"] == "pending"
