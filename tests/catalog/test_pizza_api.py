# ruff: noqa: E501
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.catalog.models import Pizza, PizzaFlavor, PizzaFlavorPrice, PizzaSize
from tests.factories import (
    CategoryFactory,
    PizzaFactory,
    PizzaFlavorFactory,
    PizzaFlavorPriceFactory,
    PizzaSizeFactory,
    ProductFactory,
)

URL = "/api/v1/pizzas"


def data(response):
    return response.json()["data"]


@pytest.fixture
def pizza(store):
    return PizzaFactory(store=store)


class TestPizza:
    def test_crud(self, auth_client, store):
        r = auth_client.post(
            URL, {"name": "Pizzas", "order": 2, "imageUrl": "https://x.com/p.jpg"}, format="json"
        )
        assert r.status_code == 201
        body = data(r)
        assert body["order"] == 2 and body["available"] is True
        pid = body["id"]
        assert Pizza.objects.get(pk=pid).store_id == store.id
        assert (
            auth_client.patch(f"{URL}/{pid}", {"available": False}, format="json").status_code
            == 200
        )
        assert data(auth_client.get(f"{URL}/{pid}"))["available"] is False
        assert [p["id"] for p in data(auth_client.get(URL))] == [pid]
        assert auth_client.delete(f"{URL}/{pid}").status_code == 200
        assert not Pizza.objects.exists()

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"name": ""},
            {"name": "X", "available": "yes"},
            {"name": "X", "imageUrl": "javascript:1"},
        ],
    )
    def test_invalido(self, auth_client, payload):
        assert auth_client.post(URL, payload, format="json").status_code == 400

    def test_delete_cascata(self, auth_client, pizza):
        size = PizzaSizeFactory(pizza=pizza)
        flavor = PizzaFlavorFactory(pizza=pizza)
        PizzaFlavorPriceFactory(flavor=flavor, size=size)
        assert auth_client.delete(f"{URL}/{pizza.id}").status_code == 200
        assert not (
            PizzaSize.objects.exists()
            or PizzaFlavor.objects.exists()
            or PizzaFlavorPrice.objects.exists()
        )

    def test_outra_loja_404(self, auth_client, other_store):
        foreign = PizzaFactory(store=other_store)
        assert auth_client.get(f"{URL}/{foreign.id}").status_code == 404
        assert (
            auth_client.patch(f"{URL}/{foreign.id}", {"name": "x"}, format="json").status_code
            == 404
        )
        assert auth_client.delete(f"{URL}/{foreign.id}").status_code == 404
        assert Pizza.objects.filter(pk=foreign.pk).exists()


class TestSizes:
    def test_crud(self, auth_client, store, pizza):
        r = auth_client.post(
            f"{URL}/{pizza.id}/sizes",
            {"name": "Grande", "slices": 8, "price": 4500, "availableFlavorQuantities": [3, 1, 2]},
            format="json",
        )
        assert r.status_code == 201
        body = data(r)
        assert body["pizzaId"] == str(pizza.id)
        assert body["price"] == 4500 and body["availableFlavorQuantities"] == [1, 2, 3]
        size = PizzaSize.objects.get(pk=body["id"])
        assert size.store_id == store.id
        url = f"/api/v1/pizza-sizes/{size.id}"
        assert data(auth_client.get(url))["name"] == "Grande"
        r = auth_client.patch(
            url, {"price": 100, "available": False, "slices": None}, format="json"
        )
        assert r.status_code == 200
        size.refresh_from_db()
        assert (size.price_cents, size.available, size.slices) == (100, False, None)
        assert [s["id"] for s in data(auth_client.get(f"{URL}/{pizza.id}/sizes"))] == [str(size.id)]
        assert [s["id"] for s in data(auth_client.get("/api/v1/pizza-sizes"))] == [str(size.id)]
        assert auth_client.delete(url).status_code == 200
        assert not PizzaSize.objects.exists()

    def test_padrao_de_sabores_e_1(self, auth_client, pizza):
        r = auth_client.post(f"{URL}/{pizza.id}/sizes", {"name": "P", "price": 1000}, format="json")
        assert data(r)["availableFlavorQuantities"] == [1]

    @pytest.mark.parametrize(
        "qty",
        [
            [],
            [0],
            [11],
            [1, 1],
            [1, 2, 2],
            "1",
            None,
            [1.5],
            ["1"],
            [True],
            [-1],
            list(range(1, 12)),
            {"a": 1},
        ],
    )
    def test_quantidades_invalidas(self, auth_client, pizza, qty):
        r = auth_client.post(
            f"{URL}/{pizza.id}/sizes",
            {"name": "P", "price": 1000, "availableFlavorQuantities": qty},
            format="json",
        )
        assert r.status_code == 400, qty
        assert PizzaSize.objects.count() == 0

    def test_quantidades_1_a_10_ok(self, auth_client, pizza):
        r = auth_client.post(
            f"{URL}/{pizza.id}/sizes",
            {"name": "P", "price": 1000, "availableFlavorQuantities": list(range(1, 11))},
            format="json",
        )
        assert r.status_code == 201

    @pytest.mark.parametrize(
        "extra",
        [{"price": -1}, {"price": 1.5}, {"price": "10"}, {"price": None}, {"slices": 0}, {"slices": "8"},
         {"slices": 1000}, {"name": "x" * 61}, {"name": ""}, {"available": "false"}],
    )  # fmt: skip
    def test_invalidos(self, auth_client, pizza, extra):
        body = {"name": "P", "price": 1000, **extra}
        assert auth_client.post(f"{URL}/{pizza.id}/sizes", body, format="json").status_code == 400

    def test_corpo_pizza_id_e_ignorado(self, auth_client, store, pizza, other_store):
        foreign = PizzaFactory(store=other_store)
        r = auth_client.post(
            f"{URL}/{pizza.id}/sizes",
            {"name": "P", "price": 1, "pizzaId": str(foreign.id), "storeId": str(other_store.id)},
            format="json",
        )
        size = PizzaSize.objects.get(pk=data(r)["id"])
        assert size.pizza_id == pizza.id and size.store_id == store.id

    def test_idor(self, auth_client, other_store):
        foreign_pizza = PizzaFactory(store=other_store)
        size = PizzaSizeFactory(pizza=foreign_pizza)
        base = f"{URL}/{foreign_pizza.id}/sizes"
        assert auth_client.get(base).status_code == 404
        assert auth_client.post(base, {"name": "P", "price": 1}, format="json").status_code == 404
        url = f"/api/v1/pizza-sizes/{size.id}"
        assert auth_client.get(url).status_code == 404
        assert auth_client.patch(url, {"name": "h"}, format="json").status_code == 404
        assert auth_client.delete(url).status_code == 404
        assert PizzaSize.objects.filter(pk=size.pk).exists()
        assert data(auth_client.get("/api/v1/pizza-sizes")) == []


class TestFlavors:
    @pytest.fixture
    def sizes(self, pizza):
        return PizzaSizeFactory(pizza=pizza, name="P"), PizzaSizeFactory(pizza=pizza, name="G")

    def test_crud_com_precos(self, auth_client, store, pizza, sizes):
        s1, s2 = sizes
        r = auth_client.post(
            f"{URL}/{pizza.id}/flavors",
            {"name": "Calabresa", "description": "d", "pricesBySizeId": {str(s1.id): 1000, str(s2.id): 2000}},
            format="json",
        )  # fmt: skip
        assert r.status_code == 201
        body = data(r)
        assert body["pricesBySizeId"] == {str(s1.id): 1000, str(s2.id): 2000}
        assert body["pizzaId"] == str(pizza.id)
        flavor = PizzaFlavor.objects.get(pk=body["id"])
        assert flavor.store_id == store.id and flavor.prices.count() == 2
        url = f"/api/v1/pizza-flavors/{flavor.id}"
        assert data(auth_client.get(url))["pricesBySizeId"] == body["pricesBySizeId"]
        assert len(data(auth_client.get(f"{URL}/{pizza.id}/flavors"))) == 1
        assert len(data(auth_client.get("/api/v1/pizza-flavors"))) == 1
        assert auth_client.delete(url).status_code == 200
        assert not PizzaFlavorPrice.objects.exists()
        assert PizzaSize.objects.count() == 2  # tamanhos permanecem

    def test_sem_precos(self, auth_client, pizza):
        r = auth_client.post(f"{URL}/{pizza.id}/flavors", {"name": "Mussarela"}, format="json")
        assert data(r)["pricesBySizeId"] == {}

    def test_update_substitui_precos(self, auth_client, pizza, sizes):
        s1, s2 = sizes
        flavor = PizzaFlavorFactory(pizza=pizza)
        PizzaFlavorPriceFactory(flavor=flavor, size=s1, price_cents=1)
        PizzaFlavorPriceFactory(flavor=flavor, size=s2, price_cents=2)
        url = f"/api/v1/pizza-flavors/{flavor.id}"
        r = auth_client.patch(url, {"pricesBySizeId": {str(s2.id): 999}}, format="json")
        assert r.status_code == 200
        assert data(r)["pricesBySizeId"] == {str(s2.id): 999}
        assert list(flavor.prices.values_list("size_id", "price_cents")) == [(s2.id, 999)]

    def test_update_sem_campo_mantem_precos(self, auth_client, pizza, sizes):
        flavor = PizzaFlavorFactory(pizza=pizza)
        PizzaFlavorPriceFactory(flavor=flavor, size=sizes[0], price_cents=7)
        r = auth_client.patch(f"/api/v1/pizza-flavors/{flavor.id}", {"name": "Novo"}, format="json")
        assert data(r)["pricesBySizeId"] == {str(sizes[0].id): 7}

    def test_update_com_objeto_vazio_limpa(self, auth_client, pizza, sizes):
        flavor = PizzaFlavorFactory(pizza=pizza)
        PizzaFlavorPriceFactory(flavor=flavor, size=sizes[0])
        r = auth_client.patch(
            f"/api/v1/pizza-flavors/{flavor.id}", {"pricesBySizeId": {}}, format="json"
        )
        assert r.status_code == 200 and data(r)["pricesBySizeId"] == {}

    def test_preco_de_tamanho_de_outra_pizza_da_mesma_loja(self, auth_client, store, pizza):
        other_pizza = PizzaFactory(store=store)
        foreign_size = PizzaSizeFactory(pizza=other_pizza)
        r = auth_client.post(
            f"{URL}/{pizza.id}/flavors",
            {"name": "X", "pricesBySizeId": {str(foreign_size.id): 100}},
            format="json",
        )
        assert r.status_code == 400 and r.json()["code"] == "VALIDATION_ERROR"
        assert PizzaFlavor.objects.count() == 0  # rollback do sabor

    def test_preco_de_tamanho_de_outra_loja(self, auth_client, pizza, other_store):
        foreign_size = PizzaSizeFactory(pizza=PizzaFactory(store=other_store))
        r = auth_client.post(
            f"{URL}/{pizza.id}/flavors",
            {"name": "X", "pricesBySizeId": {str(foreign_size.id): 100}},
            format="json",
        )
        assert r.status_code == 400
        assert PizzaFlavor.objects.count() == 0

    def test_update_invalido_nao_altera_nada(self, auth_client, pizza, sizes):
        flavor = PizzaFlavorFactory(pizza=pizza, name="Orig")
        PizzaFlavorPriceFactory(flavor=flavor, size=sizes[0], price_cents=5)
        other_pizza_size = PizzaSizeFactory(pizza=PizzaFactory(store=pizza.store))
        r = auth_client.patch(
            f"/api/v1/pizza-flavors/{flavor.id}",
            {"name": "Mudou", "pricesBySizeId": {str(other_pizza_size.id): 1}},
            format="json",
        )
        assert r.status_code == 400
        flavor.refresh_from_db()
        assert flavor.name == "Orig"
        assert list(flavor.prices.values_list("price_cents", flat=True)) == [5]

    @pytest.mark.parametrize(
        "prices",
        [
            {"nao-uuid": 100},
            {"": 1},
            {"00000000-0000-0000-0000-000000000000": 100},
            [1, 2],
            "x",
            None,
            5,
        ],
    )
    def test_precos_malformados(self, auth_client, pizza, prices):
        r = auth_client.post(
            f"{URL}/{pizza.id}/flavors", {"name": "X", "pricesBySizeId": prices}, format="json"
        )
        assert r.status_code == 400

    @pytest.mark.parametrize("value", [-1, 1.5, "100", None, True, [1], 10**12])
    def test_valor_de_preco_invalido(self, auth_client, pizza, sizes, value):
        r = auth_client.post(
            f"{URL}/{pizza.id}/flavors",
            {"name": "X", "pricesBySizeId": {str(sizes[0].id): value}},
            format="json",
        )
        assert r.status_code == 400
        assert PizzaFlavor.objects.count() == 0

    def test_excesso_de_precos(self, auth_client, pizza):
        import uuid

        prices = {str(uuid.uuid4()): 1 for _ in range(101)}
        r = auth_client.post(
            f"{URL}/{pizza.id}/flavors", {"name": "X", "pricesBySizeId": prices}, format="json"
        )
        assert r.status_code == 400

    def test_pizza_id_do_corpo_no_patch_e_ignorado(self, auth_client, store, pizza):
        flavor = PizzaFlavorFactory(pizza=pizza)
        other = PizzaFactory(store=store)
        auth_client.patch(
            f"/api/v1/pizza-flavors/{flavor.id}", {"pizzaId": str(other.id)}, format="json"
        )  # corpo so com campo fora da whitelist -> 400, e nada muda
        flavor.refresh_from_db()
        assert flavor.pizza_id == pizza.id

    def test_idor(self, auth_client, other_store):
        foreign_pizza = PizzaFactory(store=other_store)
        flavor = PizzaFlavorFactory(pizza=foreign_pizza)
        base = f"{URL}/{foreign_pizza.id}/flavors"
        assert auth_client.get(base).status_code == 404
        assert auth_client.post(base, {"name": "X"}, format="json").status_code == 404
        url = f"/api/v1/pizza-flavors/{flavor.id}"
        assert auth_client.get(url).status_code == 404
        assert auth_client.patch(url, {"name": "h"}, format="json").status_code == 404
        assert auth_client.delete(url).status_code == 404
        assert data(auth_client.get("/api/v1/pizza-flavors")) == []
        assert PizzaFlavor.objects.filter(pk=flavor.pk).exists()


def _count(client, url):
    with CaptureQueriesContext(connection) as ctx:
        response = client.get(url)
    assert response.status_code == 200
    return len(ctx), len(data(response))


class TestQueries:
    """O numero de queries nao pode crescer com a quantidade de itens (sem N+1)."""

    def test_sabores_com_precos(self, auth_client, pizza):
        size = PizzaSizeFactory(pizza=pizza)
        PizzaFlavorPriceFactory(flavor=PizzaFlavorFactory(pizza=pizza), size=size)
        url = f"{URL}/{pizza.id}/flavors"
        few, n_few = _count(auth_client, url)
        for _ in range(14):
            PizzaFlavorPriceFactory(flavor=PizzaFlavorFactory(pizza=pizza), size=size)
        many, n_many = _count(auth_client, url)
        assert (n_few, n_many) == (1, 15)
        assert many == few
        assert _count(auth_client, "/api/v1/pizza-flavors")[0] <= few

    def test_listas_do_painel(self, auth_client, store):
        cat = CategoryFactory(store=store)
        urls = ["/api/v1/products", "/api/v1/pizzas", "/api/v1/categories", "/api/v1/pizza-sizes"]
        ProductFactory(store=store, category=cat)
        PizzaSizeFactory(pizza=PizzaFactory(store=store))
        few = [_count(auth_client, u)[0] for u in urls]
        for _ in range(10):
            ProductFactory(store=store, category=cat)
            PizzaSizeFactory(pizza=PizzaFactory(store=store))
        assert [_count(auth_client, u)[0] for u in urls] == few
