import pytest

from apps.catalog.models import Product
from tests.factories import CategoryFactory, ProductFactory

URL = "/api/v1/products"


def data(response):
    return response.json()["data"]


@pytest.fixture
def category(store):
    return CategoryFactory(store=store)


class TestCrud:
    def test_cria(self, auth_client, store, category):
        r = auth_client.post(
            URL,
            {"name": "X-Burger", "price": 2590, "categoryId": str(category.id),
             "imageUrl": "https://cdn.example.com/a.png", "description": "d"},
            format="json",
        )  # fmt: skip
        assert r.status_code == 201
        body = data(r)
        assert body["price"] == 2590 and body["categoryId"] == str(category.id)
        assert body["available"] is True
        assert body["imageUrl"] == "https://cdn.example.com/a.png"
        assert Product.objects.get(pk=body["id"]).store_id == store.id

    def test_lista_so_da_loja(self, auth_client, store, other_store, category):
        mine = ProductFactory(store=store, category=category)
        ProductFactory(store=other_store)
        assert [p["id"] for p in data(auth_client.get(URL))] == [str(mine.id)]

    def test_patch_e_troca_de_categoria(self, auth_client, store, category):
        p = ProductFactory(store=store, category=category)
        new_cat = CategoryFactory(store=store)
        r = auth_client.patch(
            f"{URL}/{p.id}",
            {"price": 0, "available": False, "categoryId": str(new_cat.id)},
            format="json",
        )
        assert r.status_code == 200
        p.refresh_from_db()
        assert (p.price_cents, p.available, p.category_id) == (0, False, new_cat.id)

    def test_patch_parcial_nao_mexe_no_resto(self, auth_client, store, category):
        p = ProductFactory(store=store, category=category, price_cents=500)
        auth_client.patch(f"{URL}/{p.id}", {"name": "Novo"}, format="json")
        p.refresh_from_db()
        assert (p.name, p.price_cents, p.category_id) == ("Novo", 500, category.id)

    def test_delete(self, auth_client, store, category):
        p = ProductFactory(store=store, category=category)
        r = auth_client.delete(f"{URL}/{p.id}")
        assert r.status_code == 200 and r.json() == {"ok": True, "data": True}
        assert not Product.objects.filter(pk=p.pk).exists()


class TestValidacao:
    @pytest.mark.parametrize(
        "extra",
        [
            {"price": -1},
            {"price": 10.5},
            {"price": 10.0},
            {"price": "10"},
            {"price": "abc"},
            {"price": None},
            {"price": True},
            {"price": [1]},
            {"price": {"a": 1}},
            {"price": 10**12},
            {"available": "true"},
            {"available": 0},
            {"available": None},
            {"imageUrl": "javascript:alert(1)"},
            {"imageUrl": "data:text/html;base64,AAAA"},
            {"imageUrl": "file:///etc/passwd"},
            {"imageUrl": "ftp://x.com/a.png"},
            {"imageUrl": "nao e url"},
            {"imageUrl": "https://x.com/" + "a" * 500},
            {"imageUrl": 5},
            {"categoryId": "nao-uuid"},
            {"categoryId": None},
            {"categoryId": 5},
            {"categoryId": "00000000-0000-0000-0000-000000000000"},
            {"name": ""},
            {"name": "a\x00"},
        ],
    )
    def test_post_invalido_400(self, auth_client, category, extra):
        body = {"name": "P", "price": 100, "categoryId": str(category.id), **extra}
        r = auth_client.post(URL, body, format="json")
        assert r.status_code == 400, r.content
        assert r.json()["code"] == "VALIDATION_ERROR"
        assert Product.objects.count() == 0

    def test_obrigatorios(self, auth_client):
        r = auth_client.post(URL, {}, format="json")
        assert r.status_code == 400
        assert set(r.json()["errors"]) == {"name", "price", "category_id"} or set(
            r.json()["errors"]
        ) == {"name", "price", "categoryId"}

    def test_patch_invalido_nao_altera(self, auth_client, store, category):
        p = ProductFactory(store=store, category=category, price_cents=500)
        assert auth_client.patch(f"{URL}/{p.id}", {"price": -5}, format="json").status_code == 400
        p.refresh_from_db()
        assert p.price_cents == 500

    def test_imagem_vazia_e_aceita(self, auth_client, category):
        r = auth_client.post(
            URL,
            {"name": "P", "price": 1, "categoryId": str(category.id), "imageUrl": ""},
            format="json",
        )
        assert r.status_code == 201


def test_preco_infinito_json_cru_e_400(auth_client, category):
    body = f'{{"name": "P", "price": 1e400, "categoryId": "{category.id}"}}'
    r = auth_client.post(URL, body, content_type="application/json")
    assert r.status_code == 400
    assert Product.objects.count() == 0


class TestIsolamento:
    def test_categoria_de_outra_loja_no_post_e_400(self, auth_client, other_store):
        foreign = CategoryFactory(store=other_store)
        r = auth_client.post(
            URL, {"name": "P", "price": 1, "categoryId": str(foreign.id)}, format="json"
        )
        assert r.status_code == 400 and r.json()["code"] == "VALIDATION_ERROR"
        assert Product.objects.count() == 0

    def test_categoria_de_outra_loja_no_patch_e_400(
        self, auth_client, store, category, other_store
    ):
        p = ProductFactory(store=store, category=category)
        foreign = CategoryFactory(store=other_store)
        r = auth_client.patch(f"{URL}/{p.id}", {"categoryId": str(foreign.id)}, format="json")
        assert r.status_code == 400
        p.refresh_from_db()
        assert p.category_id == category.id

    def test_produto_de_outra_loja_404_em_get_patch_delete(self, auth_client, other_store):
        foreign = ProductFactory(store=other_store)
        url = f"{URL}/{foreign.id}"
        assert auth_client.get(url).status_code == 404
        assert auth_client.patch(url, {"name": "hack"}, format="json").status_code == 404
        assert auth_client.delete(url).status_code == 404
        foreign.refresh_from_db()
        assert foreign.name != "hack"

    def test_corpo_nao_move_loja(self, auth_client, store, category, other_store):
        r = auth_client.post(
            URL,
            {
                "name": "P",
                "price": 1,
                "categoryId": str(category.id),
                "storeId": str(other_store.id),
            },
            format="json",
        )
        assert Product.objects.get(pk=data(r)["id"]).store_id == store.id
