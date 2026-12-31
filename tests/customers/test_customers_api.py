"""Cliente final por loja (D5): lookup, criacao (find-or-create), PATCH e isolamento."""

import pytest

from apps.customers.models import Customer
from tests.customers.conftest import CUSTOMERS, create, lookup
from tests.factories import CustomerFactory, StoreFactory
from tests.utils import run_concurrently


def detail(store, customer):
    return f"{CUSTOMERS.format(store.pk)}/{customer.pk}"


# --- lookup ---------------------------------------------------------------------------------------


def test_lookup_acha_o_cliente_com_ou_sem_mascara_e_devolve_so_o_minimo(client, store):
    customer = CustomerFactory(store=store, name="Cliente 1", phone_number="11999990001")
    for query in ("11999990001", "(11) 99999-0001", " 11 99999 0001 "):
        response = lookup(client, store, query)
        assert response.status_code == 200
        assert response.json() == {
            "ok": True,
            "data": {"id": str(customer.pk), "name": "Cliente 1", "phoneNumber": "11999990001"},
        }


@pytest.mark.parametrize("phone", ["(11) 99", "123", "1" * 14, "abc", "1" * 41, "9" * 1000])
def test_lookup_com_telefone_incompleto_ou_invalido_devolve_null_sem_erro(client, store, phone):
    CustomerFactory(store=store, phone_number="11999990001")
    response = lookup(client, store, phone)
    assert response.status_code == 200
    assert response.json() == {"ok": True, "data": None}


def test_lookup_com_telefone_vazio_e_erro_de_validacao(client, store):
    assert lookup(client, store, "").status_code == 400


@pytest.mark.parametrize("phone", [{"a": 1}, 11999990001, None, ["11999990001"], True])
def test_lookup_com_telefone_nao_string_400(client, store, phone):
    response = lookup(client, store, phone)
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_lookup_sem_telefone_400(client, store):
    assert client.post(CUSTOMERS.format(store.pk) + "/lookup", {}, format="json").status_code == 400


def test_lookup_nao_acha_cliente_de_outra_loja(client, store, other_store):
    CustomerFactory(store=other_store, phone_number="11999990001")
    assert lookup(client, store, "11999990001").json()["data"] is None


def test_lookup_em_loja_inexistente_404(client, store):
    store.delete()
    assert lookup(client, store, "11999990001").status_code == 404


def test_lookup_so_aceita_post(client, store):
    assert client.get(CUSTOMERS.format(store.pk) + "/lookup").status_code in (404, 405)


# --- create ---------------------------------------------------------------------------------------


def test_create_grava_so_nome_e_telefone_normalizado_ignorando_extras(client, store):
    response = create(
        client,
        store,
        name="  Ana  ",
        phoneNumber="(11) 98888-7777",
        role="admin",
        id="x",
        storeId="y",
    )
    assert response.status_code == 201, response.content
    data = response.json()["data"]
    assert set(data) == {"id", "name", "phoneNumber"}
    assert data["name"] == "Ana" and data["phoneNumber"] == "11988887777"
    customer = Customer.objects.get()
    assert customer.store_id == store.pk and str(customer.pk) == data["id"] != "x"


def test_create_aceita_telefone_com_55_e_13_digitos(client, store):
    assert (
        create(client, store, phoneNumber="5511999990009").json()["data"]["phoneNumber"]
        == "5511999990009"
    )


def test_create_sem_nome_ou_com_nome_em_branco_grava_null(client, store):
    assert create(client, store, phoneNumber="11999990001").json()["data"]["name"] is None
    assert (
        create(client, store, phoneNumber="11999990002", name="   ").json()["data"]["name"] is None
    )
    assert (
        create(client, store, phoneNumber="11999990003", name=None).json()["data"]["name"] is None
    )


@pytest.mark.parametrize(
    "phone",
    [
        "123",
        "(11) 9999-000",
        "1" * 14,
        "abcdefghijk",
        11999990001,
        None,
        {"toString": 1},
        ["1"],
        "",
        "x" * 41,
    ],
)
def test_create_com_telefone_invalido_400(client, store, phone):
    response = create(client, store, name="x", phoneNumber=phone)
    assert response.status_code == 400, response.content
    assert Customer.objects.count() == 0


def test_create_sem_telefone_400(client, store):
    assert create(client, store, name="x").status_code == 400


@pytest.mark.parametrize("name", ["x" * 121, 5, {"a": 1}, ["x"], True])
def test_create_com_nome_invalido_400(client, store, name):
    assert create(client, store, name=name, phoneNumber="11999990009").status_code == 400


def test_create_nome_no_limite_de_120(client, store):
    assert create(client, store, name="x" * 120, phoneNumber="11999990009").status_code == 201


def test_create_com_telefone_ja_existente_devolve_o_existente_sem_alterar(client, store):
    first = create(client, store, name="Original", phoneNumber="11999990001")
    again = create(client, store, name="Outro nome", phoneNumber="(11) 99999-0001")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["data"] == first.json()["data"]
    assert Customer.objects.count() == 1


def test_mesmo_telefone_em_lojas_diferentes_sao_clientes_diferentes(client, store, other_store):
    a = create(client, store, name="Na A", phoneNumber="11999990001")
    b = create(client, other_store, name="Na B", phoneNumber="11999990001")
    assert (a.status_code, b.status_code) == (201, 201)
    assert a.json()["data"]["id"] != b.json()["data"]["id"]
    assert lookup(client, store, "11999990001").json()["data"]["name"] == "Na A"
    assert lookup(client, other_store, "11999990001").json()["data"]["name"] == "Na B"


def test_create_em_loja_inexistente_404(client, store):
    store.delete()
    assert create(client, store, phoneNumber="11999990001").status_code == 404


def test_rotas_removidas_do_legado_nao_existem(client, store):
    customer = CustomerFactory(store=store)
    assert client.get(CUSTOMERS.format(store.pk)).status_code == 405  # getAll
    assert client.get(detail(store, customer)).status_code == 405  # getById
    assert client.delete(detail(store, customer)).status_code == 405  # delete
    assert Customer.objects.filter(pk=customer.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_criacao_simultanea_do_mesmo_telefone_gera_um_cliente(relaxed_throttles):
    from rest_framework.test import APIClient

    store = StoreFactory()
    responses = run_concurrently(
        lambda _: create(APIClient(), store, name="Corrida", phoneNumber="11999990001"), 8
    )
    codes = sorted(r.status_code for r in responses)
    assert codes == [200] * 7 + [201], codes
    assert len({r.json()["data"]["id"] for r in responses}) == 1
    assert Customer.objects.count() == 1


# --- PATCH ----------------------------------------------------------------------------------------


def test_patch_atualiza_nome_e_telefone_normalizado_ignorando_campos_do_servidor(client, store):
    customer = CustomerFactory(store=store, name="Antes", phone_number="11999990001")
    response = client.patch(
        detail(store, customer),
        {
            "name": "Renomeado",
            "phoneNumber": "(21) 97777-6666",
            "id": "x",
            "createdAt": "2000",
            "storeId": "y",
        },
        format="json",
    )
    assert response.status_code == 200, response.content
    customer.refresh_from_db()
    assert (customer.name, customer.phone_number) == ("Renomeado", "21977776666")
    assert str(customer.pk) != "x"


def test_patch_so_nome_ou_so_telefone(client, store):
    customer = CustomerFactory(store=store, name="N", phone_number="11999990001")
    assert client.patch(detail(store, customer), {"name": "M"}, format="json").status_code == 200
    assert (
        client.patch(
            detail(store, customer), {"phoneNumber": "11999990002"}, format="json"
        ).status_code
        == 200
    )
    customer.refresh_from_db()
    assert (customer.name, customer.phone_number) == ("M", "11999990002")


def test_patch_com_nome_em_branco_e_ignorado(client, store):
    customer = CustomerFactory(store=store, name="Nome")
    assert (
        client.patch(
            detail(store, customer), {"name": "  ", "phoneNumber": "11999990002"}, format="json"
        ).status_code
        == 200
    )
    customer.refresh_from_db()
    assert customer.name == "Nome"
    assert (
        client.patch(detail(store, customer), {"name": ""}, format="json").status_code == 400
    )  # nada a atualizar


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"foo": 1},
        {"phoneNumber": "12"},
        {"phoneNumber": 5},
        {"name": 5},
        {"name": "x" * 121},
        {"phoneNumber": None},
    ],
)
def test_patch_invalido_400_e_nada_muda(client, store, body):
    customer = CustomerFactory(store=store, name="N", phone_number="11999990001")
    assert client.patch(detail(store, customer), body, format="json").status_code == 400
    customer.refresh_from_db()
    assert (customer.name, customer.phone_number) == ("N", "11999990001")


def test_patch_para_telefone_de_outro_cliente_da_loja_409(client, store):
    CustomerFactory(store=store, phone_number="11999990001")
    mine = CustomerFactory(store=store, phone_number="11999990002")
    response = client.patch(detail(store, mine), {"phoneNumber": "11999990001"}, format="json")
    assert response.status_code == 409
    assert response.json()["code"] == "CUSTOMER_PHONE_IN_USE"
    mine.refresh_from_db()
    assert mine.phone_number == "11999990002"


def test_patch_para_o_proprio_telefone_ou_telefone_de_outra_loja_ok(client, store, other_store):
    CustomerFactory(store=other_store, phone_number="11999990001")
    mine = CustomerFactory(store=store, phone_number="11999990002")
    assert (
        client.patch(detail(store, mine), {"phoneNumber": "11999990002"}, format="json").status_code
        == 200
    )
    assert (
        client.patch(detail(store, mine), {"phoneNumber": "11999990001"}, format="json").status_code
        == 200
    )


def test_patch_de_cliente_de_outra_loja_ou_inexistente_404(client, store, other_store):
    theirs = CustomerFactory(store=other_store, name="Deles")
    assert client.patch(detail(store, theirs), {"name": "HACK"}, format="json").status_code == 404
    theirs.refresh_from_db()
    assert theirs.name == "Deles"
    ghost = CustomerFactory(store=store)
    ghost.delete()
    assert client.patch(detail(store, ghost), {"name": "x"}, format="json").status_code == 404
    assert (
        client.patch(
            f"{CUSTOMERS.format(store.pk)}/nao-e-uuid", {"name": "x"}, format="json"
        ).status_code
        == 404
    )
