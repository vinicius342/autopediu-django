from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any

import pytest
from django.db import IntegrityError, connections, transaction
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


def run_concurrently(fn: Callable[[int], Any], count: int) -> list[Any]:
    """Executa `fn(i)` em `count` threads (cada uma com sua conexao, fechada ao fim). Exige
    `@pytest.mark.django_db(transaction=True)`."""

    def task(index: int) -> Any:
        try:
            return fn(index)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(task, range(count)))
