"""Grupo 9b do order.test.js: fingerprint do reenvio (conteudo diferente -> 409)."""

import pytest

from apps.orders.models import Order
from apps.orders.services.fingerprint import compute_request_fingerprint
from apps.stores.models import OpeningHour, StoreSettings
from tests.orders.conftest import OrderClient, run_concurrently
from tests.orders.world import base_order, pizza_item, sid

REQ = "req-fp-123456"
MISMATCH = "clientRequestId reutilizado com outro conteúdo."


def prod_a(world, qty):
    return [{"productId": sid(world.prod_a), "quantity": qty}]


def with_comps(world, comps):
    return base_order(
        world,
        clientRequestId=REQ,
        items=[{"productId": sid(world.prod_b), "quantity": 1, "complements": comps}],
    )


def molho(world, n):
    return {"id": sid(world.cmp_req), "options": [{"name": "Molho A", "quantity": n}]}


def different_pairs(w):
    return {
        "quantidade": (
            base_order(w, clientRequestId=REQ, items=prod_a(w, 2)),
            base_order(w, clientRequestId=REQ, items=prod_a(w, 3)),
        ),
        "pagamento": (
            base_order(w, clientRequestId=REQ),
            base_order(w, clientRequestId=REQ, paymentMethod="cash"),
        ),
        "troco": (
            base_order(w, clientRequestId=REQ, paymentMethod="cash", changeValue="5000"),
            base_order(w, clientRequestId=REQ, paymentMethod="cash", changeValue="10000"),
        ),
        "entrega": (
            base_order(w, clientRequestId=REQ),
            base_order(w, clientRequestId=REQ, deliveryType="delivery", addressId=sid(w.a1)),
        ),
        "endereco": (
            base_order(w, clientRequestId=REQ, deliveryType="delivery", addressId=sid(w.a1)),
            base_order(w, clientRequestId=REQ, deliveryType="delivery", addressId=sid(w.a1x)),
        ),
        "complemento": (with_comps(w, [molho(w, 2)]), with_comps(w, [molho(w, 3)])),
        "sabores": (
            base_order(w, clientRequestId=REQ, items=[pizza_item(w.sz1, 2, [w.f1, w.f2])]),
            base_order(w, clientRequestId=REQ, items=[pizza_item(w.sz1, 2, [w.f1, w.f3])]),
        ),
        "produto": (
            base_order(w, clientRequestId=REQ),
            base_order(
                w,
                clientRequestId=REQ,
                items=[{"productId": sid(w.prod_b), "quantity": 1, "complements": [molho(w, 2)]}],
            ),
        ),
        "item-extra": (
            base_order(w, clientRequestId=REQ),
            base_order(w, clientRequestId=REQ, items=[*prod_a(w, 1), *prod_a(w, 1)]),
        ),
    }


CASES = [
    "quantidade", "pagamento", "troco", "entrega", "endereco", "complemento", "sabores", "produto",
    "item-extra",
]  # fmt: skip


@pytest.mark.parametrize("case", CASES)
def test_conteudo_diferente_um_campo_por_vez_409_e_pedido_intacto(api, world, case):
    first, second = different_pairs(world)[case]
    created = api.ok(first)
    before = Order.objects.get(pk=created["id"])
    response = api.create(second)
    assert response.status_code == 409, response.content
    body = response.json()
    assert (body["code"], body["error"]) == ("ORDER_INVALID", MISMATCH)
    assert Order.objects.count() == 1
    after = Order.objects.get(pk=created["id"])
    assert (after.total_cents, after.payment_method) == (before.total_cents, before.payment_method)
    assert list(after.items.values_list("product_ref", "quantity")) == list(
        before.items.values_list("product_ref", "quantity")
    )


def test_conteudos_equivalentes_devolvem_o_mesmo_pedido(api, world):
    two = [
        molho(world, 2),
        {"id": sid(world.cmp_bacon), "options": [{"name": "Bacon", "quantity": 1}]},
    ]
    first = api.ok(with_comps(world, two))

    def same(payload):
        response = api.create(payload)
        assert response.status_code == 201, response.content
        assert response.json()["data"]["id"] == first["id"]

    same(with_comps(world, list(reversed(two))))  # ordem dos complementos
    same(
        with_comps(
            world,
            [*two, {"id": sid(world.cmp_only_a), "options": [{"name": "Gelo", "quantity": 0}]}],
        )
    )
    same(
        with_comps(
            world,
            [{"id": sid(world.cmp_req), "options": [{"name": "Molho A", "quantity": "2"}]}, two[1]],
        )
    )
    same(
        {
            **with_comps(world, two),
            "observations": "x",
            "clientName": "Outro",
            "phoneNumber": "11000000000",
        }
    )
    same({**with_comps(world, two), "total": 12345})  # total fica fora do hash
    assert Order.objects.count() == 1


def test_ordem_dos_sabores_e_das_opcoes_nao_muda_o_conteudo(api, world):
    pizza = api.ok(
        base_order(
            world, clientRequestId=REQ, items=[pizza_item(world.sz1, 2, [world.f1, world.f2])]
        )
    )
    swapped = api.create(
        base_order(
            world, clientRequestId=REQ, items=[pizza_item(world.sz1, 2, [world.f2, world.f1])]
        )
    )
    assert swapped.status_code == 201 and swapped.json()["data"]["id"] == pizza["id"]


def test_ordem_das_opcoes_do_mesmo_complemento(api, world):
    def both(first, second):
        options = [{"name": first, "quantity": 1}, {"name": second, "quantity": 1}]
        return with_comps(world, [{"id": sid(world.cmp_req), "options": options}])

    created = api.ok(both("Molho A", "Molho B"))
    again = api.create(both("Molho B", "Molho A"))
    assert again.status_code == 201 and again.json()["data"]["id"] == created["id"]


def test_quantidade_como_string_e_numero_sao_equivalentes(api, world):
    created = api.ok(base_order(world, clientRequestId=REQ, items=prod_a(world, 2)))
    again = api.create(
        base_order(
            world, clientRequestId=REQ, items=[{"productId": sid(world.prod_a), "quantity": "2"}]
        )
    )
    assert again.status_code == 201 and again.json()["data"]["id"] == created["id"]


def test_id_em_caixa_diferente_e_o_mesmo_pedido(api, world):
    created = api.ok(base_order(world, clientRequestId=REQ))
    upper = base_order(world, clientRequestId=REQ, customerId=sid(world.u1).upper(),
                       items=[{"productId": sid(world.prod_a).upper(), "quantity": 1}])  # fmt: skip
    again = api.create(upper)
    assert again.status_code == 201 and again.json()["data"]["id"] == created["id"]


def test_pickup_ignora_endereco_e_pix_ignora_troco_no_hash(api, world):
    created = api.ok(
        base_order(world, clientRequestId=REQ, addressId=sid(world.a1), changeValue="10")
    )
    again = api.create(
        base_order(world, clientRequestId=REQ, addressId=sid(world.a2), changeValue="99")
    )
    assert again.status_code == 201 and again.json()["data"]["id"] == created["id"]


def test_reenvio_igual_apos_mudancas_na_loja_continua_201(api, world):
    payload = base_order(world, clientRequestId=REQ, total=2500)
    created = api.ok(payload)

    def again():
        response = api.create(payload)
        assert response.status_code == 201, response.content
        assert response.json()["data"]["id"] == created["id"]

    OpeningHour.objects.filter(store=world.store).delete()  # loja fechada
    again()
    from tests.factories import ScheduledPauseFactory

    ScheduledPauseFactory(store=world.store, start_date="2000-01-01", end_date="2100-01-01")
    again()
    world.prod_a.price_cents = 9999  # preco mudou
    world.prod_a.save()
    again()
    StoreSettings.objects.update_or_create(
        store=world.store, defaults={"payment_methods": {"pix": {"enabled": False}}}
    )  # pagamento desligado
    again()
    world.cat1.available = False  # categoria desligada
    world.cat1.save()
    again()
    world.u1.delete()  # ate o cliente apagado: o pedido ficou sem cliente
    assert Order.objects.count() == 1


def test_reenvio_depois_do_cliente_ser_apagado_e_conflito_de_cliente(api, world):
    api.ok(base_order(world, clientRequestId=REQ))
    world.u1.delete()
    response = api.create(base_order(world, clientRequestId=REQ))
    assert response.status_code == 409
    assert response.json()["error"] == "clientRequestId já utilizado."


def test_fingerprint_so_com_client_request_id_e_nunca_exposto(api, world):
    with_id = api.ok(base_order(world, clientRequestId=REQ))
    without = api.ok(base_order(world))
    assert len(Order.objects.get(pk=with_id["id"]).request_fingerprint) == 64
    assert Order.objects.get(pk=without["id"]).request_fingerprint is None
    for data in (with_id, without):
        assert "requestFingerprint" not in data and "request_fingerprint" not in data


def test_user_diferente_tem_precedencia_sobre_conteudo_diferente(api, world):
    api.ok(base_order(world, clientRequestId=REQ))
    response = api.create(
        base_order(world, clientRequestId=REQ, customerId=sid(world.u2), paymentMethod="cash")
    )
    assert response.status_code == 409
    assert response.json()["error"] == "clientRequestId já utilizado."


@pytest.mark.django_db(transaction=True)
def test_concorrencia_conteudos_diferentes_um_pedido_201_do_vencedor_e_409_dos_outros(
    world, relaxed_throttles
):
    def place(i):
        return OrderClient(world).create(
            base_order(world, clientRequestId=REQ, items=prod_a(world, 1 + i % 2))
        )

    responses = run_concurrently(place, 6)
    assert Order.objects.count() == 1
    created = [r for r in responses if r.status_code == 201]
    conflicts = [r for r in responses if r.status_code == 409]
    assert len(created) + len(conflicts) == 6, [r.status_code for r in responses]
    assert created and conflicts
    assert len({r.json()["data"]["id"] for r in created}) == 1
    for r in conflicts:
        assert (r.json()["code"], r.json()["error"]) == ("ORDER_INVALID", MISMATCH)


# --- compute_request_fingerprint (funcao pura) ----------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        None,
        1,
        "x",
        [],
        {},
        {"items": "x"},
        {"items": [None, 1, "a", {"complements": 5, "flavor_ids": "z"}]},
        {"items": [{"complements": [None, {"options": "x"}]}]},
        {"items": [{"product_id": "\ud800"}]},
        {"customer_id": "\udfff"},
        {"items": [{"quantity": float("nan")}]},
    ],
)
def test_fingerprint_nunca_levanta_excecao(bad):
    assert len(compute_request_fingerprint(bad)) == 64


def test_fingerprint_estavel_e_normalizado():
    a = {
        "customer_id": "U1",
        "delivery_type": "pickup",
        "payment_method": "pix",
        "items": [{"product_id": "P", "quantity": 1}],
    }
    assert compute_request_fingerprint(a) == compute_request_fingerprint(dict(a))
    assert compute_request_fingerprint(a) != compute_request_fingerprint({**a, "customer_id": "u2"})
    assert compute_request_fingerprint(a) == compute_request_fingerprint({**a, "customer_id": "u1"})
    assert compute_request_fingerprint({**a, "address_id": "x"}) == compute_request_fingerprint(
        {**a, "address_id": "y"}
    )
    delivery = {**a, "delivery_type": "delivery"}
    assert compute_request_fingerprint(
        {**delivery, "address_id": "x"}
    ) != compute_request_fingerprint({**delivery, "address_id": "y"})
    assert compute_request_fingerprint({**a, "change_value": "10"}) == compute_request_fingerprint(
        {**a, "change_value": "20"}
    )
    cash = {**a, "payment_method": "cash"}
    assert compute_request_fingerprint(
        {**cash, "change_value": "10"}
    ) != compute_request_fingerprint({**cash, "change_value": "20"})
    one = {**a, "items": [{"product_id": "P", "quantity": 1.0}]}
    assert compute_request_fingerprint(a) == compute_request_fingerprint(one)  # 1 e 1.0
    assert compute_request_fingerprint(
        {**a, "items": [{"product_id": "P", "quantity": "1"}]}
    ) == compute_request_fingerprint(a)
