from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import exceptions

from apps.accounts import selectors
from apps.core.exceptions import DomainError

from .tokens import revoke_all_refresh_tokens

if TYPE_CHECKING:
    from apps.accounts.models import User

logger = logging.getLogger(__name__)

INVALID_RESET_LINK_MESSAGE = "Link de redefinição inválido ou expirado."
EMAIL_SUBJECT = "Redefinição de senha - AutoPediu"
EMAIL_BODY = (
    "Olá!\n\n"
    "Recebemos um pedido para redefinir a senha da sua conta no AutoPediu.\n"
    "Para criar uma nova senha, acesse o link abaixo (válido por 1 hora):\n\n"
    "{link}\n\n"
    "Se você não fez esse pedido, ignore este e-mail: sua senha continua a mesma.\n"
)


def build_reset_link(user: User) -> str:
    query = urlencode(
        {
            "uid": urlsafe_base64_encode(force_bytes(str(user.pk))),
            "token": default_token_generator.make_token(user),
        }
    )
    return f"{settings.FRONTEND_URL}/reset-password?{query}"


def request_password_reset(email: str) -> None:
    """Envia o e-mail de redefinicao se a conta existir e estiver ativa.

    Nao devolve nada nem levanta erro por conta inexistente ou falha de envio: o endpoint
    responde sempre igual (anti-enumeracao). Falhas de envio sao so registradas no log.
    """
    user = selectors.get_user_by_email(email)
    if user is None or not user.is_active:
        return
    try:
        send_mail(
            EMAIL_SUBJECT,
            EMAIL_BODY.format(link=build_reset_link(user)),
            None,
            [user.email],
        )
    except Exception:
        logger.exception("password_reset_email_failed", extra={"user_id": str(user.pk)})


def _invalid_link() -> DomainError:
    return DomainError("INVALID_RESET_TOKEN", INVALID_RESET_LINK_MESSAGE)


def _user_from_uid(uid: str) -> uuid.UUID:
    try:
        return uuid.UUID(force_str(urlsafe_base64_decode(uid)))
    except (ValueError, TypeError, OverflowError, UnicodeDecodeError):
        raise _invalid_link() from None


@transaction.atomic
def confirm_password_reset(uid: str, token: str, new_password: str) -> None:
    """Define a nova senha. Token uso unico (muda com a senha/last_login) e expira em 1 h.

    O usuario e travado (`select_for_update`) e o token reconferido: de duas confirmacoes
    concorrentes com o mesmo link, so a primeira vence. Revoga todas as sessoes (refresh).
    """
    user_pk = _user_from_uid(uid)
    user: User | None = (
        get_user_model().objects.select_for_update().filter(pk=user_pk, is_active=True).first()
    )
    if user is None or not default_token_generator.check_token(user, token):
        raise _invalid_link()
    try:
        validate_password(new_password, user)
    except DjangoValidationError as exc:
        raise exceptions.ValidationError({"new_password": list(exc.messages)}) from exc
    user.set_password(new_password)
    user.save(update_fields=["password"])
    revoke_all_refresh_tokens(user)
