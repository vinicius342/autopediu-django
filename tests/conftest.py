import pytest
from django.core.cache import cache
from rest_framework.test import APIClient


@pytest.fixture(autouse=True)
def _clear_throttle_cache(db):
    cache.clear()


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()
