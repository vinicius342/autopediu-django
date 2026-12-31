from __future__ import annotations

from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.orders.models import Order
from tests.orders.world import World, build_world
from tests.utils import run_concurrently  # noqa: F401 (reexport para os testes de pedido)

STORE_ORDERS = "/api/v1/public/stores/{}/orders"


@pytest.fixture
def world(db) -> World:
    return build_world()


class OrderClient:
    """Cliente publico do autoatendimento: POST de pedido na loja do mundo."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.http = APIClient()

    def create(self, payload: Any, store: Any = None, **kwargs: Any):
        store = store or self.world.store
        return self.http.post(STORE_ORDERS.format(store.pk), payload, format="json", **kwargs)

    def ok(self, payload: dict[str, Any], total: int | None = None) -> dict[str, Any]:
        response = self.create(payload)
        assert response.status_code == 201, response.content
        body = response.json()
        assert body["ok"] is True
        if total is not None:
            assert body["data"]["total"] == total
        return body["data"]

    def rejected(self, payload: Any, status: int, code: str | None = None) -> dict[str, Any]:
        before = Order.objects.count()
        response = self.create(payload)
        assert response.status_code == status, response.content
        body = response.json()
        assert body["ok"] is False
        if code is not None:
            assert body["code"] == code, body
        assert Order.objects.count() == before, "nenhum pedido pode ser gravado"
        return body


@pytest.fixture
def api(world, relaxed_throttles) -> OrderClient:
    return OrderClient(world)
