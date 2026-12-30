"""Porte de order.test.js, grupo "3. Complementos" (regras do service de pedido)."""

import uuid

import pytest

from apps.catalog.services.complement_rules import (
    ComplementRule,
    ComplementSelectionError,
    applicable_complements,
    price_complements,
    validate_complement_selection,
)
from tests.factories import (
    CategoryFactory,
    ComplementFactory,
    ComplementOptionFactory,
    PizzaFactory,
    ProductFactory,
    StoreFactory,
)


@pytest.fixture
def world(db):
    store = StoreFactory()
    category = CategoryFactory(store=store)
    prod_a = ProductFactory(store=store, category=category)
    prod_b = ProductFactory(store=store, category=category)
    # obrigatorio, 2 a 3 opcoes no total
    req = ComplementFactory(
        store=store, name="Molho", required=True, min_quantity=2, max_quantity=3
    )
    ComplementOptionFactory(complement=req, name="Molho A", price_cents=100)
    ComplementOptionFactory(complement=req, name="Molho B", price_cents=150)
    bacon = ComplementFactory(store=store, name="Extras", max_quantity=3)
    ComplementOptionFactory(complement=bacon, name="Bacon", price_cents=300)
    ComplementOptionFactory(complement=bacon, name="Off", price_cents=1, available=False)
    only_a = ComplementFactory(store=store, name="Gelo")
    ComplementOptionFactory(complement=only_a, name="Gelo", price_cents=50)
    req.products.add(prod_b)
    bacon.products.add(prod_b)
    only_a.products.add(prod_a)
    pizza = PizzaFactory(store=store)
    borda = ComplementFactory(store=store, name="Borda")
    ComplementOptionFactory(complement=borda, name="Catupiry", price_cents=500)
    borda.pizzas.add(pizza)
    foreign = ComplementFactory(store=StoreFactory(), name="Alheio")
    ComplementOptionFactory(complement=foreign, name="X", price_cents=1)
    foreign.products.add(prod_b)  # vinculo "impossivel" via API, mas a regra deve ignorar
    return {
        "store": store,
        "category": category,
        "prod_a": prod_a,
        "prod_b": prod_b,
        "req": req,
        "bacon": bacon,
        "only_a": only_a,
        "pizza": pizza,
        "borda": borda,
        "foreign": foreign,
    }


def sel(comp, name, quantity):
    return {"id": str(comp.id), "options": [{"name": name, "quantity": quantity}]}


def molho(w, qty):
    return [sel(w["req"], "Molho A", qty)]


def price(w, raw, product="prod_b", **kwargs):
    return price_complements(
        w["store"].id,
        raw,
        product_id=w[product].id,
        category_id=w["category"].id,
        **kwargs,
    )


def rejects(w, raw, message=None, **kwargs):
    with pytest.raises(ComplementSelectionError) as exc:
        price(w, raw, **kwargs)
    if message is not None:
        assert str(exc.value) == message
    return str(exc.value)


MOLHO_MSG = 'Selecione de 2 a 3 opção(ões) em "Molho".'


def test_obrigatorio_omitido(world):
    for raw in (
        [],
        None,
        [{"id": str(world["req"].id), "options": [{"name": "Molho A", "quantity": 0}]}],
        [sel(world["bacon"], "Bacon", 1)],
    ):
        rejects(world, raw, MOLHO_MSG)


def test_minimo_e_maximo(world):
    rejects(world, molho(world, 1), MOLHO_MSG)
    rejects(world, molho(world, 4), MOLHO_MSG)
    assert price(world, molho(world, 2)).total_cents == 200
    assert price(world, molho(world, 3)).total_cents == 300
    req_id = str(world["req"].id)

    def both(qty):
        options = [{"name": "Molho A", "quantity": qty}, {"name": "Molho B", "quantity": qty}]
        return [{"id": req_id, "options": options}]

    assert price(world, both(1)).total_cents == 250
    rejects(world, both(2), MOLHO_MSG)


def test_maximo_de_nao_obrigatorio(world):
    rejects(
        world,
        [*molho(world, 2), sel(world["bacon"], "Bacon", 4)],
        'Selecione de 0 a 3 opção(ões) em "Extras".',
    )
    assert (
        price(world, [*molho(world, 2), sel(world["bacon"], "Bacon", 3)]).total_cents == 200 + 900
    )


def test_complemento_de_outro_produto_loja_ou_inexistente(world):
    base = molho(world, 2)
    rejects(
        world, [*base, sel(world["only_a"], "Gelo", 1)], "Complemento não pertence a este item."
    )
    rejects(
        world, [*base, sel(world["foreign"], "X", 1)], "Complemento inexistente ou indisponível."
    )
    rejects(
        world,
        [*base, {"id": str(uuid.uuid4()), "options": [{"name": "X", "quantity": 1}]}],
        "Complemento inexistente ou indisponível.",
    )
    # do produto A em item de A: ok
    assert price(world, [sel(world["only_a"], "Gelo", 2)], product="prod_a").total_cents == 100


def test_opcao_inexistente_ou_indisponivel(world):
    base = molho(world, 2)
    msg = "Opção de complemento inexistente ou indisponível: {}"
    rejects(world, [*base, sel(world["bacon"], "Inventada", 1)], msg.format("Inventada"))
    rejects(world, [*base, sel(world["bacon"], "Off", 1)], msg.format("Off"))
    rejects(world, [*base, sel(world["bacon"], "bacon", 1)])  # nome exato (case-sensitive)


def test_nao_multiplica_pela_quantidade_do_item(world):
    # a funcao nem conhece a quantidade do item: total = apenas opcoes
    result = price(world, [*molho(world, 2), sel(world["bacon"], "Bacon", 1)])
    assert result.total_cents == 200 + 300


def test_opcoes_qtd_zero_ignoradas_e_preco_do_payload_ignorado(world):
    raw = [
        {"id": str(world["req"].id), "options": [{"name": "Molho A", "quantity": 2, "price": 0}]},
        sel(world["bacon"], "Bacon", 0),
    ]
    result = price(world, raw)
    assert result.total_cents == 200
    assert len(result.complements) == 1
    comp = result.complements[0]
    assert (comp.id, comp.name) == (str(world["req"].id), "Molho")
    assert [(o.name, o.price_cents, o.quantity) for o in comp.options] == [("Molho A", 100, 2)]


def test_complemento_duplicado_no_item(world):
    rejects(world, [*molho(world, 2), *molho(world, 2)], "Complemento duplicado no item.")


@pytest.mark.parametrize("quantity", [1.5, 100, "1.5", "1e3", float("inf"), 10**30])
def test_quantidade_fracionaria_ou_absurda(world, quantity):
    rejects(world, [sel(world["req"], "Molho A", quantity)], "Quantidade do complemento inválido.")


@pytest.mark.parametrize("quantity", [-5, -0.5, "", "   ", "abc", None, True, [], {}, float("nan")])
def test_quantidade_negativa_ou_nao_numerica_conta_como_zero(world, quantity):
    # nao selecionada -> obrigatorio falha, mas nao por "quantidade invalida"
    assert rejects(world, [sel(world["req"], "Molho A", quantity)]) == MOLHO_MSG
    result = price(world, [*molho(world, 2), sel(world["bacon"], "Bacon", quantity)])
    assert result.total_cents == 200


def test_quantidade_inteira_como_texto_ou_float_inteiro(world):
    assert price(world, [sel(world["req"], "Molho A", "2")]).total_cents == 200
    assert price(world, [sel(world["req"], "Molho A", 2.0)]).total_cents == 200


def test_complemento_indisponivel(world):
    world["bacon"].available = False
    world["bacon"].save()
    base = molho(world, 2)
    rejects(
        world, [*base, sel(world["bacon"], "Bacon", 1)], "Complemento inexistente ou indisponível."
    )
    assert price(world, base).total_cents == 200
    world["req"].available = False
    world["req"].save()
    # indisponivel deixa de ser aplicavel: nem a regra de obrigatorio vale
    assert price(world, []).total_cents == 0


def test_precheck_de_formato(world):
    rejects(world, "x", "Complementos inválidos.")
    rejects(world, {"a": 1}, "Complementos inválidos.")
    rejects(world, [{"id": str(uuid.uuid4())}] * 21, "Complementos demais no item.")
    for bad_entry in (None, 5, "x", {}, {"id": 5}, {"id": "nao-uuid"}, {"id": None}):
        rejects(world, [bad_entry], "Complemento inválido.")
    rejects(
        world, [{"id": str(world["req"].id), "options": "x"}], "Opções de complemento inválidas."
    )
    rejects(
        world,
        [{"id": str(world["req"].id), "options": [{}] * 51}],
        "Opções de complemento inválidas.",
    )


def test_opcao_com_nome_invalido_ou_lixo_na_lista(world):
    req = str(world["req"].id)
    rejects(
        world, [{"id": req, "options": [{"name": 5, "quantity": 1}]}], "Nome da opção inválido."
    )
    rejects(world, [{"id": req, "options": [{"quantity": 1}]}], "Nome da opção inválido.")
    # entradas que nao sao dict sao ignoradas (sem selecao -> obrigatorio falha)
    assert rejects(world, [{"id": req, "options": [None, 3, "x"]}]) == MOLHO_MSG


def test_ids_de_complemento_em_maiusculas_ou_sem_hifen(world):
    cid = world["req"].id
    for form in (str(cid).upper(), cid.hex):
        raw = [{"id": form, "options": [{"name": "Molho A", "quantity": 2}]}]
        assert price(world, raw).total_cents == 200


def test_item_pizza_so_aceita_complementos_da_pizza(world):
    w = world
    result = price_complements(
        w["store"].id, [sel(w["borda"], "Catupiry", 1)], pizza_id=w["pizza"].id
    )
    assert result.total_cents == 500
    # complemento de produto em pizza -> nao pertence
    with pytest.raises(ComplementSelectionError, match="não pertence"):
        price_complements(
            w["store"].id,
            [sel(w["req"], "Molho A", 2)],
            pizza_id=w["pizza"].id,
            product_id=w["prod_b"].id,
        )
    # complemento de pizza em item comum -> nao pertence
    rejects(
        w, [*molho(w, 2), sel(w["borda"], "Catupiry", 1)], "Complemento não pertence a este item."
    )


def test_aplicaveis_por_produto_ou_categoria(world):
    w = world
    w["only_a"].categories.add(w["category"])
    ids = {
        c.id
        for c in applicable_complements(
            w["store"].id, product_id=w["prod_b"].id, category_id=w["category"].id
        )
    }
    assert ids == {w["req"].id, w["bacon"].id, w["only_a"].id}  # so loja propria
    only_cat = {c.id for c in applicable_complements(w["store"].id, category_id=w["category"].id)}
    assert only_cat == {w["only_a"].id}
    assert applicable_complements(w["store"].id) == []
    assert applicable_complements(StoreFactory().id, product_id=w["prod_b"].id) == []


def test_validate_complement_selection_pura():
    rules = [
        ComplementRule("a", "A", required=True),
        ComplementRule("b", "B", required=False, max_quantity=2),
        ComplementRule("c", "C", required=True, min_quantity=1, max_quantity=1),
    ]
    assert validate_complement_selection([], {}) is None
    assert validate_complement_selection(rules[:1], {}) is None  # min padrao 0
    assert validate_complement_selection(rules[:1], {"a": 99}) is None  # max padrao 99
    assert (
        validate_complement_selection(rules[:1], {"a": 100})
        == 'Selecione de 0 a 99 opção(ões) em "A".'
    )
    assert validate_complement_selection(rules[1:2], {"b": 0}) is None
    assert (
        validate_complement_selection(rules[1:2], {"b": 3})
        == 'Selecione de 0 a 2 opção(ões) em "B".'
    )
    assert validate_complement_selection(rules[2:], {}) == 'Selecione de 1 a 1 opção(ões) em "C".'
    assert validate_complement_selection(rules, {"c": 1}) is None


def test_queries_constantes(world, django_assert_max_num_queries):
    with django_assert_max_num_queries(7):
        price(world, [*molho(world, 2), sel(world["bacon"], "Bacon", 1)])
