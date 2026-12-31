"""Correcoes da revisao da F3: total gigante, total int4, consultas em lote, `since` extremo,
chave do throttle por cliente, HMAC das chaves, indice de removidos e contrato OpenAPI."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.catalog.models import Product
from apps.core.throttles import digest
from apps.orders.models import Order
from tests.factories import (
    ComplementFactory,
    ComplementOptionFactory,
    PizzaFlavorFactory,
    PizzaFlavorPriceFactory,
    ProductFactory,
)
from tests.orders.world import base_order, pizza_item, sid
from tests.utils import owner_client

# --- B2: `total` enviado gigante nao gera 500 ---


@pytest.mark.parametrize(
    "sent",
    [10**400, -(10**400), 10**30, 1e308, -1e308, 2500 + 1, 0],
    ids=["400zeros", "neg400zeros", "1e30", "float-max", "float-min", "mais-um", "zero"],
)
def test_total_enviado_absurdo_vira_price_changed_409(api, world, sent):
    body = api.rejected(base_order(world, total=sent), 409, "PRICE_CHANGED")
    assert body["total"] == 2500


def test_total_enviado_igual_ao_do_servidor_passa(api, world):
    api.ok(base_order(world, total=2500), 2500)
    api.ok(base_order(world, total=2500.4), 2500)


@pytest.mark.parametrize("sent", [True, "2500", None, [2500], {"a": 1}])
def test_total_enviado_sem_tipo_numerico_e_ignorado(api, world, sent):
    api.ok(base_order(world, total=sent), 2500)


# --- I5: total acima de int4 -> 400 ---


def test_total_acima_de_int4_e_400_sem_datafield_error(api, world):
    Product.objects.filter(pk=world.prod_a.pk).update(price_cents=100_000_000)
    item = {"productId": sid(world.prod_a), "quantity": 99}
    body = api.rejected(base_order(world, items=[item] * 3), 400, "ORDER_INVALID")
    assert "limite" in str(body["error"])


def test_total_exatamente_no_limite_passa(api, world):
    Product.objects.filter(pk=world.prod_a.pk).update(price_cents=2_147_483_647)
    api.ok(base_order(world), 2_147_483_647)
    Product.objects.filter(pk=world.prod_a.pk).update(price_cents=2_147_483_648 - 1)
    # 1 centavo de frete passa do limite
    body = api.rejected(
        base_order(world, deliveryType="delivery", addressId=sid(world.a1)), 400, "ORDER_INVALID"
    )
    assert "limite" in str(body["error"])


def test_total_de_item_maximo_x_99_em_100_itens_e_400(api, world):
    Product.objects.filter(pk=world.prod_a.pk).update(price_cents=10_000_000)
    item = {"productId": sid(world.prod_a), "quantity": 99}
    api.rejected(base_order(world, items=[item] * 100), 400, "ORDER_INVALID")


# --- B3: consultas em lote ---


def _queries(api, payload) -> int:
    with CaptureQueriesContext(connection) as ctx:
        api.ok(payload)
    return len(ctx)


def _many_products(world, n):
    products = []
    for i in range(n):
        product = ProductFactory(store=world.store, category=world.cat2, price_cents=100 + i)
        complement = ComplementFactory(store=world.store, required=False, max_quantity=3)
        ComplementOptionFactory(complement=complement, name="Extra", price_cents=10)
        complement.products.add(product)
        products.append((product, complement))
    return products


def test_pedido_de_1_item_tem_poucas_queries(api, world):
    assert _queries(api, base_order(world)) <= 30


def test_100_itens_distintos_nao_aumentam_as_queries(api, world):
    one = _queries(api, base_order(world))
    products = _many_products(world, 100)
    items = [
        {
            "productId": sid(p),
            "quantity": 2,
            "complements": [{"id": sid(c), "options": [{"name": "Extra", "quantity": 1}]}],
        }
        for p, c in products
    ]
    many = _queries(api, base_order(world, items=items))
    assert many <= one + 6, (one, many)
    stored = Order.objects.order_by("-created_at").first()
    assert stored is not None
    assert stored.items.count() == 100
    assert stored.total_cents == sum((100 + i) * 2 + 10 for i in range(100))


def test_100_itens_de_pizza_com_sabores_distintos_em_lote(api, world):
    flavors = []
    for i in range(20):
        flavor = PizzaFlavorFactory(pizza=world.pz1, name=f"Sabor {i}")
        PizzaFlavorPriceFactory(flavor=flavor, size=world.sz1, price_cents=1000 + i)
        flavors.append(flavor)
    one = _queries(api, base_order(world, items=[pizza_item(world.sz1, 1, [world.f1])]))
    items = [pizza_item(world.sz1, 2, [flavors[i % 20], flavors[(i + 1) % 20]]) for i in range(100)]
    many = _queries(api, base_order(world, items=items))
    assert many <= one + 6, (one, many)


def test_cache_da_loja_continua_valendo_regras_de_complemento_em_lote(api, world):
    # Complemento obrigatorio ausente continua barrando mesmo no caminho em lote.
    item = {"productId": sid(world.prod_b), "quantity": 1}
    api.rejected(
        base_order(world, items=[item, {"productId": sid(world.prod_a), "quantity": 1}]), 400
    )


# --- I1: sabor sem preco no tamanho ---


def test_sabor_de_outro_tamanho_sem_preco_neste_e_400(api, world):
    flavor = PizzaFlavorFactory(pizza=world.pz1, name="Sem preco")
    body = api.rejected(
        base_order(world, items=[pizza_item(world.sz1, 1, [flavor])]), 400, "ORDER_INVALID"
    )
    assert body["error"] == "Sabor indisponível neste tamanho."


# --- I2: /orders/changes com since extremo ---


@pytest.fixture
def panel(world, relaxed_throttles):
    return owner_client(world.store)


@pytest.mark.parametrize(
    "since",
    [
        "0001-01-01T00:00:00Z",
        "0001-01-01T00:00:00+14:00",
        "0001-01-01T00:00:00-14:00",
        "1970-01-01T00:00:00Z",
    ],
)
def test_since_muito_antigo_e_400(panel, since):
    response = panel.get("/api/v1/orders/changes", {"since": since})
    assert response.status_code == 400, response.content
    assert response.json()["ok"] is False


def test_since_dentro_do_limite_e_futuro_distante_passam(panel):
    recent = (timezone.now() - timedelta(days=30)).isoformat()
    assert panel.get("/api/v1/orders/changes", {"since": recent}).status_code == 200
    assert panel.get("/api/v1/orders/changes", {"since": "9999-12-31T23:59:59Z"}).status_code == 200
    old = (timezone.now() - timedelta(days=32)).isoformat()
    assert panel.get("/api/v1/orders/changes", {"since": old}).status_code == 400


# --- I3 / I4: chaves de throttle ---


def test_digest_e_hmac_da_secret_key_e_estavel(settings):
    import hashlib

    plain = hashlib.sha256(b"a|b").hexdigest()[:32]
    first = digest("a", "b")
    assert first == digest("a", "b") and len(first) == 32
    assert first != plain
    settings.SECRET_KEY = "outra-chave-" + "x" * 40
    assert digest("a", "b") != first


def test_chave_do_throttle_de_pedido_nao_guarda_telefone_nem_uuid_em_claro(
    world, relaxed_throttles
):
    from apps.orders.api.throttles import OrderCreatePhoneThrottle

    class View:
        kwargs = {"store_id": world.store.pk}

    class Req:
        data = {"customer_id": str(world.u1.pk).upper(), "phone_number": "11999990001"}

    key = OrderCreatePhoneThrottle().get_cache_key(Req(), View())
    assert key is not None
    assert str(world.u1.pk) not in key and "11999990001" not in key
    Req.data = {"customer_id": str(world.u1.pk), "phone_number": "11888880000"}
    assert OrderCreatePhoneThrottle().get_cache_key(Req(), View()) == key


# --- indice parcial de removidos ---


@pytest.mark.django_db
def test_indice_parcial_de_pedidos_removidos_existe():
    with connection.cursor() as cursor:
        cursor.execute("select indexdef from pg_indexes where indexname = 'ix_order_store_deleted'")
        row = cursor.fetchone()
    assert row is not None
    assert "deleted_at IS NOT NULL" in row[0]


# --- OpenAPI ---


def test_openapi_do_pedido_publico_declara_os_erros():
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    path = next(p for p in schema["paths"] if p.endswith("/public/stores/{storeId}/orders"))
    responses = schema["paths"][path]["post"]["responses"]
    assert {"201", "400", "403", "409", "429"} <= set(responses)
    ref = responses["409"]["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("OrderError")
