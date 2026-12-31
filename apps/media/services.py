"""Upload de imagem direto do navegador para o bucket (Cloudflare R2, D3).

O backend so autoriza: valida tipo/tamanho, escolhe a chave sob o prefixo da loja e devolve uma
URL PUT pre-assinada de curta duracao. O navegador envia o arquivo direto ao bucket e depois grava
`publicUrl` no recurso (`logoUrl`, `imageUrl`) pelas rotas de sempre.
"""

from __future__ import annotations

import datetime as dt
import math
import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone
from rest_framework import status

from apps.core.exceptions import DomainError
from apps.stores.models import Store
from apps.stores.services.availability import STORE_TIME_ZONE

from .models import ImageUploadGrant
from .presign import presign_url

CONTENT_TYPE_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
ALLOWED_KINDS = ("logo", "product", "pizza", "flavor")
MAX_IMAGE_BYTES = 2 * 1024 * 1024
UPLOAD_URL_EXPIRES_SECONDS = 300
UNAVAILABLE_MESSAGE = "Envio de imagens indisponível no momento."
QUOTA_MESSAGE = "Limite diário de envio de imagens atingido. Tente novamente amanhã."


@dataclass(frozen=True)
class ImageUpload:
    upload_url: str
    method: str
    content_type: str
    key: str
    public_url: str
    expires_in: int


@dataclass(frozen=True)
class StorageConfig:
    scheme: str
    host: str
    bucket: str
    region: str
    access_key: str
    secret_key: str
    public_base_url: str


def storage_config() -> StorageConfig | None:
    """Configuracao do bucket lida do ambiente; None se incompleta (upload desligado)."""
    endpoint = settings.MEDIA_STORAGE_ENDPOINT_URL
    values = (
        endpoint,
        settings.MEDIA_STORAGE_BUCKET,
        settings.MEDIA_STORAGE_ACCESS_KEY_ID,
        settings.MEDIA_STORAGE_SECRET_ACCESS_KEY,
        settings.MEDIA_PUBLIC_BASE_URL,
    )
    if not all(values):
        return None
    parts = urlsplit(endpoint)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return StorageConfig(
        scheme=parts.scheme,
        host=parts.netloc,
        bucket=settings.MEDIA_STORAGE_BUCKET,
        region=settings.MEDIA_STORAGE_REGION,
        access_key=settings.MEDIA_STORAGE_ACCESS_KEY_ID,
        secret_key=settings.MEDIA_STORAGE_SECRET_ACCESS_KEY,
        public_base_url=settings.MEDIA_PUBLIC_BASE_URL.rstrip("/"),
    )


def _local_day_bounds(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    local = now.astimezone(STORE_TIME_ZONE)
    start = dt.datetime.combine(local.date(), dt.time.min, tzinfo=STORE_TIME_ZONE)
    end = dt.datetime.combine(
        local.date() + dt.timedelta(days=1), dt.time.min, tzinfo=STORE_TIME_ZONE
    )
    return start, end


def _reserve_quota(store: Store, *, kind: str, key: str, content_type: str, size: int) -> None:
    """Registra a autorizacao dentro da cota diaria da loja. A trava na linha da loja serializa
    pedidos simultaneos (sem isso, varios passariam juntos pelo limite)."""
    now = timezone.now()
    start, end = _local_day_bounds(now)
    with transaction.atomic():
        Store.objects.select_for_update().filter(pk=store.pk).first()
        usage = ImageUploadGrant.objects.filter(
            store=store, created_at__gte=start, created_at__lt=end
        ).aggregate(count=Count("id"), total=Sum("size"))
        count = usage["count"] or 0
        total = usage["total"] or 0
        if (
            count + 1 > settings.MEDIA_UPLOAD_DAILY_MAX_COUNT
            or total + size > settings.MEDIA_UPLOAD_DAILY_MAX_BYTES
        ):
            raise DomainError(
                "UPLOAD_QUOTA_EXCEEDED",
                QUOTA_MESSAGE,
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                retry_after=max(1, math.ceil((end - now).total_seconds())),
            )
        ImageUploadGrant.objects.create(
            store=store, kind=kind, key=key, content_type=content_type, size=size, created_at=now
        )


def create_image_upload(store: Store, *, kind: str, content_type: str, size: int) -> ImageUpload:
    """Autoriza o envio de UMA imagem da loja. Tipo e tamanho ja validados pelo serializer;
    `content-type` e `content-length` vao assinados, entao o bucket recusa outro valor."""
    config = storage_config()
    if config is None:
        raise DomainError(
            "UPLOAD_UNAVAILABLE",
            UNAVAILABLE_MESSAGE,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    extension = CONTENT_TYPE_EXTENSIONS[content_type]
    # Nome novo a cada envio: a URL publica pode ficar em cache imutavel.
    key = f"stores/{store.pk}/{kind}/{uuid.uuid4().hex}.{extension}"
    _reserve_quota(store, kind=kind, key=key, content_type=content_type, size=size)
    url = presign_url(
        method="PUT",
        scheme=config.scheme,
        host=config.host,
        path=f"/{config.bucket}/{key}",
        access_key=config.access_key,
        secret_key=config.secret_key,
        region=config.region,
        now=timezone.now(),
        expires_in=UPLOAD_URL_EXPIRES_SECONDS,
        headers={"content-type": content_type, "content-length": str(size)},
    )
    return ImageUpload(
        upload_url=url,
        method="PUT",
        content_type=content_type,
        key=key,
        public_url=f"{config.public_base_url}/{key}",
        expires_in=UPLOAD_URL_EXPIRES_SECONDS,
    )


# --- URL de imagem gravada nos recursos (logoUrl/imageUrl) ------------------------------------

IMAGE_URL_HTTPS_MESSAGE = "A URL da imagem deve usar https."
IMAGE_URL_PREFIX_MESSAGE = "Envie a imagem pelo upload da loja antes de salvar."


def store_image_prefix(store: Store) -> str | None:
    """Prefixo publico das imagens da loja; None se o bucket nao estiver configurado."""
    base = settings.MEDIA_PUBLIC_BASE_URL.rstrip("/")
    return f"{base}/stores/{store.pk}/" if base else None


def _url_already_used_by_store(store: Store, url: str) -> bool:
    # Dado legado (ex.: imagem do Firebase migrada): reaproveitar a mesma URL da propria loja,
    # como ao duplicar um produto, continua permitido.
    from apps.catalog.models import Pizza, PizzaFlavor, Product

    return (
        store.logo_url == url
        or Product.objects.filter(store=store, image_url=url).exists()
        or Pizza.objects.filter(store=store, image_url=url).exists()
        or PizzaFlavor.objects.filter(store=store, image_url=url).exists()
    )


def image_url_error(store: Store, url: str, current: str | None = None) -> str | None:
    """Mensagem de erro se `url` nao puder ser gravada como imagem da loja; None se puder.

    Vazio limpa; o valor atual (ou um ja usado pela loja) e mantido mesmo sendo legado. Valor novo:
    https e, com o bucket configurado, sob o prefixo publico da loja.
    """
    if not url or url == current:
        return None
    prefix = store_image_prefix(store)
    if not url.startswith("https://"):
        message = IMAGE_URL_HTTPS_MESSAGE
    elif prefix and not url.startswith(prefix):
        message = IMAGE_URL_PREFIX_MESSAGE
    else:
        return None
    return None if _url_already_used_by_store(store, url) else message
