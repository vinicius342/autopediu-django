"""Grupo 6 do order.test.js: entradas maliciosas. Nunca 500, nunca grava."""

import uuid

import pytest

from apps.orders.models import Order
from tests.orders.world import base_order, sid

EVIL = {"toString": 1}


def items(*entries):
    return {"items": list(entries)}


def test_item_de_outra_loja_e_pedido_para_a_loja_errada_400(api, world):
    api.rejected(
        base_order(world, items=[{"productId": sid(world.prod_other), "quantity": 1}]), 400
    )
    api.rejected(
        base_order(
            world,
            items=[
                {"productId": sid(world.prod_a), "quantity": 1},
                {"productId": sid(world.prod_other), "quantity": 1},
            ],
        ),
        400,
    )
    response = api.create(base_order(world), store=world.other)  # catalogo da loja A na loja B
    assert response.status_code == 400
    assert Order.objects.count() == 0


@pytest.mark.parametrize(
    "product_id",
    [
        "a/b",
        "prodA/../prodB",
        "../x",
        "",
        " ",
        "a b",
        "x" * 200,
        f"{uuid.uuid4()}\x00",
        None,
        5,
        {},
        ["x"],
        "__proto__",
        "constructor",
        "toString",
        "hasOwnProperty",
        "00000000-0000-0000-0000-000000000000",
        "{" + str(uuid.uuid4()) + "}",
        uuid.uuid4().hex,
        "urn:uuid:" + str(uuid.uuid4()),
    ],
)
def test_product_id_malformado_ou_inexistente_400(api, world, product_id):
    api.rejected(
        base_order(world, items=[{"productId": product_id, "quantity": 1}]), 400, "ORDER_INVALID"
    )


def test_product_id_ausente_400(api, world):
    api.rejected(base_order(world, items=[{"quantity": 1}]), 400, "ORDER_INVALID")


@pytest.mark.parametrize(
    "extra",
    [
        {"customerId": "u1/x"},
        {"customerId": {"$ne": 1}},
        {"deliveryType": "delivery", "addressId": "a1/../a2"},
        {"deliveryType": "delivery", "addressId": {"$ne": 1}},
        {"deliveryType": "delivery", "addressId": ["x"]},
        {"deliveryType": "delivery", "address": "texto"},
        {"deliveryType": "delivery", "address": {"id": 5}},
        {"deliveryType": "delivery", "address": []},
    ],
)
def test_ids_de_cliente_e_endereco_malformados_400(api, world, extra):
    api.rejected(base_order(world, **extra), 400, "ORDER_INVALID")


def test_flavor_ids_e_complementos_com_ids_malformados_400(api, world):
    size = f"pizza-size-{sid(world.sz1)}-flavors-1"
    api.rejected(
        base_order(world, items=[{"productId": size, "quantity": 1, "flavorIds": ["f1/x"]}]), 400
    )
    api.rejected(
        base_order(world, items=[{"productId": size, "quantity": 1, "flavorIds": [5]}]), 400
    )
    api.rejected(
        base_order(world, items=[{"productId": size, "quantity": 1, "flavorIds": None}]), 400
    )
    api.rejected(
        base_order(world, items=[{"productId": sid(world.prod_b), "quantity": 1, "complements": [
            {"id": "c/x", "options": [{"name": "a", "quantity": 1}]}]}]),
        400,
    )  # fmt: skip


@pytest.mark.parametrize(
    "bad_id", ["__proto__", "__name__", "constructor", "toString", "hasOwnProperty"]
)
def test_ids_reservados_ou_de_prototipo_em_complemento_400(api, world, bad_id):
    complements = [{"id": bad_id, "options": [{"name": "a", "quantity": 2}]}]
    api.rejected(
        base_order(
            world,
            items=[{"productId": sid(world.prod_b), "quantity": 1, "complements": complements}],
        ),
        400,
    )


QUANTITIES = [
    0,
    -1,
    1000,
    100,
    1.5,
    "abc",
    "",
    "  ",
    None,
    {},
    [],
    [1, 2],
    True,
    False,
    EVIL,
    "1e1000",
    "0x10",
    "1,5",
    "٣",
]


@pytest.mark.parametrize("quantity", QUANTITIES, ids=repr)
def test_quantidade_do_item_invalida_400(api, world, quantity):
    api.rejected(
        base_order(world, items=[{"productId": sid(world.prod_a), "quantity": quantity}]),
        400,
        "ORDER_INVALID",
    )


def test_quantidade_ausente_400(api, world):
    api.rejected(base_order(world, items=[{"productId": sid(world.prod_a)}]), 400, "ORDER_INVALID")


def test_quantidade_99_e_string_numerica_sao_aceitas_como_numero(api, world):
    api.ok(base_order(world, items=[{"productId": sid(world.prod_a), "quantity": 99}]), 2500 * 99)
    data = api.ok(
        base_order(world, items=[{"productId": sid(world.prod_a), "quantity": "2"}]), 5000
    )
    assert data["items"][0]["quantity"] == 2
    api.ok(base_order(world, items=[{"productId": sid(world.prod_a), "quantity": 2.0}]), 5000)
    api.ok(base_order(world, items=[{"productId": sid(world.prod_a), "quantity": " 3 "}]), 7500)


def test_listas_gigantes_e_formatos_de_items(api, world):
    one = {"productId": sid(world.prod_a), "quantity": 1}
    api.rejected(base_order(world, items=[one] * 101), 400)
    api.ok(base_order(world, items=[one] * 100), 2500 * 100)
    for bad in ([], None, "x", {"0": one}, [None], ["x"], [[one]], 5, True):
        api.rejected(base_order(world, items=bad), 400, "ORDER_INVALID")
    api.rejected(base_order(world, items=...), 400, "ORDER_INVALID")


def test_limites_de_complementos_opcoes_e_sabores(api, world):
    prod_b = sid(world.prod_b)
    many = [{"id": str(uuid.uuid4()), "options": []} for _ in range(21)]
    api.rejected(
        base_order(world, items=[{"productId": prod_b, "quantity": 1, "complements": many}]), 400
    )
    api.rejected(
        base_order(world, items=[{"productId": prod_b, "quantity": 1, "complements": many * 250}]),
        400,
    )
    options = [{"name": "Molho A", "quantity": 1}] * 51
    api.rejected(
        base_order(
            world,
            items=[
                {
                    "productId": prod_b,
                    "quantity": 1,
                    "complements": [{"id": sid(world.cmp_req), "options": options}],
                }
            ],
        ),
        400,
    )
    api.rejected(
        base_order(
            world,
            items=[{"productId": prod_b, "quantity": 1, "complements": {"id": sid(world.cmp_req)}}],
        ),
        400,
    )
    size = f"pizza-size-{sid(world.sz1)}-flavors-3"
    api.rejected(
        base_order(
            world, items=[{"productId": size, "quantity": 1, "flavorIds": [sid(world.f1)] * 11}]
        ),
        400,
    )
    api.rejected(
        base_order(
            world,
            items=[{"productId": size, "quantity": 1, "flavorIds": [sid(world.f1)] * 100_000}],
        ),
        400,
    )
    api.rejected(
        base_order(world, items=[{"productId": size, "quantity": 1, "flavorIds": sid(world.f1)}]),
        400,
    )


def test_complemento_com_options_nao_lista_400(api, world):
    for options in ("x", {"a": 1}, 5, None):
        entry = {"id": sid(world.cmp_req), "options": options}
        api.rejected(
            base_order(
                world,
                items=[{"productId": sid(world.prod_b), "quantity": 1, "complements": [entry]}],
            ),
            400,
        )


def test_endereco_de_outro_cliente_400(api, world):
    api.rejected(
        base_order(
            world, customerId=sid(world.u2), deliveryType="delivery", addressId=sid(world.a1)
        ),
        400,
    )
    api.rejected(
        base_order(
            world, customerId=sid(world.u2), deliveryType="delivery", address={"id": sid(world.a1)}
        ),
        400,
    )
    api.ok(
        base_order(
            world, customerId=sid(world.u2), deliveryType="delivery", addressId=sid(world.a2)
        ),
        3000,
    )


def test_endereco_fora_da_area_ou_loja_sem_area_400(api, world):
    for address in (world.a_far, world.a_city):
        body = api.rejected(
            base_order(world, deliveryType="delivery", addressId=sid(address)), 400, "ORDER_INVALID"
        )
        assert body["error"] == "Endereço fora da área de entrega."
    world.city.delete()
    api.rejected(base_order(world, deliveryType="delivery", addressId=sid(world.a1)), 400)


def test_endereco_com_acento_diferente_nao_casa_com_a_area(api, world):
    world.a1.district = "Cêntro"
    world.a1.save()
    api.rejected(base_order(world, deliveryType="delivery", addressId=sid(world.a1)), 400)


def test_endereco_com_espacos_nas_pontas_casa_com_a_area(api, world):
    world.a1.district = "  CENTRO  "
    world.a1.city = " Sao Paulo "
    world.a1.save()
    api.ok(base_order(world, deliveryType="delivery", addressId=sid(world.a1)), 3000)


def test_campos_extras_sao_ignorados(api, world):
    data = api.ok(
        base_order(
            world,
            production=True,
            delivery=True,
            status="delivered",
            paidAt="2000-01-01",
            id="forjado",
            createdAt="2000-01-01",
            updatedAt="2000-01-01",
            restaurantName="HACK",
            isAdmin=True,
            discount=9999,
            storeId=sid(world.other),
            deletedAt="2000-01-01",
            itemsTotal=1,
            deliveryFee=-5,
            **{"a.b": 1, "__proto__": {"polluted": True}},
        ),
        2500,
    )
    stored = Order.objects.get(pk=data["id"])
    assert data["id"] != "forjado"
    assert (stored.production, stored.delivery, stored.status) == (False, False, "pending")
    assert stored.restaurant_name == "Loja Teste"
    assert stored.store_id == world.store.pk
    assert stored.deleted_at is None
    assert stored.delivery_fee_cents == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"phoneNumber": 11999990001},
        {"phoneNumber": ["1"]},
        {"phoneNumber": {"a": 1}},
        {"paymentMethod": ["pix"]},
        {"paymentMethod": EVIL},
        {"deliveryType": ["pickup"]},
        {"deliveryType": EVIL},
        {"clientRequestId": EVIL},
        {"customerId": EVIL},
    ],
    ids=repr,
)
def test_tipos_errados_respondem_400(api, world, bad):
    response = api.create(base_order(world, **bad))
    assert response.status_code == 400, response.content
    assert response.json()["ok"] is False


@pytest.mark.parametrize(
    "extra",
    [
        {"clientName": {"a": 1}},
        {"clientName": 5},
        {"paymentMethod": "cash", "changeValue": {"a": 1}},
    ],
    ids=repr,
)
def test_campos_opcionais_com_tipo_errado_sao_ignorados_201(api, world, extra):
    response = api.create(base_order(world, **extra))
    assert response.status_code == 201, response.content


def test_observacao_com_tipo_errado_e_ignorada_201(api, world):
    item = {"productId": sid(world.prod_a), "quantity": 1, "observations": EVIL}
    assert api.create(base_order(world, items=[item])).status_code == 201


def test_valores_estranhos_nos_itens_respondem_400(api, world):
    for item in (
        {"productId": EVIL, "quantity": 1},
        {"productId": sid(world.prod_a), "quantity": EVIL},
        {
            "productId": sid(world.prod_b),
            "quantity": 1,
            "complements": [{"id": sid(world.cmp_req), "options": [{"name": EVIL, "quantity": 2}]}],
        },
        {
            "productId": sid(world.prod_b),
            "quantity": 1,
            "complements": [
                {"id": sid(world.cmp_req), "options": [{"name": "Molho A", "quantity": EVIL}]}
            ],
        },
        {
            "productId": sid(world.prod_b),
            "quantity": 1,
            "complements": [{"id": EVIL, "options": []}],
        },
        {"productId": sid(world.prod_b), "quantity": 1, "complements": [None, 1, "x", []]},
        {
            "productId": sid(world.prod_b),
            "quantity": 1,
            "complements": [{"id": sid(world.cmp_req), "options": [None, 5, "x", []]}],
        },
    ):
        response = api.create(base_order(world, items=[item]))
        assert response.status_code == 400, (item, response.content)


def test_json_muito_aninhado_400_sem_500(api, world):
    nested = "[" * 5000 + "]" * 5000
    response = api.http.post(
        f"/api/v1/public/stores/{world.store.pk}/orders", nested, content_type="application/json"
    )
    assert response.status_code == 400
    deep = {"items": [{"productId": sid(world.prod_a), "quantity": 1, "x": {"y": [[[[1]]]]}}]}
    api.ok(base_order(world, **deep))


def test_json_malformado_e_content_type_errado(api, world):
    url = f"/api/v1/public/stores/{world.store.pk}/orders"
    assert api.http.post(url, "{nope", content_type="application/json").status_code == 400
    response = api.http.post(url, "a=b", content_type="application/x-www-form-urlencoded")
    assert response.status_code == 415


def test_metodos_nao_permitidos_na_criacao(api, world):
    url = f"/api/v1/public/stores/{world.store.pk}/orders"
    for method in ("get", "put", "patch", "delete"):
        assert getattr(api.http, method)(url).status_code == 405


def test_store_id_malformado_na_url_404(api, world):
    assert (
        api.http.post("/api/v1/public/stores/nao-e-uuid/orders", {}, format="json").status_code
        == 404
    )


def test_token_do_lojista_na_rota_publica_e_ignorado(api, world):
    from tests.utils import authenticate

    authenticate(api.http, world.store.owner)
    api.ok(base_order(world))
    authenticate(api.http, world.other.owner)
    api.ok(base_order(world))
    api.http.credentials(HTTP_AUTHORIZATION="Bearer lixo")
    api.ok(base_order(world))


def test_input_com_milhares_de_chaves_extras_nao_quebra(api, world):
    extras = {f"k{i}": i for i in range(5000)}
    api.ok(base_order(world, **extras), 2500)


def test_pizza_com_tamanho_inexistente_ou_id_sintetico_incompleto_400(api, world):
    missing = str(uuid.uuid4())
    api.rejected(
        base_order(
            world,
            items=[
                {
                    "productId": f"pizza-size-{missing}-flavors-1",
                    "quantity": 1,
                    "flavorIds": [sid(world.f1)],
                }
            ],
        ),
        400,
    )
    api.rejected(base_order(world, items=[{"productId": "pizza-size-x", "quantity": 1}]), 400)
