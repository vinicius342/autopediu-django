"""Grupo 1 do order.test.js: pedido valido de produto comum (porte + comportamento novo)."""

import uuid

import pytest

from apps.orders.models import Order, OrderItem
from tests.orders.conftest import run_concurrently
from tests.orders.world import base_order, sid

RESPONSE_KEYS = {
    "id", "storeId", "customerId", "clientRequestId", "restaurantName", "clientName",
    "phoneNumber", "deliveryType", "addressId", "address", "paymentMethod", "changeValue",
    "items", "itemsTotal", "deliveryFee", "total", "status", "production", "delivery",
    "createdAt", "updatedAt",
}  # fmt: skip


def test_pickup_total_sem_frete_status_pending_e_campos_do_contrato(api, world):
    data = api.ok(base_order(world, items=[{"productId": sid(world.prod_a), "quantity": 2}]), 5000)
    assert set(data) == RESPONSE_KEYS
    assert "requestFingerprint" not in data
    assert data["status"] == "pending"
    assert data["production"] is False
    assert data["delivery"] is False
    assert data["restaurantName"] == "Loja Teste"
    assert data["itemsTotal"] == 5000
    assert data["deliveryFee"] == 0
    assert data["address"] is None
    assert data["addressId"] is None
    assert data["storeId"] == sid(world.store)
    assert data["customerId"] == sid(world.u1)
    item = data["items"][0]
    assert item == {
        "productId": sid(world.prod_a),
        "name": "Refri",
        "price": 2500,
        "quantity": 2,
        "observations": "",
        "total": 5000,
        "complements": [],
        "flavorIds": [],
        "flavorNames": [],
        "flavorQty": None,
    }
    stored = Order.objects.get(pk=data["id"])
    assert (stored.status, stored.production, stored.delivery) == ("pending", False, False)
    assert stored.total_cents == stored.items_total_cents + stored.delivery_fee_cents == 5000
    assert stored.deleted_at is None


def test_delivery_soma_frete_do_bairro_casando_sem_caixa_e_grava_snapshot_do_banco(api, world):
    data = api.ok(
        base_order(
            world,
            deliveryType="delivery",
            addressId=sid(world.a1),
            items=[{"productId": sid(world.prod_a), "quantity": 2}],
        ),
        5500,
    )
    assert data["deliveryFee"] == 500
    assert data["addressId"] == sid(world.a1)
    assert data["address"] == {
        "id": sid(world.a1),
        "customerId": sid(world.u1),
        "street": "Rua A",
        "number": "1",
        "complement": "",
        "district": "centro",
        "referencePoint": "",
        "city": "sao paulo",
        "postalCode": "01000-000",
    }
    assert Order.objects.get(pk=data["id"]).address_id == world.a1.pk


def test_delivery_com_frete_de_outro_bairro(api, world):
    api.ok(base_order(world, deliveryType="delivery", addressId=sid(world.a1x)), 2500 + 800)


def test_delivery_aceita_address_id_aninhado_e_ignora_snapshot_forjado(api, world):
    forged = {"id": sid(world.a1), "street": "FORJADA", "district": "Qualquer"}
    data = api.ok(base_order(world, deliveryType="delivery", address=forged), 3000)
    assert data["address"]["street"] == "Rua A"
    assert data["address"]["district"] == "centro"


def test_snapshot_so_tem_a_whitelist_e_nao_muda_se_o_endereco_mudar_depois(api, world):
    data = api.ok(base_order(world, deliveryType="delivery", addressId=sid(world.a1)))
    world.a1.street = "Rua Nova"
    world.a1.save()
    stored = Order.objects.get(pk=data["id"])
    snapshot = stored.address_snapshot
    assert snapshot is not None
    assert set(snapshot) == {
        "id",
        "customer_id",
        "street",
        "number",
        "complement",
        "district",
        "reference_point",
        "city",
        "postal_code",
    }
    assert snapshot["street"] == "Rua A"


def test_excluir_o_endereco_depois_preserva_o_pedido_e_o_snapshot(api, world):
    data = api.ok(base_order(world, deliveryType="delivery", addressId=sid(world.a1)))
    world.a1.delete()
    stored = Order.objects.get(pk=data["id"])
    assert stored.address_id is None
    assert stored.address_snapshot is not None
    assert stored.address_snapshot["street"] == "Rua A"


def test_pickup_ignora_endereco_enviado(api, world):
    data = api.ok(base_order(world, addressId=sid(world.a1), address={"street": "x"}), 2500)
    assert data["address"] is None
    assert data["addressId"] is None


def test_cash_com_troco_grava_e_pagamento_sem_troco_descarta(api, world):
    cash = api.ok(base_order(world, paymentMethod="cash", changeValue="5000"))
    assert cash["changeValue"] == "5000"
    pix = api.ok(base_order(world, paymentMethod="pix", changeValue="5000"))
    assert pix["changeValue"] == ""
    blank = api.ok(base_order(world, paymentMethod="cash", changeValue="  "))
    assert blank["changeValue"] == ""
    padded = api.ok(base_order(world, paymentMethod="cash", changeValue=" 123 "))
    assert padded["changeValue"] == "123"


@pytest.mark.parametrize("change", ["5e3", "-5", "1.5", "1234567890", "abc", "٣"])
def test_troco_invalido_400(api, world, change):
    body = api.rejected(base_order(world, paymentMethod="cash", changeValue=change), 400)
    assert body["code"] == "ORDER_INVALID"
    assert body["error"] == "Valor de troco inválido."


def test_troco_invalido_vale_mesmo_sem_cash(api, world):
    api.rejected(base_order(world, paymentMethod="pix", changeValue="x"), 400, "ORDER_INVALID")


@pytest.mark.parametrize(
    "extra",
    [
        {"paymentMethod": "bitcoin"},
        {"phoneNumber": ""},
        {"phoneNumber": "   "},
        {"deliveryType": "drone"},
        {"deliveryType": ...},
    ],
)
def test_campos_invalidos_400_order_invalid(api, world, extra):
    api.rejected(base_order(world, **extra), 400, "ORDER_INVALID")


def test_mensagens_de_erro_de_campo(api, world):
    assert (
        api.rejected(base_order(world, phoneNumber=""), 400)["error"] == "Telefone é obrigatório."
    )
    assert (
        api.rejected(base_order(world, deliveryType="drone"), 400)["error"]
        == "Tipo de entrega inválido."
    )
    assert (
        api.rejected(base_order(world, paymentMethod="bitcoin"), 400)["error"]
        == "Forma de pagamento inválida."
    )


def test_delivery_sem_endereco_ou_com_endereco_inexistente_400(api, world):
    api.rejected(base_order(world, deliveryType="delivery"), 400, "ORDER_INVALID")
    body = api.rejected(
        base_order(world, deliveryType="delivery", addressId=str(uuid.uuid4())),
        400,
        "ORDER_INVALID",
    )
    assert body["error"] == "Endereço inexistente."


@pytest.mark.parametrize("payload", [[], "x", 5, True])
def test_corpo_que_nao_e_objeto_400(api, world, payload):
    body = api.rejected(payload, 400, "ORDER_INVALID")
    assert body["error"] == "Pedido inválido."


def test_corpo_vazio_400_sem_500(api, world):
    api.rejected({}, 400, "ORDER_INVALID")


def test_produto_indisponivel_400(api, world):
    body = api.rejected(
        base_order(world, items=[{"productId": sid(world.prod_off), "quantity": 1}]),
        400,
        "ORDER_INVALID",
    )
    assert body["error"] == "Produto inexistente ou indisponível."


def test_observations_truncada_em_500_e_tipo_errado_vira_vazio(api, world):
    pid = sid(world.prod_a)
    long = api.ok(
        base_order(world, items=[{"productId": pid, "quantity": 1, "observations": "x" * 900}])
    )
    assert len(long["items"][0]["observations"]) == 500
    other = api.ok(
        base_order(world, items=[{"productId": pid, "quantity": 1, "observations": {"a": 1}}])
    )
    assert other["items"][0]["observations"] == ""
    spaced = api.ok(
        base_order(
            world, items=[{"productId": pid, "quantity": 1, "observations": "  sem cebola "}]
        )
    )
    assert spaced["items"][0]["observations"] == "  sem cebola "  # nao apara (como o legado)


def test_texto_com_nul_nao_derruba_o_pedido(api, world):
    data = api.ok(
        base_order(
            world,
            clientName="Ana\x00",
            items=[{"productId": sid(world.prod_a), "quantity": 1, "observations": "a\x00b"}],
        )
    )
    assert data["clientName"] == "Ana"
    assert data["items"][0]["observations"] == "ab"


def test_nome_e_telefone_aparados_e_truncados(api, world):
    data = api.ok(base_order(world, clientName="  " + "n" * 500, phoneNumber=" " + "9" * 500))
    assert len(data["clientName"]) == 120
    assert len(data["phoneNumber"]) == 30
    assert api.ok(base_order(world, clientName=...))["clientName"] == ""


def test_nome_da_loja_vem_do_perfil_e_nao_do_cliente(api, world):
    data = api.ok(base_order(world, restaurantName="HACK"))
    assert data["restaurantName"] == "Loja Teste"


def test_varios_itens_somam_e_mantem_a_ordem(api, world):
    data = api.ok(
        base_order(
            world,
            items=[
                {"productId": sid(world.prod_a), "quantity": 1},
                {"productId": sid(world.prod_a), "quantity": 3},
                {"productId": sid(world.prod_b), "quantity": 1, "complements": [
                    {"id": sid(world.cmp_req), "options": [{"name": "Molho A", "quantity": 2}]}
                ]},
            ],
        ),
        2500 + 7500 + 2200,
    )  # fmt: skip
    assert [i["name"] for i in data["items"]] == ["Refri", "Refri", "Sanduiche"]
    assert list(
        OrderItem.objects.filter(order_id=data["id"])
        .values_list("position", flat=True)
        .order_by("position")
    ) == [0, 1, 2]


def test_loja_inexistente_404_e_loja_de_outro_nao_enxerga_o_catalogo(api, world):
    ghost = type("Ghost", (), {"pk": uuid.uuid4()})
    assert api.create(base_order(world), store=ghost).status_code == 404
    # cliente e produto da loja A enviados para a loja B: rejeitado
    response = api.create(base_order(world), store=world.other)
    assert response.status_code == 400  # cliente nao pertence a loja B


def test_cliente_de_outra_loja_e_ausente_ou_invalido_400(api, world):
    from tests.factories import CustomerFactory

    stranger = CustomerFactory(store=world.other)
    body = api.rejected(base_order(world, customerId=sid(stranger)), 400, "ORDER_INVALID")
    assert body["error"] == "Cliente inexistente."
    for bad in (..., "", "abc", 5, {"a": 1}, str(uuid.uuid4())):
        api.rejected(base_order(world, customerId=bad), 400, "ORDER_INVALID")


def test_ids_com_caixa_alta_sao_aceitos(api, world):
    api.ok(
        base_order(
            world,
            customerId=sid(world.u1).upper(),
            items=[{"productId": sid(world.prod_a).upper(), "quantity": 1}],
        ),
        2500,
    )


@pytest.mark.django_db(transaction=True)
def test_oito_pedidos_simultaneos_geram_oito_pedidos_distintos(world, relaxed_throttles):
    from tests.orders.conftest import OrderClient

    def place(_: int):
        return OrderClient(world).create(base_order(world))

    responses = run_concurrently(place, 8)
    assert all(r.status_code == 201 for r in responses), [r.content for r in responses]
    assert len({r.json()["data"]["id"] for r in responses}) == 8
    assert Order.objects.count() == 8
