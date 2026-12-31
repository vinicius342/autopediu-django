import pytest
from django.core.cache import cache
from rest_framework.test import APIClient
from rest_framework.throttling import SimpleRateThrottle

from tests.factories import StoreFactory
from tests.utils import owner_client


@pytest.fixture(autouse=True)
def _clear_throttle_cache(db):
    cache.clear()


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def store(db):
    return StoreFactory()


@pytest.fixture
def other_store(db):
    return StoreFactory()


@pytest.fixture
def auth_client(store) -> APIClient:
    """Client autenticado como dono de `store`."""
    return owner_client(store)


@pytest.fixture
def other_client(other_store) -> APIClient:
    return owner_client(other_store)


@pytest.fixture
def relaxed_throttles(monkeypatch):
    """Taxas altas: os testes de regra de negocio nao devem esbarrar nos throttles (que tem
    testes proprios, com as taxas reais)."""
    rates = dict.fromkeys(SimpleRateThrottle.THROTTLE_RATES, "100000/min")
    monkeypatch.setattr(SimpleRateThrottle, "THROTTLE_RATES", rates)
