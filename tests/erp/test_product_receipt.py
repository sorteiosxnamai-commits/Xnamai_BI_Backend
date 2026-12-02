"""Planilha genérica de recebimento: cadastra o produto ou soma o estoque."""

from decimal import Decimal

from sqlalchemy import select

from app.erp.models import ErpProduct, ErpProductVariant
from tests.erp.helpers import bearer, client


def test_receipt_sheet_creates_then_adds_stock(erp_cfg, erp_session_factory):
    erp_cfg()
    c = client()
    created = c.post(
        "/api/v1/erp/products/receipts",
        json={"lines": [{
            "supplierId": "10",
            "supplierName": "Oficina",
            "orderNumber": "55",
            "receivedAt": "2026-12-02",
            "lot": "L1",
            "code": "CAN",
            "description": "Caneca",
            "variation": "Azul",
            "quantity": "4",
            "unitPrice": "12.50",
            "unit": "UN",
            "stockLocation": "A1",
            "grossWeight": "0.3",
            "height": "10",
            "length": "12",
            "width": "8",
            "ncm": "69120000",
            "imageUrl": "https://cdn.example/c.jpg",
            "onMercos": True,
        }]},
        headers=bearer(),
    )
    assert created.status_code == 200, created.text
    item = created.json()["items"][0]
    assert item["action"] == "created"
    assert item["externalStock"] == "4"
    assert item["stockLocation"] == "A1"
    product_id = item["id"]

    with erp_session_factory() as db:
        row = db.scalar(select(ErpProduct).where(ErpProduct.code == "CAN"))
        assert row is not None
        assert row.list_price == Decimal("12.50")
        assert row.cost_price == Decimal("12.50")
        assert row.lot == "L1"
        assert row.supplier_code == "10"
        assert row.publish_to_mercos is True
        assert "Oficina" in (row.notes or "")
        assert "55" in (row.notes or "")
        variant = db.scalar(select(ErpProductVariant).where(ErpProductVariant.product_id == row.id))
        assert variant is not None and variant.name == "Azul"
        assert variant.external_stock == Decimal("4")

    lookup = c.get("/api/v1/erp/products/lookup", params={"code": "can"}, headers=bearer())
    assert lookup.status_code == 200, lookup.text
    assert lookup.json()["found"] is True
    assert lookup.json()["id"] == product_id
    assert lookup.json()["externalStock"] == "4"
    assert lookup.json()["stockLocation"] == "A1"

    added = c.post(
        "/api/v1/erp/products/receipts",
        json={"lines": [{"productId": product_id, "code": "CAN", "quantity": "1.5"}]},
        headers=bearer(),
    )
    assert added.status_code == 200, added.text
    assert added.json()["items"][0]["action"] == "updated"
    assert added.json()["items"][0]["externalStock"] == "5.5"

    missing = c.get("/api/v1/erp/products/lookup", params={"code": "nao-existe"}, headers=bearer())
    assert missing.json()["found"] is False

    rejected = c.post(
        "/api/v1/erp/products/receipts",
        json={"lines": [
            {"description": "Sem preço"},
            {"description": "Ok", "unitPrice": "1", "code": "OK1", "quantity": "1"},
        ]},
        headers=bearer(),
    )
    assert rejected.status_code == 422, rejected.text
    listed = c.get("/api/v1/erp/products?search=OK1", headers=bearer())
    assert listed.json()["totalItems"] == 0
