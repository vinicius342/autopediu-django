import pytest
from rest_framework.test import APIClient

from tests.factories import (
    DeliveryCityFactory,
    DeliveryNeighborhoodFactory,
    StoreFactory,
    UserFactory,
)
from tests.utils import authenticate

MENSAGEM = "Sessão inválida ou expirada. Faça login novamente."

PRIVATE_ROUTES = [
    ("get", "/api/v1/store"),
    ("put", "/api/v1/store"),
    ("put", "/api/v1/store/opening-hours"),
    ("put", "/api/v1/store/scheduled-pauses"),
    ("get", "/api/v1/store/settings"),
    ("put", "/api/v1/store/settings"),
    ("get", "/api/v1/store/delivery-area"),
    ("put", "/api/v1/store/delivery-area"),
]


@pytest.mark.parametrize(("method", "url"), PRIVATE_ROUTES)
def test_sem_token_retorna_401_com_mensagem_exata(api_client, method, url):
    response = getattr(api_client, method)(url, {}, format="json")
    assert response.status_code == 401
    assert response.json() == {"ok": False, "message": MENSAGEM}


@pytest.mark.parametrize(("method", "url"), PRIVATE_ROUTES)
def test_token_invalido_retorna_401(api_client, method, url):
    api_client.credentials(HTTP_AUTHORIZATION="Bearer lixo")
    response = getattr(api_client, method)(url, {}, format="json")
    assert response.status_code == 401
    assert response.json() == {"ok": False, "message": MENSAGEM}


@pytest.mark.parametrize(("method", "url"), PRIVATE_ROUTES)
def test_usuario_sem_loja_recebe_403(db, method, url):
    client = authenticate(APIClient(), UserFactory())
    response = getattr(client, method)(url, {}, format="json")
    assert response.status_code == 403
    assert response.json()["ok"] is False


def test_token_de_uma_loja_so_enxerga_a_propria_loja(auth_client, other_client, store, other_store):
    assert auth_client.get("/api/v1/store").json()["data"]["id"] == str(store.id)
    assert other_client.get("/api/v1/store").json()["data"]["id"] == str(other_store.id)


def test_loja_nunca_vem_do_corpo(auth_client, store, other_store):
    response = auth_client.put(
        "/api/v1/store",
        {"restaurantName": "Nova", "id": str(other_store.id), "store": str(other_store.id)},
        format="json",
    )
    assert response.status_code == 200
    store.refresh_from_db()
    other_store.refresh_from_db()
    assert store.restaurant_name == "Nova"
    assert other_store.restaurant_name != "Nova"


@pytest.mark.urls("tests.urls")
class TestStoreScopedMixin:
    def test_recurso_da_propria_loja(self, auth_client, store):
        city = DeliveryCityFactory(store=store)
        response = auth_client.get(f"/t/cities/{city.pk}")
        assert response.status_code == 200
        assert response.json()["data"]["name"] == city.name

    def test_recurso_de_outra_loja_da_404(self, auth_client, other_store):
        city = DeliveryCityFactory(store=other_store)
        response = auth_client.get(f"/t/cities/{city.pk}")
        assert response.status_code == 404
        assert response.json()["code"] == "NOT_FOUND"

    def test_escrita_em_recurso_de_outra_loja_da_404_e_nao_altera(self, auth_client, other_store):
        city = DeliveryCityFactory(store=other_store, name="Original")
        response = auth_client.patch(f"/t/cities/{city.pk}", {"name": "Hack"}, format="json")
        assert response.status_code == 404
        city.refresh_from_db()
        assert city.name == "Original"

    def test_lista_so_traz_a_propria_loja_com_store_field_aninhado(
        self, auth_client, store, other_store
    ):
        mine = DeliveryNeighborhoodFactory(city=DeliveryCityFactory(store=store))
        DeliveryNeighborhoodFactory(city=DeliveryCityFactory(store=other_store))
        response = auth_client.get("/t/neighborhoods")
        assert [n["id"] for n in response.json()["data"]] == [mine.pk]

    def test_sem_token_401(self, api_client, store):
        city = DeliveryCityFactory(store=store)
        assert api_client.get(f"/t/cities/{city.pk}").status_code == 401

    def test_usuario_sem_loja_403(self, db):
        client = authenticate(APIClient(), UserFactory())
        assert client.get("/t/neighborhoods").status_code == 403


def test_outra_loja_nao_interfere(auth_client, other_client, store, other_store):
    StoreFactory()  # ruido
    other_client.put("/api/v1/store", {"restaurantName": "Outra"}, format="json")
    assert (
        auth_client.get("/api/v1/store").json()["data"]["restaurantName"] == store.restaurant_name
    )
