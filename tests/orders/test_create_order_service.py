"""Ramos do service `create_order` que o stack HTTP nao alcanca facilmente."""

import pytest
from django.db import IntegrityError

from apps.orders import selectors
from apps.orders.exceptions import OrderConflictError, OrderInvalidError
from apps.orders.models import Order
from apps.orders.services.create_order import create_order
from apps.stores.selectors import store_profile_queryset
from tests.orders.world import base_order


def snake(payload):
    """Mesmas chaves que o parser camelCase entregaria ao service."""
    from djangorestframework_camel_case.util import underscoreize

    return underscoreize(payload)


@pytest.mark.parametrize("raw", [None, [], "x", 5])
def test_corpo_que_nao_e_mapeamento_400(world, raw):
    with pytest.raises(OrderInvalidError, match=r"Pedido inválido\."):
        create_order(world.store, raw)


def test_service_cria_o_pedido_com_chaves_snake_case(world):
    store = store_profile_queryset().get(pk=world.store.pk)
    order = create_order(store, snake(base_order(world)))
    assert order.total_cents == 2500
    assert order.items.count() == 1


def test_integrity_error_sem_client_request_id_vira_409(world, monkeypatch):
    def boom(*args, **kwargs):
        raise IntegrityError("falha qualquer")

    monkeypatch.setattr(Order.objects, "create", boom)
    with pytest.raises(OrderConflictError, match=r"Conflito ao gravar"):
        create_order(world.store, snake(base_order(world)))


def test_integrity_error_com_id_mas_sem_pedido_vencedor_vira_409(world, monkeypatch):
    def boom(*args, **kwargs):
        raise IntegrityError("falha qualquer")

    monkeypatch.setattr(Order.objects, "create", boom)
    monkeypatch.setattr(selectors, "find_order_by_request_id", lambda *a, **k: None)
    with pytest.raises(OrderConflictError, match=r"Conflito ao gravar"):
        create_order(world.store, snake(base_order(world, clientRequestId="req-12345678")))
    assert Order.objects.count() == 0
