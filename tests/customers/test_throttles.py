"""Throttles reais das rotas publicas de cliente (sem `relaxed_throttles`)."""

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from tests.customers.conftest import CUSTOMERS
from tests.factories import CustomerFactory

LOOKUP = CUSTOMERS + "/lookup"


def post(client, store, path, body, ip="10.0.0.1"):
    return client.post(path.format(store.pk), body, format="json", HTTP_X_FORWARDED_FOR=ip)


def test_lookup_20_por_minuto_por_ip(store):
    client = APIClient()
    for i in range(20):
        assert post(client, store, LOOKUP, {"phoneNumber": f"1199999{i:04d}"}).status_code == 200, i
    blocked = post(client, store, LOOKUP, {"phoneNumber": "11999990099"})
    assert blocked.status_code == 429
    body = blocked.json()
    assert body["code"] == "RATE_LIMITED" and body["retryAfter"] >= 1
    assert int(blocked["Retry-After"]) >= 1
    # outro IP segue livre
    assert (
        post(client, store, LOOKUP, {"phoneNumber": "11999990099"}, ip="10.0.0.2").status_code
        == 200
    )


def test_lookup_10_por_minuto_por_telefone_mesmo_com_ips_diferentes(store):
    client = APIClient()
    CustomerFactory(store=store, phone_number="11999990001")
    for i in range(10):
        # mascaras diferentes, mesmo telefone
        phone = "(11) 99999-0001" if i % 2 else "11999990001"
        assert (
            post(client, store, LOOKUP, {"phoneNumber": phone}, ip=f"10.0.1.{i}").status_code == 200
        ), i
    blocked = post(client, store, LOOKUP, {"phoneNumber": "11999990001"}, ip="10.0.9.9")
    assert blocked.status_code == 429
    # outro telefone, mesmo IP novo: livre
    assert (
        post(client, store, LOOKUP, {"phoneNumber": "11999990002"}, ip="10.0.9.9").status_code
        == 200
    )


def test_cota_por_telefone_e_por_loja(store, other_store):
    client = APIClient()
    for i in range(10):
        post(client, store, LOOKUP, {"phoneNumber": "11999990001"}, ip=f"10.0.2.{i}")
    assert (
        post(client, store, LOOKUP, {"phoneNumber": "11999990001"}, ip="10.0.2.99").status_code
        == 429
    )
    assert (
        post(
            client, other_store, LOOKUP, {"phoneNumber": "11999990001"}, ip="10.0.2.99"
        ).status_code
        == 200
    )


def test_chave_do_throttle_nao_guarda_telefone_em_claro(store):
    post(APIClient(), store, LOOKUP, {"phoneNumber": "11999990001"})
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT cache_key FROM django_cache_table")
        keys = " ".join(row[0] for row in cursor.fetchall())
    assert keys and "11999990001" not in keys


def test_lookup_com_telefone_ausente_ou_lixo_conta_so_o_ip(store):
    client = APIClient()
    for _ in range(20):
        assert post(client, store, LOOKUP, {}).status_code == 400
    assert post(client, store, LOOKUP, {}).status_code == 429


def test_escrita_de_cliente_e_endereco_10_por_minuto_por_ip_compartilhado(store):
    client = APIClient()
    base = CUSTOMERS
    for i in range(5):
        assert post(client, store, base, {"phoneNumber": f"1197776{i:04d}"}).status_code == 201, i
    customer = CustomerFactory(store=store)
    address = {"street": "Rua", "number": "1", "district": "Centro", "city": "SP"}
    path = f"{CUSTOMERS}/{customer.pk}/addresses"
    for i in range(5):
        assert post(client, store, path, address).status_code == 201, i
    assert post(client, store, base, {"phoneNumber": "11977770000"}).status_code == 429
    assert post(client, store, path, address).status_code == 429
    # leitura nao consome a cota de escrita
    assert client.get(path.format(store.pk), HTTP_X_FORWARDED_FOR="10.0.0.1").status_code == 200


def test_leituras_de_enderecos_usam_a_cota_anonima_geral(store):
    client = APIClient()
    customer = CustomerFactory(store=store)
    path = f"{CUSTOMERS.format(store.pk)}/{customer.pk}/addresses"
    for _ in range(120):
        assert client.get(path, HTTP_X_FORWARDED_FOR="10.0.5.5").status_code == 200
    assert client.get(path, HTTP_X_FORWARDED_FOR="10.0.5.5").status_code == 429


@pytest.fixture(autouse=True)
def _clean(db):
    cache.clear()


# --- B1: criar/editar cliente nao contornam a cota por telefone do lookup ------------------------


def test_post_customers_divide_a_cota_do_telefone_com_o_lookup(store):
    client = APIClient()
    cache.clear()
    for i in range(10):
        response = post(
            client, store, CUSTOMERS, {"name": "N", "phoneNumber": "11999990001"}, f"10.5.0.{i}"
        )
        assert response.status_code in (200, 201), i
    blocked = post(
        client, store, CUSTOMERS, {"name": "N", "phoneNumber": "11999990001"}, "10.5.9.9"
    )
    assert blocked.status_code == 429
    # o lookup do mesmo telefone tambem ja esta barrado (cota compartilhada), outro telefone nao
    assert (
        post(client, store, LOOKUP, {"phoneNumber": "(11) 99999-0001"}, "10.5.9.8").status_code
        == 429
    )
    assert (
        post(client, store, LOOKUP, {"phoneNumber": "11999990002"}, "10.5.9.8").status_code == 200
    )


def test_enumeracao_por_post_nao_cria_clientes_alem_da_cota(store):
    from apps.customers.models import Customer

    client = APIClient()
    cache.clear()
    for i in range(30):
        post(client, store, CUSTOMERS, {"name": "N", "phoneNumber": "11999990001"}, f"10.6.0.{i}")
    assert Customer.objects.filter(store=store).count() == 1


def test_patch_conta_na_cota_do_telefone_novo(store):
    client = APIClient()
    cache.clear()
    owner = CustomerFactory(store=store, phone_number="11999990001")
    mine = CustomerFactory(store=store, phone_number="11999990009")
    url = CUSTOMERS.format(store.pk) + f"/{mine.pk}"
    for i in range(10):
        response = client.patch(
            url, {"phoneNumber": "11999990001"}, format="json", HTTP_X_FORWARDED_FOR=f"10.7.0.{i}"
        )
        assert response.status_code == 409, i
        assert response.json()["code"] == "CUSTOMER_PHONE_IN_USE"
    blocked = client.patch(
        url, {"phoneNumber": "11999990001"}, format="json", HTTP_X_FORWARDED_FOR="10.7.9.9"
    )
    assert blocked.status_code == 429
    mine.refresh_from_db()
    owner.refresh_from_db()
    assert mine.phone_number == "11999990009"
    # editar so o nome (sem telefone) nao consome a cota por telefone
    ok = client.patch(url, {"name": "Novo"}, format="json", HTTP_X_FORWARDED_FOR="10.7.9.9")
    assert ok.status_code == 200
