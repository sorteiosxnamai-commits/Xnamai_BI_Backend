"""Catálogo público da loja. Os preços do Mercos só aparecem depois do login do cliente."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from fastapi import APIRouter, Query

CATALOG_ORIGIN = "https://xnamai.meuspedidos.com.br"
LOGIN_URL = f"{CATALOG_ORIGIN}/entrar"
ACCESS_URL = f"{CATALOG_ORIGIN}/solicitar-acesso"
_TTL = 300.0
_cache: dict[tuple[str, int], tuple[float, list[dict[str, Any]]]] = {}

router = APIRouter(prefix="/api/v1/store", tags=["store"])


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
    with urllib.request.urlopen(request, timeout=12) as response:
        payload = json.load(response)
    rows = payload if isinstance(payload, list) else []
    items = [trimmed for row in rows if isinstance(row, dict) and (trimmed := trim_product(row))]
    _cache[key] = (now, items)
    return items


@router.get("/catalog")
def catalog(
    q: str = Query(default="", max_length=80),
    page: int = Query(default=1, ge=1, le=30),
):
    query = q.strip()
    try:
        items = _fetch_products(query, page)
        unavailable = False
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        items = []
        unavailable = True
    return {
        "page": page,
        "query": query,
        "items": items,
        "loginUrl": LOGIN_URL,
        "accessUrl": ACCESS_URL,
        "catalogUrl": f"{CATALOG_ORIGIN}/",
        "unavailable": unavailable,
    }
