import uuid

import pytest
from rest_framework.throttling import AnonRateThrottle

from tests.factories import (
    CategoryFactory,
    PizzaFactory,
    PizzaFlavorFactory,
    PizzaFlavorPriceFactory,
    PizzaSizeFactory,
    ProductFactory,
    StoreFactory,
)

BASE = "/api/v1/public/stores/{}"


def data(response):
    return response.json()["data"]


@pytest.fixture
def world(store):
    category = CategoryFactory(store=store, available_days=[{"day": "monday", "enabled": True}])
    product = ProductFactory(store=store, category=category)
    off = ProductFactory(store=store, category=category, available=False)
    pizza = PizzaFactory(store=store)
    size = PizzaSizeFactory(pizza=pizza)
    flavor = PizzaFlavorFactory(pizza=pizza)
    PizzaFlavorPriceFactory(flavor=flavor, size=size, price_cents=1234)
    return {"category": category, "product": product, "off": off, "pizza": pizza,
            "size": size, "flavor": flavor}  # fmt: skip


class TestPublico:
    def test_sem_token(self, api_client, store, world):
        for suffix in ("categories", "products", "pizzas"):
            r = api_client.get(f"{BASE.format(store.id)}/{suffix}")
            assert r.status_code == 200, suffix

    def test_categorias(self, api_client, store, world):
        body = data(api_client.get(f"{BASE.format(store.id)}/categories"))
        assert len(body) == 1
        assert set(body[0]) == {"id", "name", "description", "order", "available", "availableDays"}
        assert body[0]["availableDays"][0]["day"] == "monday"

    def test_produtos_incluem_indisponiveis_com_flag(self, api_client, store, world):
        body = data(api_client.get(f"{BASE.format(store.id)}/products"))
        assert {p["id"]: p["available"] for p in body} == {
            str(world["product"].id): True,
            str(world["off"].id): False,
        }
        assert set(body[0]) == {
            "id", "name", "description", "price", "available", "imageUrl", "categoryId",
        }  # fmt: skip

    def test_pizzas_tamanhos_sabores(self, api_client, store, world):
        pizza = world["pizza"]
        base = BASE.format(store.id)
        pizzas = data(api_client.get(f"{base}/pizzas"))
        assert set(pizzas[0]) == {"id", "name", "description", "order", "available", "imageUrl"}
        sizes = data(api_client.get(f"{base}/pizzas/{pizza.id}/sizes"))
        assert sizes[0]["price"] == 4000 and sizes[0]["availableFlavorQuantities"] == [1]
        assert set(sizes[0]) == {
            "id", "pizzaId", "name", "slices", "availableFlavorQuantities", "price", "available",
        }  # fmt: skip
        flavors = data(api_client.get(f"{base}/pizzas/{pizza.id}/flavors"))
        assert flavors[0]["pricesBySizeId"] == {str(world["size"].id): 1234}

    def test_nao_vaza_campos_internos(self, api_client, store, world):
        for suffix in ("categories", "products", "pizzas"):
            text = api_client.get(f"{BASE.format(store.id)}/{suffix}").content.decode()
            for forbidden in ("storeId", "createdAt", "updatedAt", store.owner.email):
                assert forbidden not in text

    def test_so_itens_da_loja(self, api_client, store, other_store, world):
        ProductFactory(store=other_store)
        assert len(data(api_client.get(f"{BASE.format(store.id)}/products"))) == 2
        assert len(data(api_client.get(f"{BASE.format(other_store.id)}/products"))) == 1

    def test_token_de_outra_loja_e_ignorado(self, other_client, store, world):
        r = other_client.get(f"{BASE.format(store.id)}/products")
        assert r.status_code == 200 and len(data(r)) == 2

    def test_token_invalido_nao_quebra(self, api_client, store, world):
        api_client.credentials(HTTP_AUTHORIZATION="Bearer lixo")
        assert api_client.get(f"{BASE.format(store.id)}/products").status_code == 200

    @pytest.mark.parametrize("suffix", ["categories", "products", "pizzas"])
    def test_loja_inexistente_404(self, api_client, suffix):
        assert api_client.get(f"{BASE.format(uuid.uuid4())}/{suffix}").status_code == 404

    def test_pizza_inexistente_ou_de_outra_loja_404(self, api_client, store, other_store):
        foreign = PizzaFactory(store=other_store)
        for pid in (uuid.uuid4(), foreign.id):
            for leaf in ("sizes", "flavors"):
                r = api_client.get(f"{BASE.format(store.id)}/pizzas/{pid}/{leaf}")
                assert r.status_code == 404

    def test_loja_nao_uuid_404(self, api_client):
        assert api_client.get("/api/v1/public/stores/abc/products").status_code == 404

    def test_somente_leitura(self, api_client, store):
        url = f"{BASE.format(store.id)}/products"
        for method in ("post", "put", "patch", "delete"):
            assert getattr(api_client, method)(url, {}, format="json").status_code == 405

    def test_throttle_anonimo(self, api_client, store, monkeypatch):
        monkeypatch.setattr(AnonRateThrottle, "get_rate", lambda self: "2/min")
        url = f"{BASE.format(store.id)}/categories"
        codes = [api_client.get(url).status_code for _ in range(3)]
        assert codes == [200, 200, 429]

    def test_n_mais_1(self, api_client, store, world):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        pizza = world["pizza"]
        url = f"{BASE.format(store.id)}/pizzas/{pizza.id}/flavors"

        def count():
            with CaptureQueriesContext(connection) as ctx:
                response = api_client.get(url)
            return len(ctx), len(data(response))

        few, n_few = count()
        for _ in range(10):
            PizzaFlavorPriceFactory(
                flavor=PizzaFlavorFactory(pizza=pizza), size=world["size"], price_cents=5
            )
        many, n_many = count()
        assert (n_few, n_many) == (1, 11) and many == few


def test_outra_loja_nao_aparece_mesmo_com_id_conhecido(api_client):
    a, b = StoreFactory(), StoreFactory()
    pizza_b = PizzaFactory(store=b)
    r = api_client.get(f"{BASE.format(a.id)}/pizzas/{pizza_b.id}/sizes")
    assert r.status_code == 404
