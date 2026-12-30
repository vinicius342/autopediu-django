import os
from pathlib import Path

import environ

# O .env tem precedencia sobre os padroes locais abaixo (e nao sobrescreve o ambiente real).
environ.Env.read_env(Path(__file__).resolve().parent.parent.parent / ".env", overwrite=False)

os.environ.setdefault("DJANGO_SECRET_KEY", "dev-only-insecure-secret-key")
os.environ.setdefault("JWT_SIGNING_KEY", "dev-only-insecure-jwt-signing-key")
os.environ.setdefault("DATABASE_URL", "postgres://postgres:postgres@localhost:5432/autopediu")

from .base import *  # noqa: F403
from .base import env

DEBUG = env.bool("DJANGO_DEBUG", default=True)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "[::1]"])
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=["http://localhost:5173"])
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
