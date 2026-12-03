import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.routers import store
from app.routers.store import trim_product


def test_catalogo_publico_guarda_nome_foto_e_codigo_da_variacao():
    item = trim_product({
        "produto_id": 10,
        "nome": "  Película  ",
        "codigo": "",
        "unidade": "UN",
        "imagem": "https://arquivos.mercos.com/foto.png",
        "grades_v3": [{"codigo": "2.1.001"}],
    })
    assert item == {
        "id": "10",
        "name": "Película",
        "code": "2.1.001",
        "image": "https://arquivos.mercos.com/foto.png",
        "unit": "UN",
    }


def test_catalogo_publico_ignora_item_sem_nome():
    assert trim_product({"produto_id": 1, "nome": "  "}) is None


def test_catalogo_publico_preserva_snapshot_apos_falha_na_sincronizacao(monkeypatch):
    engine = create_engine("sqlite://")
    store.StoreCatalogSnapshot.__table__.create(engine)
    monkeypatch.setattr(store, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(store, "_snapshot", None)
    products = [
        {"produto_id": i, "nome": f"Fône {i}", "codigo": f"XP-{i}", "preco": 20}
        for i in range(49)
    ]
    fail_second_page = False

    def mercos(request):
        if request.url.params.get("pagina") == "2":
            return httpx.Response(503) if fail_second_page else httpx.Response(200, json=products[48:])
        return httpx.Response(200, json=products[:48])

    client_factory = httpx.AsyncClient
    monkeypatch.setattr(
        store.httpx, "AsyncClient",
        lambda **kwargs: client_factory(transport=httpx.MockTransport(mercos), **kwargs),
    )
    asyncio.run(store.refresh_store_catalog())
    fail_second_page = True
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(store.refresh_store_catalog())
    store.load_store_catalog()

    def unexpected_live_request(*args):
        pytest.fail("A vitrine consultou o Mercos mesmo com uma cópia salva")

    monkeypatch.setattr(store, "_fetch_products", unexpected_live_request)
    app = FastAPI()
    app.include_router(store.router)
    with TestClient(app) as client:
        first = client.get("/api/v1/store/catalog")
        assert "stale-while-revalidate" in first.headers["Vercel-CDN-Cache-Control"]
        assert first.json()["hasMore"]
        assert "preco" not in first.json()["items"][0]
        last = client.get("/api/v1/store/catalog", params={"q": "fone", "page": 2}).json()
        assert [item["id"] for item in last["items"]] == ["48"]
        assert not last["hasMore"]
        code = client.get("/api/v1/store/catalog", params={"q": "XP-48"}).json()
        assert [item["id"] for item in code["items"]] == ["48"]
