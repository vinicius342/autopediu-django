"""Emissao, rotacao e revogacao de tokens JWT (simplejwt + blacklist)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.db import transaction
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

if TYPE_CHECKING:
    from apps.accounts.models import User


class InvalidRefreshToken(Exception):
    """Refresh invalido, expirado, ja usado/revogado ou de usuario inativo."""


@dataclass(frozen=True)
class TokenPair:
    access: str
    refresh: str


def _pair(refresh: RefreshToken, user: User) -> TokenPair:
    store = getattr(user, "store", None)
    if store is not None:
        # Informativo: a autorizacao usa sempre `request.user.store`, nunca o claim.
        refresh["store_id"] = str(store.pk)
    return TokenPair(access=str(refresh.access_token), refresh=str(refresh))


def issue_token_pair(user: User, *, touch_last_login: bool = False) -> TokenPair:
    refresh = RefreshToken.for_user(user)
    if touch_last_login:
        update_last_login(type(user), user)
    return _pair(refresh, user)


@transaction.atomic
def rotate_refresh_token(token: str) -> TokenPair:
    """Troca um refresh valido por um par novo e invalida o antigo (uso unico).

    O `get_or_create` da blacklist e atomico: de duas chamadas concorrentes com o mesmo token,
    so uma "cria" a entrada e segue; a outra e rejeitada.
    """
    try:
        refresh = RefreshToken(token)  # type: ignore[arg-type]  # verifica assinatura, exp, blacklist
    except TokenError as exc:
        raise InvalidRefreshToken from exc

    user_id = refresh.payload.get(api_settings.USER_ID_CLAIM)
    # Trava a linha do usuario: serializa com `revoke_all_refresh_tokens`, que nao perde um
    # refresh recem-emitido por esta rotacao.
    user = (
        get_user_model().objects.select_for_update().filter(pk=user_id, is_active=True).first()
        if user_id
        else None
    )
    if user is None:
        raise InvalidRefreshToken

    # simplejwt devolve `(BlacklistedToken, created)` (os stubs dizem so BlacklistedToken).
    result: Any = refresh.blacklist()
    if not result[1]:
        raise InvalidRefreshToken

    refresh.set_jti()
    refresh.set_exp()
    refresh.set_iat()
    refresh.outstand()
    return _pair(refresh, user)


def revoke_refresh_token(token: str, user: User | None = None) -> bool:
    """Revoga um refresh. Idempotente: token invalido/expirado/ja revogado conta como ja revogado
    (True). Com `user`, token de outro usuario NAO e revogado (False). Sem `user` (logout so com o
    refresh), a posse do refresh basta: quem o tem ja poderia usa-lo, revoga-lo nao amplia nada."""
    try:
        refresh = RefreshToken(token)  # type: ignore[arg-type]
    except TokenError:
        return True
    if user is not None and str(refresh.payload.get(api_settings.USER_ID_CLAIM)) != str(user.pk):
        return False
    refresh.blacklist()
    return True


@transaction.atomic
def revoke_all_refresh_tokens(user: User) -> int:
    """Invalida todos os refresh tokens ainda nao revogados do usuario (todas as sessoes).

    Trava a linha do usuario (mesmo lock da rotacao): uma rotacao concorrente termina antes (e o
    token novo entra na lista) ou espera e e rejeitada por ja estar revogada.
    """
    get_user_model().objects.select_for_update().filter(pk=user.pk).first()
    pending = list(OutstandingToken.objects.filter(user=user, blacklistedtoken__isnull=True))
    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token=t) for t in pending], ignore_conflicts=True
    )
    return len(pending)


def flush_expired_tokens(now: Any = None) -> int:
    """Mesmo efeito do `flushexpiredtokens` do simplejwt (apaga os `OutstandingToken` vencidos e,
    em cascata, a blacklist deles); devolve quantos foram apagados. Job diario (F4)."""
    from django.utils import timezone

    expired = OutstandingToken.objects.filter(expires_at__lte=now or timezone.now())
    _, per_model = expired.delete()
    return per_model.get(OutstandingToken._meta.label, 0)
