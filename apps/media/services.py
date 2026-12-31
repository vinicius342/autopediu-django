"""Upload de imagem direto do navegador para o bucket (Cloudflare R2, D3).

O backend so autoriza: valida tipo/tamanho, escolhe a chave sob o prefixo da loja e devolve uma
URL PUT pre-assinada de curta duracao. O navegador envia o arquivo direto ao bucket e depois grava
`publicUrl` no recurso (`logoUrl`, `imageUrl`) pelas rotas de sempre.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from django.conf import settings
from django.utils import timezone
from rest_framework import status

from apps.core.exceptions import DomainError
from apps.stores.models import Store

from .presign import presign_url

CONTENT_TYPE_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
ALLOWED_KINDS = ("logo", "product", "pizza", "flavor")
MAX_IMAGE_BYTES = 2 * 1024 * 1024
UPLOAD_URL_EXPIRES_SECONDS = 300
UNAVAILABLE_MESSAGE = "Envio de imagens indisponível no momento."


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
