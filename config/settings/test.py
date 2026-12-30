"""Settings de teste.

CI usa PostgreSQL (DATABASE_URL). Localmente, sem Postgres acessivel, e possivel rodar com
`DATABASE_URL=sqlite:///test.sqlite3` (so para desenvolvimento; a fonte da verdade e o CI).
"""

import os
from pathlib import Path

import environ

# O .env tem precedencia sobre os padroes locais abaixo (e nao sobrescreve o ambiente real).
environ.Env.read_env(Path(__file__).resolve().parent.parent.parent / ".env", overwrite=False)

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-insecure-secret-key")
os.environ.setdefault("JWT_SIGNING_KEY", "test-only-insecure-jwt-signing-key")
os.environ.setdefault("DATABASE_URL", "postgres://postgres:postgres@localhost:5432/autopediu")

from .base import *  # noqa: F403

DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]
CORS_ALLOWED_ORIGINS = ["http://localhost:5173"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # rapido nos testes
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
LOGGING_CONFIG = None  # nao reconfigurar logging nos testes
