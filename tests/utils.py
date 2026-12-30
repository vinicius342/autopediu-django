from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from django.db import IntegrityError, transaction


@contextmanager
def db_rejects() -> Iterator[None]:
    """Garante que o BANCO rejeita a operacao (savepoint para a transacao do teste seguir)."""
    with pytest.raises(IntegrityError), transaction.atomic():
        yield
