"""Throttles de autenticacao (taxas em `REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`).

As chaves usam hash (sem e-mail em claro no cache). Contam toda tentativa, nao so as falhas.
"""

from __future__ import annotations

import hashlib
from typing import Any

from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle


def _digest(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


def _submitted_email(request: Request) -> str:
    data = request.data
    email = data.get("email") if hasattr(data, "get") else None
    return email.strip().lower() if isinstance(email, str) else ""


class LoginThrottle(SimpleRateThrottle):
    """5/min por IP + e-mail enviado (existente ou nao, para nao revelar nada)."""

    scope = "auth_login"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {
            "scope": self.scope,
            "ident": _digest(self.get_ident(request), _submitted_email(request)),
        }


class RegisterThrottle(SimpleRateThrottle):
    """5/hora por IP."""

    scope = "auth_register"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PasswordResetEmailThrottle(SimpleRateThrottle):
    """3/hora por e-mail enviado (nao enumera: conta mesmo se o e-mail nao existe)."""

    scope = "password_reset"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {
            "scope": self.scope,
            "ident": "email-" + _digest(_submitted_email(request)),
        }


class PasswordResetIpThrottle(SimpleRateThrottle):
    """3/hora por IP."""

    scope = "password_reset"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": "ip-" + self.get_ident(request)}
