import uuid

import pytest

from apps.stores.services.profile import generate_public_slug, slugify_store_name
from tests.factories import StoreFactory


@pytest.mark.parametrize(
    ("name", "esperado"),
    [
        ("Pizzaria do Zé", "pizzaria-do-ze"),
        ("São João & Cia.", "sao-joao-cia"),
        ("  Açaí   da   Praça  ", "acai-da-praca"),
        ("Loja---Teste", "loja-teste"),
        ("-Borda-", "borda"),
        ("ÀÉÎÕÜ Ç", "aeiou-c"),
        ("UPPER Case 123", "upper-case-123"),
        ("", "loja"),
        ("   ", "loja"),
        ("!!!@@@", "loja"),
        ("日本語", "loja"),
        ("a" * 200, "a" * 73),
    ],
)
def test_slugify(name, esperado):
    assert slugify_store_name(name) == esperado


def test_slug_so_tem_caracteres_validos():
    slug = slugify_store_name('Bar & Grill "do" Zé_1/2 (novo)!')
    assert set(slug) <= set("abcdefghijklmnopqrstuvwxyz0123456789-")


def test_truncamento_nao_deixa_hifen_no_fim():
    assert not slugify_store_name("a" * 72 + " b").endswith("-")


def test_slug_livre(db):
    assert generate_public_slug("Pizzaria do Zé", uuid.uuid4()) == "pizzaria-do-ze"


def test_colisao_usa_sufixo_do_id_da_loja(db):
    StoreFactory(public_slug="pizzaria-do-ze")
    store_id = uuid.UUID("abcdef12-3456-7890-abcd-ef1234567890")
    assert generate_public_slug("Pizzaria do Zé", store_id) == "pizzaria-do-ze-abcdef"


def test_a_propria_loja_nao_conta_como_colisao(db):
    store = StoreFactory(public_slug="pizzaria-do-ze")
    assert generate_public_slug("Pizzaria do Zé", store.id) == "pizzaria-do-ze"


def test_slug_com_sufixo_cabe_na_coluna(db):
    base = slugify_store_name("x" * 200)
    StoreFactory(public_slug=base)
    slug = generate_public_slug("x" * 200, uuid.uuid4())
    assert len(slug) <= 80


def test_slug_padrao_loja_tambem_colide(db):
    StoreFactory(public_slug="loja")
    store_id = uuid.uuid4()
    assert generate_public_slug("???", store_id) == f"loja-{store_id.hex[:6]}"
