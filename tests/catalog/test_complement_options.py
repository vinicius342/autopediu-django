"""Porte de complement.test.js: validacao de opcoes duplicadas e whitelist de campos."""

import pytest

from apps.catalog.models import Complement, ComplementOption
from apps.catalog.services.complement_validation import (
    ComplementInvalidError,
    find_duplicate_option_name,
    parse_options,
)
from tests.factories import ComplementFactory, ComplementOptionFactory
from tests.utils import db_rejects

URL = "/api/v1/complements"


def opt(name, **extra):
    return {"name": name, "price": 100, "available": True, **extra}


def base(options, **extra):
    return {"name": "Extras", "required": False, "isGlobal": False, "options": options, **extra}


def count(store):
    return Complement.objects.filter(store=store).count()


def test_create_com_duplicata_case_espaco_400_e_nada_gravado(auth_client, store):
    r = auth_client.post(URL, base([opt("Bacon"), opt(" bacon ")]), format="json")
    assert r.status_code == 400
    assert r.json() == {
        "ok": False,
        "code": "COMPLEMENT_INVALID",
        "message": 'O complemento possui opções com o mesmo nome: "Bacon".',
    }
    assert count(store) == 0
    assert ComplementOption.objects.count() == 0


def test_duplicata_nfc(auth_client, store):
    r = auth_client.post(URL, base([opt("e\u0301"), opt("\u00e9")]), format="json")
    assert r.status_code == 400
    assert r.json()["code"] == "COMPLEMENT_INVALID"


@pytest.mark.parametrize(
    "options",
    [
        [opt("Bacon"), opt("Queijo")],
        [opt("Bacon"), opt("Bacón")],
        [opt(""), opt("")],
        [opt("  "), opt("")],
    ],
)
def test_create_valido(auth_client, store, options):
    r = auth_client.post(URL, base(options), format="json")
    assert r.status_code == 201, r.json()
    assert len(r.json()["data"]["options"]) == len(options)


@pytest.mark.parametrize(
    "bad", ["x", {"a": 1}, None, [{"price": 1}], [{"name": 5}], [None], [[]], [{"name": None}]]
)
def test_options_invalido_400(auth_client, store, bad):
    r = auth_client.post(URL, base(bad), format="json")
    assert r.status_code == 400, bad
    assert r.json()["code"] == "COMPLEMENT_INVALID"
    assert count(store) == 0


@pytest.mark.parametrize(
    "bad_option",
    [
        opt("A", price=-1),
        opt("A", price=1.5),
        opt("A", price="10"),
        opt("A", price=True),
        opt("A", price=10**12),
        opt("A", available="sim"),
        opt("A", id="nao-uuid"),
        opt("A", id=7),
        opt("A" * 121),
    ],
)
def test_opcao_com_campos_invalidos(auth_client, store, bad_option):
    r = auth_client.post(URL, base([bad_option]), format="json")
    assert r.status_code == 400
    assert r.json()["code"] == "COMPLEMENT_INVALID"
    assert count(store) == 0


def test_limite_de_opcoes(auth_client, store):
    ok = auth_client.post(URL, base([opt(f"o{i}") for i in range(50)]), format="json")
    assert ok.status_code == 201
    r = auth_client.post(URL, base([opt(f"p{i}") for i in range(51)]), format="json")
    assert r.status_code == 400
    assert r.json()["code"] == "COMPLEMENT_INVALID"


def make_old(store, *names):
    complement = ComplementFactory(store=store, name="Antigo")
    for name in names:
        ComplementOptionFactory(complement=complement, name=name)
    return complement


def test_update_com_duplicata_400_e_inalterado(auth_client, store):
    old = make_old(store, "A", "B")
    r = auth_client.patch(f"{URL}/{old.id}", {"options": [opt("A"), opt("a")]}, format="json")
    assert r.status_code == 400
    assert r.json()["code"] == "COMPLEMENT_INVALID"
    assert sorted(old.options.values_list("name", flat=True)) == ["A", "B"]


def test_update_sem_options_mantem_opcoes(auth_client, store):
    old = make_old(store, "A", "B")
    r = auth_client.patch(f"{URL}/{old.id}", {"available": False}, format="json")
    assert r.status_code == 200
    old.refresh_from_db()
    assert old.available is False
    assert old.options.count() == 2


def test_update_com_options_substitui_e_preserva_ids(auth_client, store):
    old = make_old(store, "A", "B")
    a, b = old.options.get(name="A"), old.options.get(name="B")
    foreign = ComplementOptionFactory(complement=ComplementFactory(store=store), name="Z")
    payload = {
        "options": [
            opt("B", id=str(b.id), price=999),  # preserva id, troca a posicao
            opt("A", id=str(a.id)),  # nomes trocados nao colidem na constraint
            opt("Novo", id=str(foreign.id)),  # id de outro complemento e ignorado
            opt("Outro"),
        ]
    }
    r = auth_client.patch(f"{URL}/{old.id}", payload, format="json")
    assert r.status_code == 200, r.json()
    options = r.json()["data"]["options"]
    assert [o["name"] for o in options] == ["B", "A", "Novo", "Outro"]
    assert options[0]["id"] == str(b.id)
    assert options[0]["price"] == 999
    assert options[1]["id"] == str(a.id)
    assert options[2]["id"] != str(foreign.id)
    foreign.refresh_from_db()
    assert foreign.name == "Z"


def test_update_id_repetido_no_payload_gera_id_novo(auth_client, store):
    old = make_old(store, "A")
    a = old.options.get()
    payload = {"options": [opt("A", id=str(a.id)), opt("B", id=str(a.id))]}
    r = auth_client.patch(f"{URL}/{old.id}", payload, format="json")
    assert r.status_code == 200
    assert len({o["id"] for o in r.json()["data"]["options"]}) == 2


def test_campos_fora_da_whitelist_sao_ignorados(auth_client, store, other_store):
    old = make_old(store, "A")
    payload = {
        "name": "Novo",
        "store": str(other_store.id),
        "storeId": str(other_store.id),
        "id": "00000000-0000-0000-0000-000000000001",
        "createdAt": "2000-01-01T00:00:00Z",
        "extra": 1,
        "maxQuantity": 3,
        "linkedProductIds": [],
    }
    r = auth_client.patch(f"{URL}/{old.id}", payload, format="json")
    assert r.status_code == 200, r.json()
    old.refresh_from_db()
    assert old.name == "Novo"
    assert old.store_id == store.id
    assert old.max_quantity == 3
    assert str(old.id) == r.json()["data"]["id"] != "00000000-0000-0000-0000-000000000001"
    c = auth_client.post(URL, base([opt("X")], store=str(other_store.id), extra=1), format="json")
    assert c.status_code == 201
    assert Complement.objects.get(pk=c.json()["data"]["id"]).store_id == store.id


def test_unique_constraint_no_banco(store):
    complement = ComplementFactory(store=store)
    ComplementOptionFactory(complement=complement, name="Bacon")
    with db_rejects():
        ComplementOptionFactory(complement=complement, name=" BACON ")
    # vazio pode repetir
    ComplementOptionFactory(complement=complement, name="")
    ComplementOptionFactory(complement=complement, name="")


def test_integrity_error_vira_400(auth_client, store, monkeypatch):
    """Corrida: a validacao passa mas o banco barra -> mesmo 400 (e nada gravado)."""
    from apps.catalog.services import complements as service
    from apps.catalog.services.complement_validation import OptionData

    clash = [OptionData("Bacon", 1, True, None), OptionData("BACON", 1, True, None)]
    monkeypatch.setattr(service, "parse_options", lambda raw: clash)
    r = auth_client.post(URL, base([opt("Bacon")]), format="json")
    assert r.status_code == 400
    assert r.json()["code"] == "COMPLEMENT_INVALID"
    assert r.json()["message"] == 'O complemento possui opções com o mesmo nome: "Bacon".'
    assert count(store) == 0


def test_find_duplicate_option_name():
    assert find_duplicate_option_name(["Bacon", " BACON "]) == "Bacon"
    assert find_duplicate_option_name(["Bacon", "Bacón"]) is None
    assert find_duplicate_option_name(["", "  "]) is None
    assert find_duplicate_option_name([]) is None
    assert find_duplicate_option_name([" Bacon ", "bacon"]) == "Bacon"
    assert find_duplicate_option_name(["e\u0301", "\u00e9"]) == "e\u0301"


def test_parse_options_erros():
    with pytest.raises(ComplementInvalidError, match="options inválido"):
        parse_options("x")
    with pytest.raises(ComplementInvalidError, match="Nome da opção inválido"):
        parse_options([{}])
    with pytest.raises(ComplementInvalidError, match='mesmo nome: "A"'):
        parse_options([opt("A"), opt("a")])
