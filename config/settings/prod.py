from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import (
    ALLOWED_HOSTS,
    DEFAULT_FROM_EMAIL,
    FRONTEND_URL,
    JWT_SIGNING_KEY,
    LOGGING,
    MEDIA_PUBLIC_BASE_URL,
    MEDIA_STORAGE_ACCESS_KEY_ID,
    MEDIA_STORAGE_BUCKET,
    MEDIA_STORAGE_ENDPOINT_URL,
    MEDIA_STORAGE_SECRET_ACCESS_KEY,
    MERCADOPAGO_ACCESS_TOKEN,
    MERCADOPAGO_NOTIFICATION_URL,
    MERCADOPAGO_WEBHOOK_SECRET,
    RESEND_API_KEY,
    SECRET_KEY,
    env,
)

DEBUG = False

_FORBIDDEN_KEY_PREFIXES = ("dev-only-", "test-only-", "build-only-")


def _validate_secret(name: str, value: str) -> None:
    if len(value) < 32:
        raise ImproperlyConfigured(f"{name} deve ter pelo menos 32 caracteres.")
    if value.startswith(_FORBIDDEN_KEY_PREFIXES):
        raise ImproperlyConfigured(f"{name} nao pode usar um valor de dev/test/build.")


_validate_secret("DJANGO_SECRET_KEY", SECRET_KEY)
_validate_secret("JWT_SIGNING_KEY", JWT_SIGNING_KEY)
if SECRET_KEY == JWT_SIGNING_KEY:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY e JWT_SIGNING_KEY devem ser distintos.")
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS e obrigatorio em producao.")
if "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS nao pode conter '*'.")
# Healthcheck da Railway chega com este Host.
ALLOWED_HOSTS = [*ALLOWED_HOSTS, "healthcheck.railway.app"]

if not RESEND_API_KEY:
    raise ImproperlyConfigured("RESEND_API_KEY e obrigatorio em producao.")
if "@localhost" in DEFAULT_FROM_EMAIL or "@" not in DEFAULT_FROM_EMAIL:
    raise ImproperlyConfigured("DEFAULT_FROM_EMAIL deve usar um dominio verificado em producao.")
if not FRONTEND_URL.startswith("https://"):
    raise ImproperlyConfigured("FRONTEND_URL deve ser https em producao (link de reset de senha).")

EMAIL_BACKEND = "apps.core.email.ResendEmailBackend"

# Mercado Pago (F4): web e cron usam a mesma imagem e as mesmas variaveis.
if not MERCADOPAGO_ACCESS_TOKEN:
    raise ImproperlyConfigured("MERCADOPAGO_ACCESS_TOKEN e obrigatorio em producao.")
if not MERCADOPAGO_WEBHOOK_SECRET:
    raise ImproperlyConfigured("MERCADOPAGO_WEBHOOK_SECRET e obrigatorio em producao.")
if not MERCADOPAGO_NOTIFICATION_URL.startswith("https://"):
    raise ImproperlyConfigured("MERCADOPAGO_NOTIFICATION_URL deve ser uma URL https em producao.")

# Imagens (R2): opcionais (sem elas o upload responde 503), mas se definidas precisam ser https.
for _name, _url in (
    ("AWS_S3_ENDPOINT_URL", MEDIA_STORAGE_ENDPOINT_URL),
    ("MEDIA_PUBLIC_BASE_URL", MEDIA_PUBLIC_BASE_URL),
):
    if _url and not _url.startswith("https://"):
        raise ImproperlyConfigured(f"{_name} deve ser uma URL https em producao.")
# Tudo ou nada: configuracao parcial desligaria o upload em silencio (503) em producao.
_R2_VARS = {
    "AWS_S3_ENDPOINT_URL": MEDIA_STORAGE_ENDPOINT_URL,
    "AWS_STORAGE_BUCKET_NAME": MEDIA_STORAGE_BUCKET,
    "AWS_ACCESS_KEY_ID": MEDIA_STORAGE_ACCESS_KEY_ID,
    "AWS_SECRET_ACCESS_KEY": MEDIA_STORAGE_SECRET_ACCESS_KEY,
    "MEDIA_PUBLIC_BASE_URL": MEDIA_PUBLIC_BASE_URL,
}
_r2_missing = [name for name, value in _R2_VARS.items() if not value]
if 0 < len(_r2_missing) < len(_R2_VARS):
    raise ImproperlyConfigured(
        "Configuracao do R2 incompleta: defina todas as variaveis ou nenhuma. Faltando: "
        + ", ".join(_r2_missing)
    )

ADMIN_URL = env("ADMIN_URL").strip("/") + "/"  # obrigatorio, sem padrao

# --- Hardening (secao 10) ------------------------------------------------------------------
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_REDIRECT_EXEMPT = [r"^healthz"]
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=3600)  # subir p/ 31536000 depois
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False)
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

LOGGING["handlers"]["console"]["formatter"] = "json"
