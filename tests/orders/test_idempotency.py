"""Grupo 9 do order.test.js: idempotencia por clientRequestId (incluindo corrida real)."""

import pytest

from apps.orders.models import Order
from tests.factories import CustomerFactory
from tests.orders.conftest import OrderClient, run_concurrently
from tests.orders.world import base_order, sid

REQ = "req-12345678"


def test_reenvio_devolve_o_mesmo_pedido_sem_duplicar(api, world):
    first = api.ok(base_order(world, clientRequestId=REQ))
    again = api.create(base_order(world, clientRequestId=REQ))
    assert again.status_code == 201
    body = again.json()
    assert body["ok"] is True
    assert body["data"]["id"] == first["id"]
    assert body["data"]["total"] == first["total"]
    assert body["data"]["clientRequestId"] == REQ
    assert Order.objects.count() == 1


def test_user_diferente_409_order_invalid_e_pedido_intacto(api, world):
    first = api.ok(base_order(world, clientRequestId=REQ))
    response = api.create(base_order(world, clientRequestId=REQ, customerId=sid(world.u2)))
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "ORDER_INVALID"
    assert body["error"] == "clientRequestId já utilizado."
    assert Order.objects.count() == 1
    assert str(Order.objects.get().customer_id) == first["customerId"] == sid(world.u1)


def test_cliente_de_outra_loja_com_o_mesmo_id_nao_colide_nem_vaza(api, world):
    first = api.ok(base_order(world, clientRequestId=REQ))
    stranger = CustomerFactory(store=world.other)
    # a UNIQUE e por loja: na outra loja o clientRequestId e livre (pedido proprio ou 400 por
    # outra regra), e jamais devolve o pedido da loja A.
    response = api.create(
        base_order(world, clientRequestId=REQ, customerId=sid(stranger)), store=world.other
    )
    assert response.status_code != 201 or response.json()["data"]["id"] != first["id"]
    assert Order.objects.filter(store=world.store).count() == 1


def test_mesmo_client_request_id_em_outra_loja_cria_outro_pedido(api, world):
    from apps.catalog.models import Product
    from tests.factories import CustomerFactory, ProductFactory

    first = api.ok(base_order(world, clientRequestId=REQ))
    customer = CustomerFactory(store=world.other)
    product = ProductFactory(store=world.other, category=world.cat_x, price_cents=900)
    assert isinstance(product, Product)
    payload = base_order(world, clientRequestId=REQ, customerId=sid(customer),
                         items=[{"productId": sid(product), "quantity": 1}])  # fmt: skip
    response = api.create(payload, store=world.other)
    assert response.status_code == 201, response.content
    assert response.json()["data"]["id"] != first["id"]
    assert Order.objects.count() == 2


@pytest.mark.parametrize(
    "bad",
    [
        "curto",
        "a/b/c/d/e/f/g/h",
        "x" * 65,
        12345678,
        {"a": 1},
        ["req-12345678"],
        "",
        "req 12345",
        "req-1234\n",
        "réquest-12345",
    ],
)
def test_client_request_id_invalido_400(api, world, bad):
    body = api.rejected(base_order(world, clientRequestId=bad), 400, "ORDER_INVALID")
    assert body["error"] == "clientRequestId inválido."


def test_client_request_id_nos_limites_8_e_64(api, world):
    api.ok(base_order(world, clientRequestId="a" * 8))
    api.ok(base_order(world, clientRequestId="B-_" * 21 + "z"))  # 64
    assert Order.objects.count() == 2


def test_client_request_id_null_ou_ausente_nao_deduplica(api, world):
    a = api.ok(base_order(world))
    b = api.ok(base_order(world, clientRequestId=None))
    assert a["id"] != b["id"]
    assert Order.objects.filter(client_request_id__isnull=True).count() == 2


def test_client_request_id_invalido_vence_regras_de_loja_e_preco(api, world):
    api.rejected(
        base_order(world, clientRequestId="x", paymentMethod="bitcoin"), 400, "ORDER_INVALID"
    )


def test_reenvio_de_pedido_removido_responde_409_proprio(api, world):
    first = api.ok(base_order(world, clientRequestId=REQ))
    Order.objects.filter(pk=first["id"]).update(deleted_at=first["createdAt"])
    again = api.create(base_order(world, clientRequestId=REQ))
    assert again.status_code == 409
    assert again.json()["code"] == "ORDER_ALREADY_DELETED"
    assert Order.objects.count() == 1


def test_reenvio_de_removido_com_outro_conteudo_ou_cliente_segue_o_409_comum(api, world):
    first = api.ok(base_order(world, clientRequestId=REQ))
    Order.objects.filter(pk=first["id"]).update(deleted_at=first["createdAt"])
    item = {"productId": sid(world.prod_a), "quantity": 2}
    other = api.create(base_order(world, clientRequestId=REQ, items=[item]))
    assert other.status_code == 409
    assert other.json()["code"] == "ORDER_INVALID"
    # outro cliente: mesmo 409 generico
    stranger = api.create(base_order(world, clientRequestId=REQ, customerId=sid(world.u2)))
    assert stranger.status_code == 409
    assert stranger.json()["code"] == "ORDER_INVALID"


def test_novo_pedido_com_outro_id_apos_remover_funciona(api, world):
    first = api.ok(base_order(world, clientRequestId=REQ))
    Order.objects.filter(pk=first["id"]).update(deleted_at=first["createdAt"])
    api.ok(base_order(world, clientRequestId="req-87654321"))


def test_o_pedido_gravado_guarda_o_id_e_o_fingerprint(api, world):
    api.ok(base_order(world, clientRequestId=REQ))
    stored = Order.objects.get()
    assert stored.client_request_id == REQ
    assert len(stored.request_fingerprint) == 64


# --- concorrencia real (threads + transaction=True) -----------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_seis_requisicoes_simultaneas_com_o_mesmo_id_geram_um_pedido(world, relaxed_throttles):
    responses = run_concurrently(
        lambda _: OrderClient(world).create(base_order(world, clientRequestId=REQ)), 6
    )
    assert [r.status_code for r in responses] == [201] * 6, [r.content for r in responses]
    assert len({r.json()["data"]["id"] for r in responses}) == 1
    assert Order.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_corrida_de_clientes_diferentes_no_mesmo_id_um_vence_e_o_resto_409(
    world, relaxed_throttles
):
    customers = [world.u1, world.u2]
    responses = run_concurrently(
        lambda i: OrderClient(world).create(
            base_order(world, clientRequestId=REQ, customerId=sid(customers[i % 2]))
        ),
        6,
    )
    codes = sorted(r.status_code for r in responses)
    assert set(codes) <= {201, 409}, codes
    assert Order.objects.count() == 1
    winner = str(Order.objects.get().customer_id)
    for r in responses:
        if r.status_code == 201:
            assert r.json()["data"]["customerId"] == winner
        else:
            assert r.json()["code"] == "ORDER_INVALID"
            assert r.json()["error"] == "clientRequestId já utilizado."


@pytest.mark.django_db(transaction=True)
def test_corrida_com_ids_distintos_cria_um_pedido_por_id(world, relaxed_throttles):
    responses = run_concurrently(
        lambda i: OrderClient(world).create(
            base_order(world, clientRequestId=f"req-par-{i % 3:04d}")
        ),
        9,
    )
    assert all(r.status_code == 201 for r in responses)
    assert Order.objects.count() == 3
