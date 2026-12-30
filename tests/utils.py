from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken


@contextmanager
def db_rejects() -> Iterator[None]:
    """Garante que o BANCO rejeita a operacao (savepoint para a transacao do teste seguir)."""
    with pytest.raises(IntegrityError), transaction.atomic():
        yield


def authenticate(client: APIClient, user: Any) -> APIClient:
    """Autentica o client como `user` com um access token JWT real (sem passar pelo login, F2)."""
    token = AccessToken.for_user(user)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def owner_client(store: Any) -> APIClient:
    """APIClient autenticado como dono da `store`."""
    return authenticate(APIClient(), store.owner)
