"""GET /public/stores/{storeId}/customers/{customerId}/orders: so pedidos da loja da URL."""

import datetime as dt

import pytest
from rest_framework.test import APIClient

from tests.factories import CustomerFactory, OrderFactory, OrderItemFactory, StoreFactory
from tests.orders.world import base_order, sid

URL = "/api/v1/public/stores/{}/customers/{}/orders"


@pytest.fixture
def client():
    return APIClient()


def test_lista_so_os_pedidos_do_cliente_na_loja_do_mais_novo_ao_mais_antigo(client, store):
    customer = CustomerFactory(store=store)
    older = OrderFactory(store=store, customer=customer)
    newer = OrderFactory(store=store, customer=customer)
    type(older).objects.filter(pk=older.pk).update(
        created_at=newer.created_at - dt.timedelta(hours=1)
    )
    OrderFactory(store=store, customer=CustomerFactory(store=store))  # outro cliente
    OrderItemFactory(order=newer)
    response = client.get(URL.format(store.pk, customer.pk))
    assert response.status_code == 200
    data = response.json()["data"]
    assert [o["id"] for o in data] == [str(newer.pk), str(older.pk)]
    assert len(data[0]["items"]) == 1
    assert "requestFingerprint" not in response.content.decode()


def test_cliente_de_outra_loja_ou_loja_errada_404(client, store, other_store):
    customer = CustomerFactory(store=store)
    OrderFactory(store=store, customer=customer)
    assert client.get(URL.format(other_store.pk, customer.pk)).status_code == 404  # loja errada
    stranger = CustomerFactory(store=other_store)
    assert client.get(URL.format(store.pk, stranger.pk)).status_code == 404


def test_o_mesmo_telefone_em_duas_lojas_nao_mistura_pedidos(client):
    a, b = StoreFactory(), StoreFactory()
    in_a = CustomerFactory(store=a, phone_number="11977776666")
    in_b = CustomerFactory(store=b, phone_number="11977776666")
    order_a = OrderFactory(store=a, customer=in_a)
    OrderFactory(store=b, customer=in_b)
    assert [o["id"] for o in client.get(URL.format(a.pk, in_a.pk)).json()["data"]] == [
        str(order_a.pk)
    ]
    assert client.get(URL.format(a.pk, in_b.pk)).status_code == 404


def test_removidos_nao_aparecem_e_limite_de_100(client, store):
    customer = CustomerFactory(store=store)
    OrderFactory(store=store, customer=customer, deleted_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC))
    for _ in range(101):
        OrderFactory(store=store, customer=customer)
    assert len(client.get(URL.format(store.pk, customer.pk)).json()["data"]) == 100


def test_fluxo_completo_cria_pedido_e_ve_em_meus_pedidos(api, world):
    created = api.ok(base_order(world))
    response = api.http.get(URL.format(world.store.pk, sid(world.u1)))
    assert [o["id"] for o in response.json()["data"]] == [created["id"]]
    assert api.http.get(URL.format(world.store.pk, sid(world.u2))).json()["data"] == []


def test_ids_malformados_404(client, store):
    assert client.get(f"/api/v1/public/stores/{store.pk}/customers/xx/orders").status_code == 404
