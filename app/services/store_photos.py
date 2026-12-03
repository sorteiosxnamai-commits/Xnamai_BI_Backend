"""Persist WebP thumbnails for products in the public store catalog."""

import asyncio
import hashlib
import re
import time
from io import BytesIO
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps
from sqlalchemy import LargeBinary, String, select
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, SessionLocal
from app.erp.config import erp_settings
from app.erp.models.commercial import ErpProduct
from app.erp.services.product_images import media_from_payload

_BATCH_SIZE = 96
_MAX_DOWNLOAD = 8 * 1024 * 1024
_RETRY_MISSING = 3600
_RETRY_ERROR = 600
_cached: dict[str, tuple[str, str, str | None]] = {}
_retry_at: dict[str, float] = {}


class StorePhoto(Base):
    __tablename__ = "store_photos"

    product_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(1000), nullable=False)
    catalog_source: Mapped[str | None] = mapped_column(String(1000))
    webp: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


def load_store_photos() -> None:
    global _cached
    with SessionLocal() as db:
        rows = db.execute(select(StorePhoto.product_id, StorePhoto.version, StorePhoto.source, StorePhoto.catalog_source))
        _cached = {product_id: (version, source, catalog_source) for product_id, version, source, catalog_source in rows}


def thumbnail_path(product_id: str) -> str | None:
    photo = _cached.get(product_id)
    return f"/api/v1/store/photos/{product_id}/{photo[0]}.webp" if photo else None


def read_thumbnail(product_id: str, version: str) -> bytes | None:
    with SessionLocal() as db:
        return db.scalar(select(StorePhoto.webp).where(
            StorePhoto.product_id == product_id, StorePhoto.version == version
        ))


def _allowed_url(value: str | None) -> bool:
    if not value or len(value) > 1000:
        return False
    try:
        url = urlsplit(value)
    except ValueError:
        return False
    return (
        url.scheme == "https"
        and url.netloc == "arquivos.mercos.com"
        and re.fullmatch(r"/media/imagem_produto/301998/[A-Za-z0-9_.-]+\.(?:png|jpe?g|webp|gif)", url.path, re.I) is not None
    )


def _make_webp(content: bytes) -> bytes:
    with Image.open(BytesIO(content), formats=("JPEG", "PNG", "WEBP", "GIF")) as image:
        if image.width * image.height > 24_000_000:
            raise ValueError("Store photo exceeds the pixel limit")
        image = ImageOps.exif_transpose(image)
        image.thumbnail((640, 640), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, "WEBP", quality=72, method=4)
        return output.getvalue()


async def _download(client: httpx.AsyncClient, url: str) -> bytes:
    content = bytearray()
    async with client.stream("GET", url) as response:
        response.raise_for_status()
        async for chunk in response.aiter_bytes(chunk_size=65536):
            if len(content) + len(chunk) > _MAX_DOWNLOAD:
                raise ValueError("Store photo exceeds the download limit")
            content.extend(chunk)
    return await asyncio.to_thread(_make_webp, bytes(content))


async def _detail_sources(client: httpx.AsyncClient, origin: str, product_id: str) -> list[str]:
    async def detail(external_id: str) -> dict:
        response = await client.get(f"{origin}/api_b2b/v1/produtos/{external_id}")
        if response.status_code in (404, 410):
            return media_from_payload(None)
        response.raise_for_status()
        return media_from_payload(response.json())

    media = await detail(product_id)
    parent = media["parentId"]
    if not media["images"] and parent and parent.isascii() and parent.isdecimal() and parent != product_id:
        return (await detail(parent))["images"]
    return media["images"]


def _erp_sources(product_ids: list[str]) -> dict[str, list[str]]:
    connection_id = erp_settings().erp_connection_id
    with SessionLocal() as db:
        rows = db.execute(select(ErpProduct.external_id, ErpProduct.image_url, ErpProduct.photos).where(
            ErpProduct.connection_id == connection_id,
            ErpProduct.external_id.in_(product_ids),
        ))
        return {
            external_id: [url for url in [cover, *(photos or [])] if isinstance(url, str)]
            for external_id, cover, photos in rows
        }


async def refresh_store_photos(products: list[dict], origin: str) -> None:
    now = time.monotonic()
    pending = []
    for product in products:
        product_id = product["id"]
        saved = _cached.get(product_id)
        if (
            product_id.isascii()
            and product_id.isdecimal()
            and now >= _retry_at.get(product_id, 0)
            and (saved is None or saved[2] != product["image"] or product["image"] is None)
        ):
            pending.append(product)
    if not pending:
        return
    pending.sort(key=lambda product: (product["id"] in _cached, _retry_at.get(product["id"], 0)))
    pending = pending[:_BATCH_SIZE]
    erp = _erp_sources([product["id"] for product in pending])
    semaphore = asyncio.Semaphore(6)

    async def fetch(product: dict) -> StorePhoto | None:
        product_id = product["id"]
        catalog_source = product["image"]
        saved = _cached.get(product_id)
        sources = [catalog_source, *product.get("_photos", []), *erp.get(product_id, [])]
        error = False
        async with semaphore:
            for use_detail in (False, True):
                if use_detail:
                    try:
                        sources = await _detail_sources(client, origin, product_id)
                    except (httpx.HTTPError, ValueError):
                        error = True
                        break
                for source in dict.fromkeys(sources):
                    if not _allowed_url(source):
                        continue
                    if saved and source == saved[1] and catalog_source == saved[2]:
                        _retry_at[product_id] = now + _RETRY_MISSING
                        return None
                    try:
                        webp = await _download(client, source)
                    except (httpx.HTTPError, OSError, ValueError, Image.DecompressionBombError):
                        error = True
                        continue
                    return StorePhoto(
                        product_id=product_id, version=hashlib.sha256(webp).hexdigest(),
                        source=source, catalog_source=catalog_source, webp=webp,
                    )
        _retry_at[product_id] = now + (_RETRY_ERROR if error else _RETRY_MISSING)
        return None

    async with httpx.AsyncClient(timeout=8, headers={"User-Agent": "XnamaiERP/1.0"}) as client:
        photos = [photo for photo in await asyncio.gather(*(fetch(product) for product in pending)) if photo]
    if photos:
        with SessionLocal() as db:
            for photo in photos:
                db.merge(photo, load=True)
            db.commit()
        for photo in photos:
            _cached[photo.product_id] = (photo.version, photo.source, photo.catalog_source)
            _retry_at[photo.product_id] = now + _RETRY_MISSING
