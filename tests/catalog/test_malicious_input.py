"""Entradas maliciosas ou malformadas: sempre 4xx do envelope, nunca 500."""

import pytest

from tests.factories import CategoryFactory, PizzaFactory, ProductFactory

URLS = [
    "/api/v1/categories",
    "/api/v1/products",
    "/api/v1/pizzas",
]


def nested(depth):
    return "[" * depth + "]" * depth


@pytest.mark.parametrize("url", URLS)
@pytest.mark.parametrize(
    "raw",
    [
        "[]",
        "null",
        '"texto"',
        "123",
        "true",
        "{",
        "",
        '{"name": }',
        '{"name": NaN}',
        nested(5000),
        '{"a":' * 3000 + "1" + "}" * 3000,
        '{"name": "\\u0000"}',
        '{"name": "\\ud800"}',
    ],
)
def test_corpo_malformado_nunca_500(auth_client, url, raw):
    r = auth_client.post(url, raw, content_type="application/json")
    assert 400 <= r.status_code < 500, (url, raw[:30], r.status_code)
    assert r.json()["ok"] is False


@pytest.mark.parametrize("url", URLS)
def test_content_type_errado(auth_client, url):
    r = auth_client.post(url, "name=x", content_type="application/x-www-form-urlencoded")
    assert r.status_code == 415


@pytest.mark.parametrize("url", ["/api/v1/categories/nao-uuid", "/api/v1/products/123",
                                 "/api/v1/pizzas/../x", "/api/v1/pizza-sizes/abc",
                                 "/api/v1/pizza-flavors/abc", "/api/v1/pizzas/xyz/sizes",
                                 "/api/v1/pizzas/xyz/flavors"])  # fmt: skip
def test_id_de_rota_invalido_e_404(auth_client, url):
    for method in ("get", "patch", "delete"):
        assert getattr(auth_client, method)(url).status_code == 404


@pytest.mark.parametrize(
    "value",
    [
        "'; DROP TABLE catalog_category;--",
        "<script>alert(1)</script>",
        "\u202e\u0000"[:1],
        "😀" * 30,
        "ñ" * 120,
        " padded ",
    ],
)
def test_texto_estranho_e_tratado_como_dado(auth_client, value):
    r = auth_client.post("/api/v1/categories", {"name": value, "description": value}, format="json")
    assert r.status_code == 201
    assert r.json()["data"]["name"] == value.strip()
    assert auth_client.get("/api/v1/categories").status_code == 200


def test_query_params_estranhos_ignorados(auth_client, store):
    c = CategoryFactory(store=store)
    for qs in (
        "?withProducts[]=1",
        "?withProducts=",
        "?withProducts=true&withProducts=false&x=%00",
    ):
        r = auth_client.get(f"/api/v1/categories/{c.id}{qs}")
        assert r.status_code == 200
    assert auth_client.delete(f"/api/v1/categories/{c.id}?withProducts=%00").status_code == 400


def test_ids_de_outra_loja_em_todos_os_corpos(auth_client, store, other_store):
    foreign_cat = CategoryFactory(store=other_store)
    own_cat = CategoryFactory(store=store)
    r = auth_client.post(
        "/api/v1/products",
        {
            "name": "p",
            "price": 1,
            "categoryId": str(foreign_cat.id),
            "storeId": str(other_store.id),
        },
        format="json",
    )
    assert r.status_code == 400
    product = ProductFactory(store=store, category=own_cat)
    r = auth_client.patch(
        f"/api/v1/products/{product.id}", {"categoryId": str(foreign_cat.id)}, format="json"
    )
    assert r.status_code == 400
    pizza = PizzaFactory(store=store)
    r = auth_client.post(f"/api/v1/pizzas/{pizza.id}/flavors", {"name": "x", "pricesBySizeId": {
        str(foreign_cat.id): 1}}, format="json")  # fmt: skip
    assert r.status_code == 400


def test_sem_loja_403(db):
    from rest_framework.test import APIClient

    from tests.factories import UserFactory
    from tests.utils import authenticate

    client = authenticate(APIClient(), UserFactory())
    assert client.get("/api/v1/categories").status_code == 403
