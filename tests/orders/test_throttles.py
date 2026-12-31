"""Throttles reais da criacao de pedido: 10/min por IP e 5/min por (loja + telefone)."""

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.orders.models import Order
from tests.orders.world import base_order


@pytest.fixture(autouse=True)
def _clean(db):
    cache.clear()


def place(world, payload, ip="10.0.0.1", store=None):
    return APIClient().post(
        f"/api/v1/public/stores/{(store or world.store).pk}/orders",
        payload,
        format="json",
        HTTP_X_FORWARDED_FOR=ip,
    )


def test_10_pedidos_por_minuto_por_ip_com_telefones_diferentes(world):
    for i in range(10):
        response = place(world, base_order(world, phoneNumber=f"1199999{i:04d}"))
        assert response.status_code == 201, (i, response.content)
    blocked = place(world, base_order(world, phoneNumber="11999990099"))
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "RATE_LIMITED"
    assert int(blocked["Retry-After"]) >= 1
    assert Order.objects.count() == 10
    # outro IP: livre
    assert (
        place(world, base_order(world, phoneNumber="11999990099"), ip="10.0.0.2").status_code == 201
    )


def test_5_pedidos_por_minuto_por_telefone_com_ips_diferentes(world):
    for i in range(5):
        assert place(world, base_order(world), ip=f"10.1.0.{i}").status_code == 201, i
    blocked = place(world, base_order(world), ip="10.1.9.9")
    assert blocked.status_code == 429
    assert Order.objects.count() == 5
    # a mascara nao burla: mesmo telefone normalizado
    assert (
        place(world, base_order(world, phoneNumber="(11) 99999-0001"), ip="10.1.9.8").status_code
        == 429
    )
    # outro telefone passa
    assert (
        place(world, base_order(world, phoneNumber="11999990009"), ip="10.1.9.9").status_code == 201
    )


def test_cota_por_telefone_e_por_loja(world):
    from tests.factories import CustomerFactory, ProductFactory

    for i in range(5):
        place(world, base_order(world), ip=f"10.2.0.{i}")
    customer = CustomerFactory(store=world.other)
    product = ProductFactory(store=world.other, category=world.cat_x)
    other = base_order(
        world, customerId=str(customer.pk), items=[{"productId": str(product.pk), "quantity": 1}]
    )
    assert place(world, other, ip="10.2.9.9", store=world.other).status_code == 201


def test_reenvio_idempotente_tambem_consome_a_cota(world):
    for _ in range(5):
        assert place(world, base_order(world, clientRequestId="req-12345678")).status_code == 201
    assert place(world, base_order(world, clientRequestId="req-12345678")).status_code == 429
    assert Order.objects.count() == 1


def test_pedido_invalido_tambem_conta(world):
    for _ in range(10):
        assert (
            place(world, base_order(world, paymentMethod="bitcoin", phoneNumber="")).status_code
            == 400
        )
    assert (
        place(world, base_order(world, paymentMethod="bitcoin", phoneNumber="")).status_code == 429
    )


def test_telefone_com_lixo_ou_ausente_so_conta_no_ip(world):
    for _ in range(10):
        assert place(world, {"phoneNumber": {"a": 1}}).status_code == 400
    assert place(world, {"phoneNumber": {"a": 1}}).status_code == 429


def test_429_vem_antes_de_qualquer_validacao_e_nao_grava(world):
    for i in range(10):
        place(world, base_order(world, phoneNumber=f"1199999{i:04d}"))
    before = Order.objects.count()
    assert place(world, base_order(world, phoneNumber="11999990099")).status_code == 429
    assert Order.objects.count() == before


def test_listar_pedidos_do_cliente_nao_consome_a_cota_de_criar(world):
    for i in range(10):
        place(world, base_order(world, phoneNumber=f"1199999{i:04d}"))
    client = APIClient()
    for _ in range(3):
        response = client.get(
            f"/api/v1/public/stores/{world.store.pk}/customers/{world.u1.pk}/orders",
            HTTP_X_FORWARDED_FOR="10.0.0.1",
        )
        assert response.status_code == 200
