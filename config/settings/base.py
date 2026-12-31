"""Configuracoes comuns a todos os ambientes.

Valores sensiveis (SECRET_KEY, JWT_SIGNING_KEY, DATABASE_URL) vem do ambiente; dev/test
definem padroes locais antes de importar este modulo, prod exige as variaveis.
"""

from datetime import timedelta
from pathlib import Path
from typing import Any

import dj_database_url
import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY: str = env("DJANGO_SECRET_KEY")
DEBUG: bool = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS: list[str] = env.list("DJANGO_ALLOWED_HOSTS", default=[])

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # terceiros
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    # apps do projeto
    "apps.core",
    "apps.accounts",
    "apps.stores",
    "apps.catalog",
    "apps.customers",
    "apps.orders",
    "apps.billing",
    "apps.payments",
    "apps.media",
]

AUTH_USER_MODEL = "accounts.User"
# A unicidade do e-mail e garantida por UniqueConstraint(Lower("email")), que o check do Django
# nao reconhece como "unico" para o USERNAME_FIELD.
SILENCED_SYSTEM_CHECKS = ["auth.E003", "auth.W004"]

MIDDLEWARE = [
    "apps.core.middleware.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --- Banco (PostgreSQL 16 em producao) ---------------------------------------------------
DATABASES = {
    "default": dj_database_url.config(
        env="DATABASE_URL",
        conn_max_age=60,
        conn_health_checks=True,
    ),
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Cache em banco: compartilhado entre workers/replicas (usado pelo throttling do DRF).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "django_cache_table",
        # CULL_FREQUENCY=3: ao encher, descarta 1/3 (0 apagaria TUDO e zeraria os throttles).
        "OPTIONS": {"MAX_ENTRIES": 100_000, "CULL_FREQUENCY": 3},
    },
}

# --- Auth --------------------------------------------------------------------------------
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_RESET_TIMEOUT = 60 * 60  # 1 h

JWT_SIGNING_KEY: str = env("JWT_SIGNING_KEY")
SIMPLE_JWT: dict[str, Any] = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env.int("JWT_ACCESS_MINUTES", default=15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env.int("JWT_REFRESH_DAYS", default=7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "SIGNING_KEY": JWT_SIGNING_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# --- E-mail / links ------------------------------------------------------------------------
# Backend padrao: console (dev) / locmem (test) / Resend (prod); ver os modulos de settings.
FRONTEND_URL: str = env("FRONTEND_URL", default="http://localhost:5173").rstrip("/")
DEFAULT_FROM_EMAIL: str = env("DEFAULT_FROM_EMAIL", default="AutoPediu <no-reply@localhost>")
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
RESEND_API_KEY: str = env("RESEND_API_KEY", default="")

# --- Billing -----------------------------------------------------------------------------
# Assinatura criada no cadastro: preco em centavos e meses de trial.
BILLING_PRICE_CENTS: int = env.int("BILLING_PRICE_CENTS", default=3999)
TRIAL_PERIOD_MONTHS: int = env.int("TRIAL_PERIOD_MONTHS", default=3)
# Loja bloqueada: fatura pendente/rejeitada vencida ha mais de N dias (calculado na leitura, D6).
BILLING_BLOCK_THRESHOLD_DAYS: int = env.int("BILLING_BLOCK_THRESHOLD_DAYS", default=15)
# Hora local (STORE_TIME_ZONE) a partir da qual o `run_scheduled_jobs` roda os jobs diarios.
BILLING_DAILY_JOB_HOUR: int = env.int("BILLING_DAILY_JOB_HOUR", default=6)
# Validade do Pix criado (a doc do MP sugere no minimo 30 min; confirmar no sandbox). Um Pix
# pendente que ainda vale por pelo menos PIX_REUSE_MIN_REMAINING_MINUTES e reaproveitado.
PIX_EXPIRATION_MINUTES: int = env.int("PIX_EXPIRATION_MINUTES", default=30)
PIX_REUSE_MIN_REMAINING_MINUTES: int = env.int("PIX_REUSE_MIN_REMAINING_MINUTES", default=5)

# --- Mercado Pago ----------------------------------------------------------------------------
# Segredos SO pelo ambiente (obrigatorios em prod). Sem o segredo do webhook ele responde 503;
# sem o token, criar Pix responde 503. `notification_url` vem do servidor, nunca do front (D16).
MERCADOPAGO_ACCESS_TOKEN: str = env("MERCADOPAGO_ACCESS_TOKEN", default="").strip()
MERCADOPAGO_WEBHOOK_SECRET: str = env("MERCADOPAGO_WEBHOOK_SECRET", default="").strip()
MERCADOPAGO_NOTIFICATION_URL: str = env("MERCADOPAGO_NOTIFICATION_URL", default="").strip()
# Tolerancia do `ts` do x-signature (passado e futuro), em segundos. Padrao 300 (5 min).
MERCADOPAGO_WEBHOOK_TOLERANCE_SECONDS: int = env.int(
    "MERCADOPAGO_WEBHOOK_TOLERANCE_SECONDS", default=300
)

# --- Imagens (Cloudflare R2, D3) -------------------------------------------------------------
# Upload direto do navegador com URL PUT pre-assinada (apps.media). Tudo opcional: sem as cinco
# variaveis o upload responde 503 UPLOAD_UNAVAILABLE e o resto da API segue normal. Credenciais SO
# pelo ambiente. Endpoint do R2: https://<account_id>.r2.cloudflarestorage.com (regiao "auto").
MEDIA_STORAGE_ENDPOINT_URL: str = env("AWS_S3_ENDPOINT_URL", default="").strip().rstrip("/")
MEDIA_STORAGE_REGION: str = env("AWS_S3_REGION_NAME", default="auto").strip() or "auto"
MEDIA_STORAGE_BUCKET: str = env("AWS_STORAGE_BUCKET_NAME", default="").strip()
MEDIA_STORAGE_ACCESS_KEY_ID: str = env("AWS_ACCESS_KEY_ID", default="").strip()
MEDIA_STORAGE_SECRET_ACCESS_KEY: str = env("AWS_SECRET_ACCESS_KEY", default="").strip()
# URL publica do bucket (dominio do R2 ou CDN), usada para montar `publicUrl`.
MEDIA_PUBLIC_BASE_URL: str = env("MEDIA_PUBLIC_BASE_URL", default="").strip().rstrip("/")
# Cota diaria por loja (dia no fuso da loja): URLs autorizadas e bytes declarados. Acima: 429
# UPLOAD_QUOTA_EXCEEDED com Retry-After ate a meia-noite.
MEDIA_UPLOAD_DAILY_MAX_COUNT: int = env.int("MEDIA_UPLOAD_DAILY_MAX_COUNT", default=100)
MEDIA_UPLOAD_DAILY_MAX_BYTES: int = env.int("MEDIA_UPLOAD_DAILY_MAX_MB", default=100) * 1024 * 1024

# --- i18n / fuso -------------------------------------------------------------------------
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

# --- Estaticos (whitenoise) --------------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

# --- CORS (lista exata; JWT em header, sem cookies) ---------------------------------------
CORS_ALLOWED_ORIGINS: list[str] = env.list("CORS_ALLOWED_ORIGINS", default=[])
CORS_ALLOW_CREDENTIALS = False
# Retry-After: o front le o tempo de espera do 429 (o corpo tambem traz `retryAfter`).
CORS_EXPOSE_HEADERS = ["ETag", "X-Request-ID", "Retry-After"]
CORS_ALLOW_HEADERS = [
    "accept",
    "authorization",
    "content-type",
    "user-agent",
    "x-csrftoken",
    "x-requested-with",
    "if-none-match",
    "x-request-id",
]
CSRF_TRUSTED_ORIGINS: list[str] = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# --- DRF ---------------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["apps.core.renderers.EnvelopeJSONRenderer"],
    # So JSON por padrao; multipart volta via `parser_classes` na view de upload de imagem.
    "DEFAULT_PARSER_CLASSES": ["apps.core.parsers.SafeCamelCaseJSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_METADATA_CLASS": None,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.core.exceptions.exception_handler",
    "NUM_PROXIES": 1,  # Railway na frente: IP real = ultimo item de X-Forwarded-For
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "120/min",
        "user": "300/min",
        "customer_lookup": "20/min",
        "customer_lookup_phone": "10/min",
        "customer_write": "10/min",
        "order_create": "10/min",
        "order_create_phone": "5/min",
        "auth_login": "5/min",
        "auth_login_email": "20/hour",
        "password_change": "5/min",
        "auth_register": "5/hour",
        "password_reset": "3/hour",
        "orders_poll": "120/min",
        "pix_create": "10/min",
        "image_upload": "30/min",
        "mp_webhook": "120/min",
        "healthz": "60/min",
    },
}

# Setting TOP-LEVEL lida pelo djangorestframework-camel-case (nao fica dentro de REST_FRAMEWORK).
# Sem digito entre "_": `address1` fica `address1` (e UUID minusculo como chave de dict, em
# `pricesBySizeId`, nao ganha `_` entre letra e numero).
JSON_CAMEL_CASE = {"JSON_UNDERSCOREIZE": {"no_underscore_before_number": True}}

SPECTACULAR_SETTINGS = {
    "TITLE": "AutoPediu API",
    "DESCRIPTION": (
        "API do AutoPediu. Sucesso: {ok: true, data}; erros: {ok: false, code, message, ...}."
    ),
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
    "COMPONENT_SPLIT_REQUEST": True,
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.contrib.djangorestframework_camel_case.camelize_serializer_fields",
        "apps.core.schema.envelope_postprocessing_hook",
    ],
}

# --- Admin / logs ------------------------------------------------------------------------
ADMIN_URL: str = env("ADMIN_URL", default="admin/").strip("/") + "/"

LOG_LEVEL: str = env("LOG_LEVEL", default="INFO")
LOGGING: dict[str, Any] = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "apps.core.logging.RequestIdFilter"}},
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"},
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s %(request_id)s",
            "rename_fields": {"asctime": "timestamp", "levelname": "level"},
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["request_id"],
            "formatter": "plain",
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
}
