"""Enderecos do cliente (porte dos grupos 8 e 10 de address-clientuser.test.js)."""

import uuid

import pytest

from apps.customers.models import Address
from tests.factories import AddressFactory, CustomerFactory

BASE = "/api/v1/public/stores/{}/customers/{}/addresses"
VALID = {
    "street": "Rua Nova",
    "number": "10",
    "district": "Centro",
    "city": "Sao Paulo",
    "postalCode": "01000-000",
}


@pytest.fixture
def pair(store):
    u1 = CustomerFactory(store=store)
    u2 = CustomerFactory(store=store)
    a1 = AddressFactory(customer=u1, street="Rua A")
    a2 = AddressFactory(customer=u2, street="Rua E")
    return u1, u2, a1, a2


def url(store, customer, address=None):
    path = BASE.format(store.pk, customer.pk)
    return path if address is None else f"{path}/{address.pk}"


def test_lista_so_os_enderecos_do_cliente(client, store, pair):
    u1, u2, a1, a2 = pair
    extra = AddressFactory(customer=u1, street="Rua B")
    response = client.get(url(store, u2))
    assert [a["id"] for a in response.json()["data"]] == [str(a2.pk)]
    assert [a["id"] for a in client.get(url(store, u1)).json()["data"]] == [
        str(a1.pk),
        str(extra.pk),
    ]


def test_formato_do_endereco(client, store, pair):
    u1, _, a1, _ = pair
    assert client.get(url(store, u1)).json()["data"][0] == {
        "id": str(a1.pk),
        "customerId": str(u1.pk),
        "street": "Rua A",
        "number": "100",
        "complement": "",
        "district": "Centro",
        "referencePoint": "",
        "city": "Sao Paulo",
        "postalCode": "",
    }


# --- 8. Address -----------------------------------------------------------------------------------


def test_update_de_endereco_de_outro_cliente_404_e_intacto(client, store, pair):
    _, u2, a1, _ = pair
    response = client.patch(url(store, u2, a1), {"street": "HACK"}, format="json")
    assert response.status_code == 404
    a1.refresh_from_db()
    assert a1.street == "Rua A"


def test_delete_de_endereco_de_outro_cliente_404_e_permanece(client, store, pair):
    _, u2, a1, _ = pair
    assert client.delete(url(store, u2, a1)).status_code == 404
    assert Address.objects.filter(pk=a1.pk).exists()


def test_update_e_delete_de_inexistente_404(client, store, pair):
    u1, *_ = pair
    ghost = type("G", (), {"pk": uuid.uuid4()})
    assert client.patch(url(store, u1, ghost), {"street": "x"}, format="json").status_code == 404
    assert client.delete(url(store, u1, ghost)).status_code == 404


def test_dono_atualiza_e_remove_sem_trocar_dono_ou_id(client, store, pair):
    u1, u2, a1, _ = pair
    response = client.patch(
        url(store, u1, a1),
        {"street": "Nova", "customerId": str(u2.pk), "id": str(uuid.uuid4())},
        format="json",
    )
    assert response.status_code == 200, response.content
    a1.refresh_from_db()
    assert (a1.street, a1.customer_id) == ("Nova", u1.pk)
    assert response.json()["data"]["id"] == str(a1.pk)
    removed = client.delete(url(store, u1, a1))
    assert removed.status_code == 200 and removed.json() == {"ok": True, "data": True}
    assert not Address.objects.filter(pk=a1.pk).exists()


def test_de_outra_loja_tudo_404(client, store, other_store, pair):
    u1, _, a1, _ = pair
    assert client.get(url(other_store, u1)).status_code == 404
    assert client.post(url(other_store, u1), VALID, format="json").status_code == 404
    assert client.patch(url(other_store, u1, a1), {"street": "x"}, format="json").status_code == 404
    assert client.delete(url(other_store, u1, a1)).status_code == 404
    assert Address.objects.count() == 2


@pytest.mark.parametrize("raw", ["a/b", "__x__", "..", "5", "x" * 200])
def test_ids_invalidos_na_url_404(client, store, pair, raw):
    u1, *_ = pair
    assert client.delete(f"{BASE.format(store.pk, u1.pk)}/{raw}").status_code == 404
    assert (
        client.patch(
            f"{BASE.format(store.pk, u1.pk)}/{raw}", {"street": "x"}, format="json"
        ).status_code
        == 404
    )
    assert client.get(BASE.format(store.pk, raw)).status_code == 404


def test_rotas_removidas_do_legado(client, store, pair):
    u1, _, a1, _ = pair
    assert client.get(url(store, u1, a1)).status_code == 405  # getById
    assert client.put(url(store, u1, a1), VALID, format="json").status_code == 405


# --- 10. Whitelist e validacao --------------------------------------------------------------------


def test_create_grava_so_a_whitelist_e_o_cliente_da_url(client, store, pair):
    u1, u2, *_ = pair
    response = client.post(
        url(store, u1),
        {**VALID, "complement": "ap 1", "referencePoint": "perto", "id": "hack", "admin": True,
         "extra": {"a": 1}, "customerId": str(u2.pk)},
        format="json",
    )  # fmt: skip
    assert response.status_code == 201, response.content
    data = response.json()["data"]
    assert set(data) == {
        "id",
        "customerId",
        "street",
        "number",
        "complement",
        "district",
        "referencePoint",
        "city",
        "postalCode",
    }
    stored = Address.objects.get(pk=data["id"])
    assert stored.customer_id == u1.pk and data["id"] != "hack"
    assert (stored.complement, stored.reference_point) == ("ap 1", "perto")


BAD_CREATES = [
    {**VALID, "street": None},
    {k: v for k, v in VALID.items() if k != "street"},
    {**VALID, "street": 5},
    {**VALID, "street": {"toString": 1}},
    {**VALID, "street": "x" * 500},
    {**VALID, "complement": ["a"]},
    {**VALID, "number": "x" * 21},
    {**VALID, "district": "x" * 101},
    {**VALID, "city": "x" * 101},
    {**VALID, "postalCode": "x" * 21},
    {**VALID, "referencePoint": "x" * 151},
    {**VALID, "complement": "x" * 101},
    {**VALID, "street": "x\x00"},
    {},
]


@pytest.mark.parametrize("body", BAD_CREATES, ids=lambda b: repr(b)[:60])
def test_create_invalido_400_e_nada_gravado(client, store, pair, body):
    u1, *_ = pair
    before = Address.objects.count()
    response = client.post(url(store, u1), body, format="json")
    assert response.status_code == 400, response.content
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert Address.objects.count() == before


@pytest.mark.parametrize("body", ["texto", [], 5, None])
def test_create_com_corpo_que_nao_e_objeto_400(client, store, pair, body):
    u1, *_ = pair
    assert client.post(url(store, u1), body, format="json").status_code == 400


def test_create_nos_limites_de_tamanho(client, store, pair):
    u1, *_ = pair
    body = {
        "street": "s" * 150,
        "number": "n" * 20,
        "district": "d" * 100,
        "city": "c" * 100,
        "postalCode": "p" * 20,
        "complement": "m" * 100,
        "referencePoint": "r" * 150,
    }
    assert client.post(url(store, u1), body, format="json").status_code == 201


def test_campos_sao_aparados(client, store, pair):
    u1, *_ = pair
    response = client.post(
        url(store, u1), {**VALID, "street": "  Rua  ", "complement": "  "}, format="json"
    )
    assert response.json()["data"]["street"] == "Rua"
    assert response.json()["data"]["complement"] == ""


def test_update_so_whitelist_extras_ignorados_e_invalidos_400(client, store, pair):
    u1, u2, a1, _ = pair
    response = client.patch(
        url(store, u1, a1), {"number": "99", "hack": 1, "customerId": str(u2.pk)}, format="json"
    )
    assert response.status_code == 200
    a1.refresh_from_db()
    assert (a1.number, a1.customer_id) == ("99", u1.pk)
    for body in (
        {"street": 5},
        {"city": "x" * 500},
        {"hack": 1},
        {},
        "x",
        {"street": ""},
        {"number": "   "},
        {"district": None},
    ):
        assert client.patch(url(store, u1, a1), body, format="json").status_code == 400, body


def test_update_de_campo_opcional_em_branco_limpa_o_valor(client, store, pair):
    u1, _, a1, _ = pair
    a1.complement, a1.reference_point, a1.postal_code = "ap 1", "perto", "01000-000"
    a1.save()
    response = client.patch(
        url(store, u1, a1),
        {"complement": "", "referencePoint": "  ", "postalCode": ""},
        format="json",
    )
    assert response.status_code == 200
    a1.refresh_from_db()
    assert (a1.complement, a1.reference_point, a1.postal_code) == ("", "", "")


@pytest.mark.parametrize("postal", ["", None])
def test_create_com_postal_code_vazio_ou_ausente_aceita(client, store, pair, postal):
    u1, *_ = pair
    body = {k: v for k, v in VALID.items() if k != "postalCode"}
    if postal is not None:
        body["postalCode"] = postal
    response = client.post(url(store, u1), body, format="json")
    assert response.status_code == 201
    assert response.json()["data"]["postalCode"] == ""


@pytest.mark.parametrize("field", ["street", "number", "district", "city"])
def test_campos_obrigatorios_nao_aceitam_vazio_na_criacao(client, store, pair, field):
    u1, *_ = pair
    assert client.post(url(store, u1), {**VALID, field: ""}, format="json").status_code == 400
    assert client.post(url(store, u1), {**VALID, field: "   "}, format="json").status_code == 400
