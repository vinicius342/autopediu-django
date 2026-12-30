from django.urls import reverse

from apps.stores.models import Store
from tests.factories import StoreFactory, UserFactory


def _add(client, owner, name):
    return client.post(
        reverse("admin:stores_store_add"),
        {"owner": owner.pk, "restaurant_name": name, "logo_url": "", "description": "",
         "phone": "", "address": ""},
    )  # fmt: skip


def test_criar_loja_pelo_admin_gera_slug(client, django_user_model):
    admin = django_user_model.objects.create_superuser("admin@example.com", "senha-forte-123")
    client.force_login(admin)
    owner = UserFactory()
    response = _add(client, owner, "Pizzaria do Zé")
    assert response.status_code == 302, response.content.decode()[:500]
    assert Store.objects.get(owner=owner).public_slug == "pizzaria-do-ze"


def test_admin_nao_colide_slugs_iguais(client, django_user_model):
    admin = django_user_model.objects.create_superuser("admin@example.com", "senha-forte-123")
    client.force_login(admin)
    StoreFactory(public_slug="pizzaria")
    owner = UserFactory()
    assert _add(client, owner, "Pizzaria").status_code == 302
    slug = Store.objects.get(owner=owner).public_slug
    assert slug.startswith("pizzaria-") and len(slug) == len("pizzaria-") + 6


def test_slug_e_somente_leitura_ao_editar(client, django_user_model):
    admin = django_user_model.objects.create_superuser("admin@example.com", "senha-forte-123")
    client.force_login(admin)
    store = StoreFactory(public_slug="original")
    response = client.post(
        reverse("admin:stores_store_change", args=[store.pk]),
        {"owner": store.owner_id, "restaurant_name": "Novo", "public_slug": "hack",
         "logo_url": "", "description": "", "phone": "", "address": ""},
    )  # fmt: skip
    assert response.status_code == 302
    store.refresh_from_db()
    assert (store.restaurant_name, store.public_slug) == ("Novo", "original")
