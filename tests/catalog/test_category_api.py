# ruff: noqa: E501
import pytest

from apps.catalog.models import Category, Product
from tests.factories import CategoryFactory, ProductFactory

URL = "/api/v1/categories"
DAYS = [
    {"day": "monday", "enabled": True, "timeRanges": [{"start": "10:00", "end": "22:00"}]},
    {"day": "sunday", "enabled": False, "timeRanges": []},
]


def data(response):
    return response.json()["data"]


class TestCrud:
    def test_cria_e_lista(self, auth_client, store):
        r = auth_client.post(
            URL,
            {"name": "Lanches", "description": "x", "order": 3, "availableDays": DAYS},
            format="json",
        )
        assert r.status_code == 201
        body = data(r)
        assert body["name"] == "Lanches"
        assert body["order"] == 3
        assert body["available"] is True
        assert body["availableDays"] == DAYS
        assert {"createdAt", "updatedAt"} <= set(body)
        category = Category.objects.get(pk=body["id"])
        assert category.store_id == store.id and category.sort_order == 3
        listed = data(auth_client.get(URL))
        assert [c["id"] for c in listed] == [body["id"]]

    def test_lista_ordenada_por_order(self, auth_client, store):
        CategoryFactory(store=store, name="B", sort_order=2)
        CategoryFactory(store=store, name="A", sort_order=1)
        assert [c["name"] for c in data(auth_client.get(URL))] == ["A", "B"]

    def test_retrieve_patch(self, auth_client, store):
        c = CategoryFactory(store=store)
        r = auth_client.patch(
            f"{URL}/{c.id}", {"name": "Novo", "available": False, "order": 9}, format="json"
        )
        assert r.status_code == 200
        c.refresh_from_db()
        assert (c.name, c.available, c.sort_order) == ("Novo", False, 9)
        assert data(auth_client.get(f"{URL}/{c.id}"))["name"] == "Novo"

    def test_patch_available_days_null_limpa(self, auth_client, store):
        c = CategoryFactory(store=store, available_days=DAYS)
        auth_client.patch(f"{URL}/{c.id}", {"availableDays": None}, format="json")
        c.refresh_from_db()
        assert c.available_days is None

    def test_patch_vazio_e_400(self, auth_client, store):
        c = CategoryFactory(store=store)
        r = auth_client.patch(f"{URL}/{c.id}", {"id": "x", "foo": 1}, format="json")
        assert r.status_code == 400
        assert r.json()["code"] == "VALIDATION_ERROR"

    def test_campos_controlados_pelo_servidor_sao_ignorados(self, auth_client, store, other_store):
        r = auth_client.post(
            URL,
            {"name": "X", "store": str(other_store.id), "storeId": str(other_store.id),
             "id": "00000000-0000-0000-0000-000000000001", "userUid": "z"},
            format="json",
        )  # fmt: skip
        assert r.status_code == 201
        c = Category.objects.get(pk=data(r)["id"])
        assert c.store_id == store.id
        assert str(c.id) != "00000000-0000-0000-0000-000000000001"

    def test_delete_sem_produtos(self, auth_client, store):
        c = CategoryFactory(store=store)
        r = auth_client.delete(f"{URL}/{c.id}")
        assert r.status_code == 200 and r.json() == {"ok": True, "data": True}
        assert not Category.objects.filter(pk=c.pk).exists()


class TestDeleteWithProducts:
    def test_com_produtos_sem_flag_da_409(self, auth_client, store):
        c = CategoryFactory(store=store)
        ProductFactory(store=store, category=c)
        r = auth_client.delete(f"{URL}/{c.id}")
        assert r.status_code == 409
        assert r.json()["code"] == "CATEGORY_HAS_PRODUCTS"
        assert "produtos" in r.json()["message"]
        assert Category.objects.filter(pk=c.pk).exists() and Product.objects.count() == 1

    def test_flag_false_tambem_409(self, auth_client, store):
        c = CategoryFactory(store=store)
        ProductFactory(store=store, category=c)
        assert auth_client.delete(f"{URL}/{c.id}?withProducts=false").status_code == 409

    def test_flag_true_apaga_tudo(self, auth_client, store):
        c = CategoryFactory(store=store)
        other = CategoryFactory(store=store)
        ProductFactory.create_batch(3, store=store, category=c)
        keep = ProductFactory(store=store, category=other)
        assert auth_client.delete(f"{URL}/{c.id}?withProducts=true").status_code == 200
        assert not Category.objects.filter(pk=c.pk).exists()
        assert list(Product.objects.all()) == [keep]

    def test_flag_true_nao_toca_outra_loja(self, auth_client, other_client, other_store, store):
        c = CategoryFactory(store=other_store)
        p = ProductFactory(store=other_store, category=c)
        assert auth_client.delete(f"{URL}/{c.id}?withProducts=true").status_code == 404
        assert Product.objects.filter(pk=p.pk).exists()

    def test_flag_invalida_400(self, auth_client, store):
        c = CategoryFactory(store=store)
        r = auth_client.delete(f"{URL}/{c.id}?withProducts=talvez")
        assert r.status_code == 400
        assert Category.objects.filter(pk=c.pk).exists()

    def test_falha_no_meio_faz_rollback(self, auth_client, store, monkeypatch):
        c = CategoryFactory(store=store)
        ProductFactory(store=store, category=c)

        def boom(self, *a, **k):
            raise RuntimeError("falha")

        monkeypatch.setattr(Category, "delete", boom)
        with pytest.raises(RuntimeError):
            auth_client.delete(f"{URL}/{c.id}?withProducts=true")
        assert Product.objects.filter(category=c).count() == 1


class TestAvailableDays:
    @pytest.mark.parametrize(
        "days",
        [
            "segunda",
            {"day": "monday"},
            [{"day": "funday", "enabled": True}],
            [{"day": "monday", "enabled": "true"}],
            [{"day": "monday"}],
            [{"day": "monday", "enabled": True}, {"day": "monday", "enabled": False}],
            [{"day": "monday", "enabled": True, "timeRanges": [{"start": "25:00", "end": "10:00"}]}],
            [{"day": "monday", "enabled": True, "timeRanges": [{"start": "9:00", "end": "10:00"}]}],
            [{"day": "monday", "enabled": True, "timeRanges": [{"start": "10:00"}]}],
            [{"day": "monday", "enabled": True, "timeRanges": [{"start": 1, "end": 2}]}],
            [{"day": "monday", "enabled": True, "timeRanges": "x"}],
            [{"day": "monday", "enabled": True, "timeRanges": [{"start": "00:00", "end": "01:00"}] * 25}],
            [{"day": d, "enabled": True} for d in "abcdefgh"],
            ["monday"],
            [None],
        ],
    )  # fmt: skip
    def test_invalidos(self, auth_client, days):
        r = auth_client.post(URL, {"name": "X", "availableDays": days}, format="json")
        assert r.status_code == 400
        assert r.json()["code"] == "VALIDATION_ERROR"
        assert Category.objects.count() == 0

    def test_ranges_ausentes_viram_lista_vazia(self, auth_client):
        r = auth_client.post(
            URL,
            {"name": "X", "availableDays": [{"day": "friday", "enabled": True}]},
            format="json",
        )
        assert data(r)["availableDays"] == [{"day": "friday", "enabled": True, "timeRanges": []}]

    def test_faixa_atravessando_meia_noite_e_aceita(self, auth_client):
        days = [
            {"day": "friday", "enabled": True, "timeRanges": [{"start": "22:00", "end": "02:00"}]}
        ]
        assert (
            auth_client.post(URL, {"name": "X", "availableDays": days}, format="json").status_code
            == 201
        )


class TestValidacao:
    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"name": ""},
            {"name": "   "},
            {"name": None},
            {"name": 5},
            {"name": "x" * 121},
            {"name": "a\x00b"},
            {"name": ["a"]},
            {"name": "X", "available": "true"},
            {"name": "X", "available": 1},
            {"name": "X", "available": None},
            {"name": "X", "order": "3"},
            {"name": "X", "order": 3.5},
            {"name": "X", "order": True},
            {"name": "X", "order": -1},
            {"name": "X", "order": 10**20},
            {"name": "X", "description": "d" * 2001},
            {"name": "X", "description": {"a": 1}},
        ],
    )
    def test_400(self, auth_client, payload):
        r = auth_client.post(URL, payload, format="json")
        assert r.status_code == 400
        assert r.json()["code"] == "VALIDATION_ERROR"
        assert Category.objects.count() == 0
