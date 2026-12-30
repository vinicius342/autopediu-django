"""GET /public/stores/{storeId}/menu: contrato, isolamento entre lojas, privacidade e N+1."""

import datetime as dt
import json
import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.throttling import AnonRateThrottle

from tests.factories import (
    CategoryFactory,
    ComplementFactory,
    ComplementOptionFactory,
    DeliveryCityFactory,
    DeliveryNeighborhoodFactory,
    InvoiceFactory,
    OpeningHourFactory,
    PizzaFactory,
    PizzaFlavorFactory,
    PizzaFlavorPriceFactory,
    PizzaSizeFactory,
    ProductFactory,
    ScheduledPauseFactory,
    StoreFactory,
    StoreSettingsFactory,
    SubscriptionFactory,
)

URL = "/api/v1/public/stores/{}/menu"
# Constante, independente do volume. Real: 18 do menu (com cidades) + folga de 2. As queries do
# throttle (cache em banco nos testes) sao descontadas.
MAX_QUERIES = 20
THROTTLE_MARKERS = ("django_cache_table", "SAVEPOINT")


def menu(client, store):
    return client.get(URL.format(store.id))


def populate(store, *, products=1, pizzas=1, sizes=1, flavors=1, complements=1):
    category = CategoryFactory(store=store)
    prods = [ProductFactory(store=store, category=category) for _ in range(products)]
    pizza_rows = []
    for _ in range(pizzas):
        pizza = PizzaFactory(store=store)
        size_rows = [PizzaSizeFactory(pizza=pizza, price_cents=3000 + i) for i in range(sizes)]
        for _ in range(flavors):
            flavor = PizzaFlavorFactory(pizza=pizza)
            for size in size_rows:
                PizzaFlavorPriceFactory(flavor=flavor, size=size)
        pizza_rows.append(pizza)
    comps = []
    for i in range(complements):
        comp = ComplementFactory(store=store, name=f"Comp {i:02d}")
        ComplementOptionFactory(complement=comp, name="A", position=0)
        ComplementOptionFactory(complement=comp, name="B", position=1)
        comp.categories.add(category)
        if prods:
            comp.products.add(prods[0])
        if pizza_rows:
            comp.pizzas.add(pizza_rows[0])
        comps.append(comp)
    return category, prods, pizza_rows, comps


def keys(value):
    """Todas as chaves de um JSON aninhado."""
    found = set()
    if isinstance(value, dict):
        for k, v in value.items():
            found.add(k)
            found |= keys(v)
    elif isinstance(value, list):
        for item in value:
            found |= keys(item)
    return found


@pytest.fixture
def full_store(db):
    store = StoreFactory(
        restaurant_name="Pizzaria Teste",
        logo_url="https://x.com/l.png",
        description="Desc",
        phone="11999990000",
        address="Rua A, 1",
        closed_for_today_until=timezone.now() + dt.timedelta(hours=3),
    )
    OpeningHourFactory(store=store, day_of_week=1)
    ScheduledPauseFactory(store=store)
    StoreSettingsFactory(
        store=store,
        printer_copies=3,
        payment_methods={"pix": {"enabled": True, "pix_data": {"name": "N", "key": "k"}}},
    )
    city = DeliveryCityFactory(store=store, name="Cidade")
    DeliveryNeighborhoodFactory(city=city, name="Centro", delivery_fee_cents=700)
    return store


def test_contrato_completo(api_client, full_store):
    category, (product,), (pizza,), (comp,) = populate(full_store)
    pizza_size = pizza.sizes.get()
    flavor = pizza.flavors.get()
    r = menu(api_client, full_store)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    data = body["data"]
    assert set(data) == {
        "store",
        "categories",
        "products",
        "pizzas",
        "complements",
        "settings",
        "deliveryCities",
    }

    store = data["store"]
    assert store["id"] == str(full_store.id)
    assert store["publicSlug"] == full_store.public_slug
    assert (store["restaurantName"], store["logoUrl"], store["description"]) == (
        "Pizzaria Teste",
        "https://x.com/l.png",
        "Desc",
    )
    assert (store["phone"], store["address"]) == ("11999990000", "Rua A, 1")
    assert store["openingHours"] == [{"dayOfWeek": 1, "startTime": "10:00", "endTime": "22:00"}]
    assert len(store["scheduledPauses"]) == 1
    assert store["closedForToday"]["resumeAt"]
    assert store["billingBlocked"] is False

    assert [c["id"] for c in data["categories"]] == [str(category.id)]
    assert {"id", "name", "description", "order", "available", "availableDays"} <= set(
        data["categories"][0]
    )
    assert [p["id"] for p in data["products"]] == [str(product.id)]
    assert data["products"][0]["categoryId"] == str(category.id)
    assert {"price", "imageUrl", "available"} <= set(data["products"][0])

    (pz,) = data["pizzas"]
    assert pz["id"] == str(pizza.id)
    assert [s["id"] for s in pz["sizes"]] == [str(pizza_size.id)]
    assert pz["sizes"][0]["pizzaId"] == str(pizza.id)
    assert pz["sizes"][0]["price"] == 3000
    assert [f["id"] for f in pz["flavors"]] == [str(flavor.id)]
    assert pz["flavors"][0]["pricesBySizeId"] == {str(pizza_size.id): 1000}

    (cp,) = data["complements"]
    assert cp["id"] == str(comp.id)
    assert [o["name"] for o in cp["options"]] == ["A", "B"]
    assert cp["linkedCategoryIds"] == [str(category.id)]
    assert cp["linkedProductIds"] == [str(product.id)]
    assert cp["linkedPizzaIds"] == [str(pizza.id)]

    assert set(data["settings"]) == {"paymentMethods"}
    assert data["settings"]["paymentMethods"]["pix"]["pixData"]["key"] == "k"
    assert data["deliveryCities"] == [
        {
            "city": "Cidade",
            "neighborhoods": [{"name": "Centro", "deliveryTimeInMinutes": 30, "deliveryFee": 700}],
        }
    ]


def test_loja_sem_nada_devolve_listas_vazias_e_settings_padrao(api_client, db):
    store = StoreFactory()
    data = menu(api_client, store).json()["data"]
    assert data["categories"] == data["products"] == data["pizzas"] == []
    assert data["complements"] == data["deliveryCities"] == []
    assert set(data["settings"]) == {"paymentMethods"}


def test_billing_blocked_calculado(api_client, db):
    store = StoreFactory()
    subscription = SubscriptionFactory(store=store)
    InvoiceFactory(subscription=subscription, due_date=timezone.now() - dt.timedelta(days=30))
    assert menu(api_client, store).json()["data"]["store"]["billingBlocked"] is True


def test_nao_vaza_itens_de_outra_loja(api_client, store, other_store):
    populate(store, products=2)
    foreign = populate(other_store, products=3, pizzas=2, complements=2)
    foreign_ids = set()
    category, prods, pizzas, comps = foreign
    for row in [category, *prods, *pizzas, *comps]:
        foreign_ids.add(str(row.id))
    DeliveryCityFactory(store=other_store, name="Alheia")
    StoreSettingsFactory(store=other_store, payment_methods={"cash": {"enabled": False}})
    raw = menu(api_client, store).content.decode()
    for foreign_id in foreign_ids:
        assert foreign_id not in raw
    data = json.loads(raw)["data"]
    assert len(data["products"]) == 2 and len(data["pizzas"]) == 1
    assert data["deliveryCities"] == []
    assert str(other_store.id) not in raw


def test_loja_inexistente_404(api_client, db):
    r = api_client.get(URL.format(uuid.uuid4()))
    assert r.status_code == 404
    assert r.json()["ok"] is False


def test_id_malformado_404(api_client, db):
    assert api_client.get("/api/v1/public/stores/x/menu").status_code == 404


def test_sem_campos_privados(api_client, full_store):
    populate(full_store)
    InvoiceFactory(subscription=SubscriptionFactory(store=full_store))
    raw = menu(api_client, full_store).content.decode()
    found = keys(json.loads(raw))
    forbidden = {
        "owner",
        "ownerId",
        "email",
        "ordersSoundEnabled",
        "ordersSoundId",
        "printerPaperWidth",
        "printerFontSize",
        "printerCopies",
        "createdAt",
        "updatedAt",
        "storeId",
        "subscription",
        "invoice",
        "closedForTodayUntil",
    }
    assert not forbidden & found, forbidden & found
    assert full_store.owner.email not in raw
    assert "password" not in raw.lower()


def test_publico_ignora_token_e_aceita_anonimo(api_client, auth_client, store):
    assert menu(api_client, store).status_code == 200
    assert menu(auth_client, store).status_code == 200  # dono logado: mesma resposta publica
    api_client.credentials(HTTP_AUTHORIZATION="Bearer lixo")
    assert menu(api_client, store).status_code == 200


def test_throttle_anonimo(api_client, store, settings):
    AnonRateThrottle.THROTTLE_RATES = {"anon": "2/min"}
    try:
        codes = [menu(api_client, store).status_code for _ in range(3)]
    finally:
        AnonRateThrottle.THROTTLE_RATES = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
    assert codes == [200, 200, 429]


def menu_queries(client, store):
    with CaptureQueriesContext(connection) as ctx:
        assert menu(client, store).status_code == 200
    return [
        q["sql"] for q in ctx.captured_queries if not any(m in q["sql"] for m in THROTTLE_MARKERS)
    ]


def test_n_mais_1_numero_constante_de_queries(api_client, db):
    small = StoreFactory()
    populate(small, products=1, pizzas=1, sizes=1, flavors=1, complements=1)
    DeliveryNeighborhoodFactory(city=DeliveryCityFactory(store=small))
    big = StoreFactory()
    populate(big, products=30, pizzas=5, sizes=4, flavors=10, complements=10)
    city = DeliveryCityFactory(store=big)
    for _ in range(20):
        DeliveryNeighborhoodFactory(city=city)

    n_small = len(menu_queries(api_client, small))
    n_big = len(menu_queries(api_client, big))
    data = menu(api_client, big).json()["data"]
    assert n_big == n_small <= MAX_QUERIES, (n_small, n_big)
    assert len(data["products"]) == 30 and len(data["pizzas"]) == 5
    assert all(len(p["sizes"]) == 4 and len(p["flavors"]) == 10 for p in data["pizzas"])
    assert all(len(f["pricesBySizeId"]) == 4 for p in data["pizzas"] for f in p["flavors"])
    assert len(data["complements"]) == 10


def test_limite_de_queries_do_menu(api_client, store):
    populate(store, products=30, pizzas=5, sizes=4, flavors=10, complements=10)
    DeliveryNeighborhoodFactory(city=DeliveryCityFactory(store=store))
    assert len(menu_queries(api_client, store)) <= MAX_QUERIES


def test_vinculo_cruzado_gravado_no_banco_nao_aparece_no_menu(api_client, store, other_store):
    _, _, _, (comp,) = populate(store)
    foreign_category, (foreign_product,), (foreign_pizza,), _ = populate(other_store)
    # Vinculo cruzado inserido direto (a API nunca permite): o menu nao pode vaza-lo.
    comp.categories.add(foreign_category)
    comp.products.add(foreign_product)
    comp.pizzas.add(foreign_pizza)
    raw = menu(api_client, store).content.decode()
    for foreign in (foreign_category, foreign_product, foreign_pizza):
        assert str(foreign.id) not in raw
    (cp,) = json.loads(raw)["data"]["complements"]
    assert len(cp["linkedCategoryIds"]) == len(cp["linkedProductIds"]) == 1
    assert len(cp["linkedPizzaIds"]) == 1
