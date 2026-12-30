from __future__ import annotations

from typing import TYPE_CHECKING

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from rest_framework import status

from apps.accounts import selectors
from apps.core.exceptions import DomainError

from .tokens import TokenPair, issue_token_pair, revoke_all_refresh_tokens

if TYPE_CHECKING:
    from apps.accounts.models import User

INVALID_CREDENTIALS_MESSAGE = "E-mail ou senha inválidos."
WRONG_CURRENT_PASSWORD_MESSAGE = "Senha atual incorreta."  # noqa: S105


# Gerado no import (nao na 1a requisicao): igualar o tempo vale desde o primeiro login.
_DUMMY_HASH = make_password("senha-inexistente-para-igualar-tempo")


def authenticate_credentials(email: str, password: str) -> User:
    """Valida e-mail/senha. Mesma resposta (e custo de hash) para usuario inexistente, senha
    errada ou conta inativa."""
    user = selectors.get_user_by_email(email)
    if user is None:
        check_password(password, _DUMMY_HASH)
    elif not user.check_password(password) or not user.is_active:
        user = None
    if user is None:
        raise DomainError(
            "INVALID_CREDENTIALS",
            INVALID_CREDENTIALS_MESSAGE,
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return user


def login(email: str, password: str) -> tuple[User, TokenPair]:
    user = authenticate_credentials(email, password)
    return user, issue_token_pair(user, touch_last_login=True)


@transaction.atomic
def change_password(user: User, current_password: str, new_password: str) -> TokenPair:
    """Troca a senha, revoga todas as sessoes e devolve um par novo para a sessao atual."""
    if not user.check_password(current_password):
        raise DomainError("WRONG_PASSWORD", WRONG_CURRENT_PASSWORD_MESSAGE)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    revoke_all_refresh_tokens(user)
    return issue_token_pair(user)
