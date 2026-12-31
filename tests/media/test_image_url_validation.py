"""logoUrl/imageUrl: https e, com o bucket configurado, so sob o prefixo publico da loja.
Valor atual ou ja usado pela loja (dado legado, ex.: Firebase) continua aceito."""

import pytest

from tests.factories import CategoryFactory, ProductFactory

BASE = "https://img.example.com"
LEGACY = "https://firebasestorage.googleapis.com/v0/b/x/o/p.jpg"


@pytest.fixture
def bucket(settings):
    settings.MEDIA_PUBLIC_BASE_URL = BASE
    return settings


def own(store, name="a.webp"):
    return f"{BASE}/stores/{store.pk}/product/{name}"


def create_product(client, store, image_url):
    category = CategoryFactory(store=store)
    return client.post(
        "/api/v1/products",
        {"name": "X", "price": 100, "categoryId": str(category.pk), "imageUrl": image_url},
        format="json",
    )


def test_aceita_imagem_sob_o_prefixo_da_loja_e_vazio(bucket, auth_client, store):
    assert create_product(auth_client, store, own(store)).status_code == 201
    assert create_product(auth_client, store, "").status_code == 201


@pytest.mark.parametrize(
    "url",
    [
        "http://img.example.com/stores/x/a.webp",
        "https://outro.example.com/a.webp",
        f"{BASE}/stores/00000000-0000-0000-0000-000000000000/product/a.webp",
    ],
)
def test_recusa_http_outro_dominio_ou_prefixo_de_outra_loja(bucket, auth_client, store, url):
    response = create_product(auth_client, store, url)
    assert response.status_code == 400
    assert "imageUrl" in response.json()["errors"]


def test_recusa_prefixo_de_outra_loja(bucket, auth_client, store, other_store):
    assert create_product(auth_client, store, own(other_store)).status_code == 400


def test_sem_bucket_configurado_aceita_qualquer_https(settings, auth_client, store):
    settings.MEDIA_PUBLIC_BASE_URL = ""
    assert create_product(auth_client, store, "https://cdn.example.com/a.jpg").status_code == 201
    assert create_product(auth_client, store, "http://cdn.example.com/a.jpg").status_code == 400


def test_valor_legado_atual_pode_ser_reenviado_e_reaproveitado(bucket, auth_client, store):
    legacy = ProductFactory(store=store, image_url=LEGACY)
    # PATCH com o mesmo valor (o front reenvia o produto inteiro)
    response = auth_client.patch(
        f"/api/v1/products/{legacy.pk}", {"name": "Novo", "imageUrl": LEGACY}, format="json"
    )
    assert response.status_code == 200, response.json()
    # duplicar o produto copia a URL legada da propria loja
    assert create_product(auth_client, store, LEGACY).status_code == 201


def test_url_legada_de_outra_loja_nao_e_aceita(bucket, auth_client, store, other_store):
    ProductFactory(store=other_store, image_url=LEGACY)
    assert create_product(auth_client, store, LEGACY).status_code == 400


def test_pizza_e_sabor_tambem_validam(bucket, auth_client, store):
    bad = {"name": "Pizzas", "imageUrl": "https://outro.example.com/p.jpg"}
    assert auth_client.post("/api/v1/pizzas", bad, format="json").status_code == 400
    pizza = auth_client.post(
        "/api/v1/pizzas", {"name": "Pizzas", "imageUrl": own(store, "p.webp")}, format="json"
    )
    assert pizza.status_code == 201
    pizza_id = pizza.json()["data"]["id"]
    flavor = {"name": "Calabresa", "imageUrl": "http://x.example.com/f.jpg"}
    response = auth_client.post(f"/api/v1/pizzas/{pizza_id}/flavors", flavor, format="json")
    assert response.status_code == 400


def test_logo_da_loja(bucket, auth_client, store):
    body = {"restaurantName": "Loja"}
    ok = auth_client.put(
        "/api/v1/store", {**body, "logoUrl": own(store, "logo.png")}, format="json"
    )
    assert ok.status_code == 200, ok.json()
    bad = auth_client.put(
        "/api/v1/store", {**body, "logoUrl": "https://outro.example.com/l.png"}, format="json"
    )
    assert bad.status_code == 400
    assert "logoUrl" in bad.json()["errors"]


def test_logo_legado_atual_continua_aceito(bucket, auth_client, store):
    store.logo_url = LEGACY
    store.save(update_fields=["logo_url"])
    response = auth_client.put(
        "/api/v1/store", {"restaurantName": "Loja", "logoUrl": LEGACY}, format="json"
    )
    assert response.status_code == 200
