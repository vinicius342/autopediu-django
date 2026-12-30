"""API de complementos: CRUD, vinculos, isolamento de loja, N+1 e entradas maliciosas."""

import uuid

import pytest

from apps.catalog.models import Complement
from tests.factories import (
    CategoryFactory,
    ComplementFactory,
    ComplementOptionFactory,
    PizzaFactory,
    ProductFactory,
    StoreFactory,
)

URL = "/api/v1/complements"
PUBLIC = "/api/v1/public/stores/{}/complements"


def opt(name, **extra):
    return {"name": name, "price": 100, "available": True, **extra}


def test_create_retorna_contrato_do_front(auth_client, store):
    category = CategoryFactory(store=store)
    product = ProductFactory(store=store, category=category)
    pizza = PizzaFactory(store=store)
    payload = {
        "name": "Extras",
        "description": "Turbine",
        "required": True,
        "available": True,
        "minQuantity": 1,
        "maxQuantity": 3,
        "isGlobal": False,
        "options": [opt("Bacon", price=300), opt("Queijo", available=False)],
        "linkedCategoryIds": [str(category.id)],
        "linkedProductIds": [str(product.id)],
        "linkedPizzaIds": [str(pizza.id)],
    }
    r = auth_client.post(URL, payload, format="json")
    assert r.status_code == 201, r.json()
    data = r.json()["data"]
    assert r.json()["ok"] is True
    assert {
        "id",
        "name",
        "description",
        "required",
        "available",
        "minQuantity",
        "maxQuantity",
        "options",
        "isGlobal",
        "linkedCategoryIds",
        "linkedProductIds",
        "linkedPizzaIds",
    } <= set(data)
    assert data["minQuantity"] == 1 and data["maxQuantity"] == 3
    assert [(o["name"], o["price"], o["available"]) for o in data["options"]] == [
        ("Bacon", 300, True),
        ("Queijo", 100, False),
    ]
    assert data["linkedCategoryIds"] == [str(category.id)]
    assert data["linkedProductIds"] == [str(product.id)]
    assert data["linkedPizzaIds"] == [str(pizza.id)]
    again = auth_client.get(f"{URL}/{data['id']}").json()["data"]
    assert again["linkedPizzaIds"] == [str(pizza.id)]


def test_defaults_e_substituicao_de_vinculos(auth_client, store):
    c1, c2 = CategoryFactory(store=store), CategoryFactory(store=store)
    r = auth_client.post(
        URL, {"name": "X", "linkedCategoryIds": [str(c1.id), str(c1.id)]}, format="json"
    )
    assert r.status_code == 201
    data = r.json()["data"]
    assert data["available"] is True and data["required"] is False
    assert data["options"] == [] and data["linkedCategoryIds"] == [str(c1.id)]
    r = auth_client.patch(f"{URL}/{data['id']}", {"linkedCategoryIds": [str(c2.id)]}, format="json")
    assert r.json()["data"]["linkedCategoryIds"] == [str(c2.id)]
    r = auth_client.patch(f"{URL}/{data['id']}", {"name": "Y"}, format="json")
    assert r.json()["data"]["linkedCategoryIds"] == [str(c2.id)]
    r = auth_client.patch(f"{URL}/{data['id']}", {"linkedCategoryIds": []}, format="json")
    assert r.json()["data"]["linkedCategoryIds"] == []


def test_min_maior_que_max_400(auth_client, store):
    r = auth_client.post(URL, {"name": "X", "minQuantity": 5, "maxQuantity": 2}, format="json")
    assert r.status_code == 400
    assert r.json()["code"] == "COMPLEMENT_INVALID"
    comp = ComplementFactory(store=store, min_quantity=1, max_quantity=3)
    r = auth_client.patch(f"{URL}/{comp.id}", {"minQuantity": 9}, format="json")
    assert r.status_code == 400  # mescla com o max ja gravado
    comp.refresh_from_db()
    assert comp.min_quantity == 1
    ok = auth_client.patch(
        f"{URL}/{comp.id}", {"minQuantity": None, "maxQuantity": None}, format="json"
    )
    assert ok.status_code == 200


def test_delete_remove_complemento_e_opcoes(auth_client, store):
    comp = ComplementFactory(store=store)
    ComplementOptionFactory(complement=comp)
    r = auth_client.delete(f"{URL}/{comp.id}")
    assert (r.status_code, r.json()) == (200, {"ok": True, "data": True})
    assert not Complement.objects.filter(pk=comp.id).exists()
    assert auth_client.delete(f"{URL}/{comp.id}").status_code == 404


def test_list_filtros(auth_client, store, other_store):
    category = CategoryFactory(store=store)
    product = ProductFactory(store=store, category=category)
    pizza = PizzaFactory(store=store)
    a, b, c = (ComplementFactory(store=store, name=n) for n in "ABC")
    ComplementFactory(store=other_store, name="D")
    a.products.add(product)
    b.categories.add(category)
    c.pizzas.add(pizza)

    def names(query=""):
        r = auth_client.get(f"{URL}{query}")
        assert r.status_code == 200
        return [x["name"] for x in r.json()["data"]]

    assert names() == ["A", "B", "C"]
    assert names(f"?productId={product.id}") == ["A"]
    assert names(f"?categoryId={category.id}") == ["B"]
    assert names(f"?pizzaId={pizza.id}") == ["C"]
    assert names(f"?productId={product.id}&categoryId={category.id}") == []
    assert names(f"?productId={uuid.uuid4()}") == []


def test_unlink(auth_client, store):
    category, other = CategoryFactory(store=store), CategoryFactory(store=store)
    pizza = PizzaFactory(store=store)
    comp = ComplementFactory(store=store)
    comp.categories.add(category, other)
    comp.pizzas.add(pizza)
    r = auth_client.delete(f"{URL}/{comp.id}/categories/{category.id}")
    assert (r.status_code, r.json()) == (200, {"ok": True, "data": True})
    assert list(comp.categories.values_list("id", flat=True)) == [other.id]
    again = auth_client.delete(f"{URL}/{comp.id}/categories/{category.id}")
    assert (again.status_code, again.json()["data"]) == (200, True)
    r = auth_client.delete(f"{URL}/{comp.id}/pizzas/{pizza.id}")
    assert (r.status_code, r.json()) == (200, {"ok": True, "data": True})
    assert comp.pizzas.count() == 0
    assert Complement.objects.filter(pk=comp.id).exists()
    assert auth_client.delete(f"{URL}/{uuid.uuid4()}/pizzas/{pizza.id}").status_code == 404


# --- Isolamento de loja (IDOR) ----------------------------------------------------------------


def test_rota_de_outra_loja_da_404(auth_client, other_store):
    foreign = ComplementFactory(store=other_store)
    ComplementOptionFactory(complement=foreign, name="Z")
    category = CategoryFactory(store=other_store)
    foreign.categories.add(category)
    assert auth_client.get(f"{URL}/{foreign.id}").status_code == 404
    assert (
        auth_client.patch(f"{URL}/{foreign.id}", {"name": "hack"}, format="json").status_code == 404
    )
    assert auth_client.delete(f"{URL}/{foreign.id}").status_code == 404
    url = f"{URL}/{foreign.id}/categories/{category.id}"
    assert auth_client.delete(url).status_code == 404
    assert auth_client.delete(f"{URL}/{foreign.id}/pizzas/{uuid.uuid4()}").status_code == 404
    foreign.refresh_from_db()
    assert foreign.name != "hack"
    assert foreign.categories.count() == 1
    assert foreign.options.count() == 1
    assert auth_client.get(URL).json()["data"] == []


def test_vinculo_de_outra_loja_ou_inexistente_400_sem_vazar(auth_client, store, other_store):
    foreign_cat = CategoryFactory(store=other_store)
    foreign_product = ProductFactory(store=other_store)
    foreign_pizza = PizzaFactory(store=other_store)
    for field, target in [
        ("linkedCategoryIds", foreign_cat),
        ("linkedProductIds", foreign_product),
        ("linkedPizzaIds", foreign_pizza),
    ]:
        for value in (str(target.id), str(uuid.uuid4())):
            r = auth_client.post(URL, {"name": "X", field: [value]}, format="json")
            assert r.status_code == 400
            body = r.json()
            assert body["code"] == "COMPLEMENT_INVALID"
            assert value not in body["message"]
    mine = ComplementFactory(store=store)
    r = auth_client.patch(
        f"{URL}/{mine.id}", {"linkedCategoryIds": [str(foreign_cat.id)]}, format="json"
    )
    assert r.status_code == 400
    assert mine.categories.count() == 0
    assert Complement.objects.filter(name="X").count() == 0


def test_filtro_com_id_de_outra_loja_nao_vaza(auth_client, other_store):
    foreign_product = ProductFactory(store=other_store)
    ComplementFactory(store=other_store).products.add(foreign_product)
    assert auth_client.get(f"{URL}?productId={foreign_product.id}").json()["data"] == []


def test_corpo_nao_escolhe_a_loja(auth_client, store, other_store):
    r = auth_client.post(
        URL,
        {"name": "X", "store": str(other_store.id), "storeId": str(other_store.id)},
        format="json",
    )
    assert r.status_code == 201
    assert Complement.objects.get(pk=r.json()["data"]["id"]).store_id == store.id


# --- N+1 --------------------------------------------------------------------------------------


def _grow(store, product, category, n):
    for _ in range(n):
        comp = ComplementFactory(store=store)
        comp.categories.add(category)
        comp.products.add(product)
        for _ in range(3):
            ComplementOptionFactory(complement=comp)


def _queries(client, url, params=None):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as ctx:
        r = client.get(url, params)
    assert r.status_code == 200
    return len(ctx), len(r.json()["data"])


def test_lista_sem_n_mais_1(auth_client, store, django_assert_max_num_queries):
    category = CategoryFactory(store=store)
    product = ProductFactory(store=store, category=category)
    _grow(store, product, category, 2)
    few, _ = _queries(auth_client, URL)
    _grow(store, product, category, 15)
    many, size = _queries(auth_client, URL)
    assert size == 17
    assert many == few  # numero de queries independe do numero de complementos
    with django_assert_max_num_queries(14):  # auth + throttle (cache em banco) + 5 de dados
        auth_client.get(URL)


def test_publico_sem_n_mais_1(api_client, store):
    category = CategoryFactory(store=store)
    product = ProductFactory(store=store, category=category)
    url, params = PUBLIC.format(store.id), {"productId": str(product.id)}
    _grow(store, product, category, 2)
    few, _ = _queries(api_client, url, params)
    _grow(store, product, category, 15)
    many, size = _queries(api_client, url, params)
    assert size == 17
    assert many == few


# --- Entradas maliciosas ----------------------------------------------------------------------

BAD_BODIES = [
    {},
    {"name": ""},
    {"name": "   "},
    {"name": 5},
    {"name": None},
    {"name": "x" * 10_000},
    {"name": "X", "description": "d" * 100_000},
    {"name": "X", "required": "talvez"},
    {"name": "X", "required": None},
    {"name": "X", "minQuantity": "abc"},
    {"name": "X", "minQuantity": -1},
    {"name": "X", "minQuantity": 10**12},
    {"name": "X", "maxQuantity": 1.5},
    {"name": "X", "maxQuantity": {"a": 1}},
    {"name": "X", "linkedCategoryIds": "x"},
    {"name": "X", "linkedCategoryIds": ["nao-uuid"]},
    {"name": "X", "linkedProductIds": [1, 2]},
    {"name": "X", "linkedPizzaIds": [None]},
    {"name": "X", "linkedPizzaIds": {"a": "b"}},
    {"name": "X", "linkedCategoryIds": [str(uuid.uuid4()) for _ in range(201)]},
    {"name": "X", "options": [{"name": "A" * 10**6}]},
    {"name": "X", "options": [{"name": "A", "price": [1]}]},
]


@pytest.mark.parametrize("body", BAD_BODIES, ids=range(len(BAD_BODIES)))
def test_corpo_malicioso_nunca_500(auth_client, store, body):
    r = auth_client.post(URL, body, format="json")
    assert r.status_code == 400, r.content[:200]
    assert r.json()["ok"] is False
    assert Complement.objects.count() == 0


@pytest.mark.parametrize("raw", ["[]", '"texto"', "123", "null", "{", "[[[[[[" * 5000])
def test_json_estranho_nunca_500(auth_client, store, raw):
    comp = ComplementFactory(store=store)
    for method, url in [("post", URL), ("patch", f"{URL}/{comp.id}")]:
        r = getattr(auth_client, method)(url, raw, content_type="application/json")
        assert r.status_code == 400, (method, r.content[:200])


def test_ids_malformados_na_rota_e_filtros(auth_client, public_store=None):
    for path in ["x", "123", "../etc", "null"]:
        assert auth_client.get(f"{URL}/{path}").status_code == 404
        assert auth_client.delete(f"{URL}/{uuid.uuid4()}/categories/{path}").status_code == 404
    for query in [
        "productId=x",
        "categoryId=",
        "pizzaId=1%27%20OR%201=1",
        "productId=" + "a" * 5000,
    ]:
        r = auth_client.get(f"{URL}?{query}")
        assert r.status_code == 400, query
        assert r.json()["code"] == "VALIDATION_ERROR"


def test_sem_loja_403(api_client, db):
    from tests.factories import UserFactory
    from tests.utils import authenticate

    client = authenticate(api_client, UserFactory())
    assert client.get(URL).status_code == 403


# --- Publico ----------------------------------------------------------------------------------


def test_publico_lista_por_filtro(api_client, store, other_store):
    category = CategoryFactory(store=store)
    product = ProductFactory(store=store, category=category)
    pizza = PizzaFactory(store=store)
    a = ComplementFactory(store=store, name="A")
    b = ComplementFactory(store=store, name="B")
    c = ComplementFactory(store=store, name="C")
    ComplementOptionFactory(complement=a, name="Bacon", price_cents=300)
    a.products.add(product)
    b.categories.add(category)
    c.pizzas.add(pizza)

    def names(**params):
        r = api_client.get(PUBLIC.format(store.id), params)
        assert r.status_code == 200, r.json()
        return r.json()["data"]

    data = names(productId=str(product.id))
    assert [x["name"] for x in data] == ["A"]
    assert data[0]["options"][0]["price"] == 300
    assert [x["name"] for x in names(categoryId=str(category.id))] == ["B"]
    assert [x["name"] for x in names(pizzaId=str(pizza.id))] == ["C"]
    # id de produto da loja A consultado na loja B: vazio (filtra por loja)
    r = api_client.get(PUBLIC.format(other_store.id), {"productId": str(product.id)})
    assert r.status_code == 200 and r.json()["data"] == []


def test_publico_validacoes(api_client, store):
    url = PUBLIC.format(store.id)
    assert api_client.get(url).status_code == 400
    both = {"productId": str(uuid.uuid4()), "pizzaId": str(uuid.uuid4())}
    assert api_client.get(url, both).status_code == 400
    assert api_client.get(url, {"productId": "lixo"}).status_code == 400
    assert (
        api_client.get(PUBLIC.format(uuid.uuid4()), {"productId": str(uuid.uuid4())}).status_code
        == 404
    )
    assert api_client.get(PUBLIC.format(uuid.uuid4())).status_code == 404
    assert api_client.get(PUBLIC.format("nao-uuid")).status_code == 404


def test_publico_ignora_token_e_tem_throttle(api_client, store):
    other = StoreFactory()
    url = PUBLIC.format(store.id)
    params = {"productId": str(uuid.uuid4())}
    from tests.utils import owner_client

    assert owner_client(other).get(url, params).status_code == 200
    from rest_framework.throttling import AnonRateThrottle

    AnonRateThrottle.THROTTLE_RATES = {**AnonRateThrottle.THROTTLE_RATES, "anon": "2/min"}
    try:
        codes = [api_client.get(url, params).status_code for _ in range(4)]
    finally:
        AnonRateThrottle.THROTTLE_RATES = {**AnonRateThrottle.THROTTLE_RATES, "anon": "120/min"}
    assert codes[-1] == 429


def test_publico_nao_expoe_datas_de_controle(api_client, store):
    product = ProductFactory(store=store, category=CategoryFactory(store=store))
    ComplementFactory(store=store).products.add(product)
    r = api_client.get(PUBLIC.format(store.id), {"productId": str(product.id)})
    (item,) = r.json()["data"]
    assert "createdAt" not in item and "updatedAt" not in item
    assert {"options", "linkedProductIds", "linkedPizzaIds", "linkedCategoryIds"} <= set(item)
