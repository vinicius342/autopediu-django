"""D7: `Pizza.available=false` desliga a pizza inteira; o cardapio publico reflete isso."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from tests.factories import (
    PizzaFactory,
    PizzaFlavorFactory,
    PizzaFlavorPriceFactory,
    PizzaSizeFactory,
    StoreFactory,
)
from tests.utils import owner_client

BASE = "/api/v1/public/stores/{}"


@pytest.fixture
def setup(db):
    store = StoreFactory()
    pizza = PizzaFactory(store=store)
    size = PizzaSizeFactory(pizza=pizza, available=True)
    off_size = PizzaSizeFactory(pizza=pizza, available=False, name="Gigante")
    flavor = PizzaFlavorFactory(pizza=pizza, available=True)
    off_flavor = PizzaFlavorFactory(pizza=pizza, available=False)
    PizzaFlavorPriceFactory(flavor=flavor, size=size)
    return store, pizza, size, off_size, flavor, off_flavor


def flags(items):
    return {item["id"]: item["available"] for item in items}


def test_pizza_ligada_mostra_o_available_de_cada_tamanho_e_sabor(setup):
    store, pizza, size, off_size, flavor, off_flavor = setup
    client = APIClient()
    sizes = client.get(f"{BASE.format(store.pk)}/pizzas/{pizza.pk}/sizes").json()["data"]
    flavors = client.get(f"{BASE.format(store.pk)}/pizzas/{pizza.pk}/flavors").json()["data"]
    assert flags(sizes) == {str(size.pk): True, str(off_size.pk): False}
    assert flags(flavors) == {str(flavor.pk): True, str(off_flavor.pk): False}


def test_pizza_desligada_deixa_tamanhos_e_sabores_indisponiveis_nas_rotas_publicas(setup):
    store, pizza, *_ = setup
    pizza.available = False
    pizza.save()
    client = APIClient()
    sizes = client.get(f"{BASE.format(store.pk)}/pizzas/{pizza.pk}/sizes").json()["data"]
    flavors = client.get(f"{BASE.format(store.pk)}/pizzas/{pizza.pk}/flavors").json()["data"]
    assert sizes and flavors
    assert not any(s["available"] for s in sizes)
    assert not any(f["available"] for f in flavors)
    listed = client.get(f"{BASE.format(store.pk)}/pizzas").json()["data"]
    assert [p["available"] for p in listed] == [False]


def test_menu_reflete_a_pizza_desligada(setup):
    store, pizza, size, off_size, *_ = setup
    client = APIClient()
    on = client.get(f"{BASE.format(store.pk)}/menu").json()["data"]["pizzas"][0]
    assert on["available"] is True
    assert flags(on["sizes"]) == {str(size.pk): True, str(off_size.pk): False}
    pizza.available = False
    pizza.save()
    off = client.get(f"{BASE.format(store.pk)}/menu").json()["data"]["pizzas"][0]
    assert off["available"] is False
    assert not any(s["available"] for s in off["sizes"])
    assert not any(f["available"] for f in off["flavors"])


def test_menu_nao_ganha_queries_por_causa_da_pizza_desligada(setup):
    store, *_ = setup
    for _ in range(4):
        extra = PizzaFactory(store=store, available=False)
        PizzaSizeFactory(pizza=extra)
        PizzaFlavorFactory(pizza=extra)
    client = APIClient()
    with CaptureQueriesContext(connection) as captured:
        assert client.get(f"{BASE.format(store.pk)}/menu").status_code == 200
    # mesma ordem de grandeza do teste de N+1 do menu (constante, independe do volume)
    assert len(captured) <= 22


def test_painel_do_dono_continua_vendo_o_valor_gravado(setup):
    store, pizza, size, _, flavor, _ = setup
    pizza.available = False
    pizza.save()
    owner = owner_client(store)
    sizes = owner.get(f"/api/v1/pizzas/{pizza.pk}/sizes").json()["data"]
    flavors = owner.get(f"/api/v1/pizzas/{pizza.pk}/flavors").json()["data"]
    assert flags(sizes)[str(size.pk)] is True  # o dono ve o que gravou
    assert flags(flavors)[str(flavor.pk)] is True
