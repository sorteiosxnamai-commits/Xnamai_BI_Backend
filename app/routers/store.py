"""Catálogo público da loja. Os preços do Mercos só aparecem depois do login do cliente."""

from __future__ import annotations

import json
import logging
import time
import unicodedata
import urllib.parse
import urllib.request
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Path, Query, Response
from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, SessionLocal
from app.services import store_photos

CATALOG_ORIGIN = "https://xnamai.meuspedidos.com.br"
LOGIN_URL = f"{CATALOG_ORIGIN}/entrar"
ACCESS_URL = f"{CATALOG_ORIGIN}/solicitar-acesso"
_TTL = 300.0
PAGE_SIZE = 48
_MAX_SYNC_PAGES = 300
_cache: dict[tuple[str, int], tuple[float, list[dict[str, Any]]]] = {}
_snapshot: list[dict[str, Any]] | None = None
_public_ids: set[str] = set()
log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/store", tags=["store"])


class StoreCatalogSnapshot(Base):
    __tablename__ = "store_catalog_snapshot"

    id: Mapped[int] = mapped_column(primary_key=True)
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def _image(item: dict[str, Any]) -> str | None:
    cover = _text(item.get("imagem"))
    if cover and cover.startswith("https://"):
        return cover
    for image in item.get("imagens") or []:
        if isinstance(image, str) and image.startswith("https://"):
            return image
    return None


def _code(item: dict[str, Any]) -> str | None:
    code = _text(item.get("codigo"))
    if code:
        return code
    for grade in item.get("grades_v3") or []:
        if isinstance(grade, dict):
            nested = _text(grade.get("codigo"))
            if nested:
                return nested
    return None


def trim_product(item: dict[str, Any]) -> dict[str, Any] | None:
    name = _text(item.get("nome"))
    product_id = item.get("produto_id")
    if not name or product_id is None:
        return None
    return {
        "id": str(product_id),
        "name": name,
        "code": _code(item),
        "image": _image(item),
        "unit": _text(item.get("unidade")),
    }


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in text if not unicodedata.combining(char))


def _parse_products(payload: Any, *, include_photo_sources: bool = False) -> list[dict[str, Any]]:
    if not isinstance(payload, list):
        raise ValueError("Unexpected public catalog response")
    items = []
    for row in payload:
        if not isinstance(row, dict) or not (item := trim_product(row)):
            continue
        if include_photo_sources:
            item["_photos"] = [url for url in row.get("imagens") or [] if isinstance(url, str)]
        items.append(item)
    return items


def load_store_catalog() -> None:
    global _snapshot, _public_ids
    with SessionLocal() as db:
        saved = db.get(StoreCatalogSnapshot, 1)
        _snapshot = saved.items if saved is not None else None
        _public_ids = {item["id"] for item in (_snapshot or [])}
    store_photos.load_store_photos()


async def refresh_store_catalog() -> None:
    global _snapshot, _public_ids
    products: dict[str, dict[str, Any]] = {}
    async with httpx.AsyncClient(
        timeout=12, headers={"Accept": "application/json", "User-Agent": "XnamaiERP/1.0"}
    ) as client:
        for page in range(1, _MAX_SYNC_PAGES + 1):
            response = await client.get(
                f"{CATALOG_ORIGIN}/api_b2b/v1/produtos",
                params={"pagina": page} if page > 1 else None,
            )
            response.raise_for_status()
            payload = response.json()
            items = _parse_products(payload, include_photo_sources=True)
            for item in items:
                products.setdefault(item["id"], item)
            if len(payload) < PAGE_SIZE:
                break
        else:
            raise RuntimeError("Public catalog exceeded the synchronization page limit")

    if not products:
        raise ValueError("Public catalog returned no products")

    snapshot = list(products.values())
    with SessionLocal() as db:
        db.merge(StoreCatalogSnapshot(id=1, items=snapshot))
        db.commit()
    _snapshot = snapshot
    _public_ids = set(products)
    log.info("Synchronized %s public store products", len(snapshot))


async def refresh_store_photos() -> None:
    if _snapshot:
        await store_photos.refresh_store_photos(_snapshot, CATALOG_ORIGIN)


def _snapshot_page(query: str, page: int) -> tuple[list[dict[str, Any]], int, int]:
    items = _snapshot or []
    terms = _normalize(query).split()
    if terms:
        matches = []
        for item in items:
            label = _normalize(f"{item['name']} {item['code'] or ''}")
            if all(term in label for term in terms):
                matches.append(item)
        items = matches
    total_pages = (len(items) + PAGE_SIZE - 1) // PAGE_SIZE
    page = min(page, max(total_pages, 1))
    offset = (page - 1) * PAGE_SIZE
    return items[offset:offset + PAGE_SIZE], page, total_pages


def _fetch_products(query: str, page: int) -> list[dict[str, Any]]:
    key = (query, page)
    now = time.monotonic()
    cached = _cache.get(key)
    if cached and now - cached[0] < _TTL:
        return cached[1]
    params: dict[str, str] = {}
    if query:
        params["busca"] = query
    if page > 1:
        params["pagina"] = str(page)
    url = f"{CATALOG_ORIGIN}/api_b2b/v1/produtos"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "XnamaiERP/1.0"},
    )
    with urllib.request.urlopen(request, timeout=4) as response:
        payload = json.load(response)
    items = _parse_products(payload)
    if len(_cache) >= 128 and key not in _cache:
        _cache.pop(next(iter(_cache)), None)
    _cache[key] = (time.monotonic(), items)
    return items


@router.get("/catalog")
def catalog(
    response: Response,
    q: str = Query(default="", max_length=80),
    page: int = Query(default=1, ge=1, le=_MAX_SYNC_PAGES),
):
    query = q.strip()
    total_pages = None
    unavailable = False
    try:
        if _snapshot is None:
            items = _fetch_products(query, page)
            has_more = page < _MAX_SYNC_PAGES and len(items) >= PAGE_SIZE
        else:
            items, page, total_pages = _snapshot_page(query, page)
            has_more = page < total_pages
    except (OSError, ValueError):
        items = []
        has_more = False
        unavailable = True
    response.headers["Cache-Control"] = "no-store" if unavailable else "public, max-age=30"
    if not unavailable and not query and page == 1:
        response.headers["Vercel-CDN-Cache-Control"] = "max-age=300, stale-while-revalidate=1800"
    return {
        "page": page,
        "query": query,
        "items": [
            {
                **{key: value for key, value in item.items() if key != "_photos"},
                "thumbnail": store_photos.thumbnail_path(item["id"]),
            }
            for item in items
        ],
        "hasMore": has_more,
        "totalPages": total_pages,
        "loginUrl": LOGIN_URL,
        "accessUrl": ACCESS_URL,
        "catalogUrl": f"{CATALOG_ORIGIN}/",
        "unavailable": unavailable,
    }


@router.get("/photos/{product_id}/{version}.webp")
def photo(
    product_id: str = Path(pattern=r"^[0-9]{1,80}$"),
    version: str = Path(pattern=r"^[a-f0-9]{64}$"),
):
    if product_id not in _public_ids:
        raise HTTPException(404)
    webp = store_photos.read_thumbnail(product_id, version)
    if webp is None:
        raise HTTPException(404)
    return Response(webp, media_type="image/webp", headers={
        "Cache-Control": "public, max-age=86400, immutable",
        "Vercel-CDN-Cache-Control": "max-age=86400",
    })
