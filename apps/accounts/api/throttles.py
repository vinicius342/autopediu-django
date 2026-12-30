"""Throttles de autenticacao (taxas em `REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`).

As chaves usam hash (sem e-mail em claro no cache). Contam toda tentativa, nao so as falhas.
"""

from __future__ import annotations

import hashlib
from typing import Any

from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle


class FailFastThrottleMixin:
    """Avalia os throttles NA ORDEM e para no primeiro que bloqueia (o DRF avalia todos).
    Assim, quem ja foi barrado por IP nao grava linhas por e-mail no cache."""

    def check_throttles(self, request: Request) -> None:
        for throttle in self.get_throttles():  # type: ignore[attr-defined]
            if not throttle.allow_request(request, self):
                self.throttled(request, throttle.wait())  # type: ignore[attr-defined]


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


class LoginEmailThrottle(SimpleRateThrottle):
    """20/hora por e-mail, de qualquer IP (freia ataque distribuido a uma conta). Aceito: um
    terceiro consegue travar o login de um e-mail por ate 1 h."""

    scope = "auth_login_email"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {
            "scope": self.scope,
            "ident": _digest(_submitted_email(request)),
        }


class PasswordChangeThrottle(SimpleRateThrottle):
    """5/min por usuario autenticado (a senha atual e verificada com hash caro)."""

    scope = "password_change"

    def get_cache_key(self, request: Request, view: Any) -> str:
        return self.cache_format % {"scope": self.scope, "ident": str(request.user.pk)}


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
