"""Grupo 3 do order.test.js: complementos (obrigatorio, min/max, vinculos, sem multiplicar)."""

import pytest

from apps.orders.models import OrderItem
from tests.orders.world import base_order, sandwich_complements, sid


def sand(world, complements, quantity=1, **extra):
    item = {"productId": sid(world.prod_b), "quantity": quantity}
    if complements is not ...:
        item["complements"] = complements
    return base_order(world, items=[item], **extra)


def opt(complement, name, quantity, **extra):
    return {"id": sid(complement), "options": [{"name": name, "quantity": quantity, **extra}]}


def test_obrigatorio_omitido_400(api, world):
    api.rejected(sand(world, []), 400, "ORDER_INVALID")
    api.rejected(sand(world, ...), 400, "ORDER_INVALID")
    api.rejected(sand(world, [opt(world.cmp_req, "Molho A", 0)]), 400, "ORDER_INVALID")
    api.rejected(sand(world, [opt(world.cmp_bacon, "Bacon", 1)]), 400, "ORDER_INVALID")


def test_mensagem_de_minimo_e_maximo(api, world):
    body = api.rejected(sand(world, sandwich_complements(world, 1)), 400, "ORDER_INVALID")
    assert body["error"] == 'Selecione de 2 a 3 opção(ões) em "Molho".'
    body = api.rejected(sand(world, sandwich_complements(world, 2, 4)), 400, "ORDER_INVALID")
    assert body["error"] == 'Selecione de 0 a 3 opção(ões) em "Extras".'


def test_abaixo_do_minimo_acima_do_maximo_e_limites(api, world):
    api.rejected(sand(world, sandwich_complements(world, 1)), 400, "ORDER_INVALID")
    api.rejected(sand(world, sandwich_complements(world, 4)), 400, "ORDER_INVALID")
    api.ok(sand(world, sandwich_complements(world, 2)), 2000 + 200)
    api.ok(sand(world, sandwich_complements(world, 3)), 2000 + 300)
    opts = [{"name": "Molho A", "quantity": 1}, {"name": "Molho B", "quantity": 1}]
    both = [{"id": sid(world.cmp_req), "options": opts}]
    api.ok(sand(world, both), 2000 + 100 + 150)
    opts[0]["quantity"] = 2
    opts[1]["quantity"] = 2
    api.rejected(sand(world, both), 400, "ORDER_INVALID")


def test_maximo_do_complemento_nao_obrigatorio_tambem_vale(api, world):
    api.rejected(sand(world, sandwich_complements(world, 2, 4)), 400, "ORDER_INVALID")


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param(lambda w: opt(w.cmp_only_a, "Gelo", 1), id="de-outro-produto"),
        pytest.param(lambda w: opt(w.cmp_other_store, "X", 1), id="de-outra-loja"),
        pytest.param(
            lambda w: {
                "id": "00000000-0000-0000-0000-000000000000",
                "options": [{"name": "X", "quantity": 1}],
            },
            id="inexistente",
        ),
        pytest.param(lambda w: opt(w.cmp_bacon, "Inventada", 1), id="opcao-inexistente"),
        pytest.param(lambda w: opt(w.cmp_bacon, "Off", 1), id="opcao-indisponivel"),
        pytest.param(lambda w: opt(w.cmp_bacon, "bacon", 1), id="nome-diferente-em-caixa"),
    ],
)
def test_complemento_ou_opcao_invalidos_400(api, world, extra):
    api.rejected(sand(world, [*sandwich_complements(world), extra(world)]), 400, "ORDER_INVALID")


def test_complemento_do_produto_a_vale_no_item_do_produto_a(api, world):
    item = {
        "productId": sid(world.prod_a),
        "quantity": 1,
        "complements": [opt(world.cmp_only_a, "Gelo", 2)],
    }
    api.ok(base_order(world, items=[item]), 2500 + 100)


def test_complemento_vinculado_a_categoria_vale_para_os_produtos_dela(api, world):
    world.cmp_only_a.products.clear()
    world.cmp_only_a.categories.add(world.cat1)
    item = {
        "productId": sid(world.prod_a),
        "quantity": 1,
        "complements": [opt(world.cmp_only_a, "Gelo", 1)],
    }
    api.ok(base_order(world, items=[item]), 2550)
    # produto de outra categoria nao aceita
    api.rejected(sand(world, [*sandwich_complements(world), opt(world.cmp_only_a, "Gelo", 1)]), 400)


def test_complemento_nao_multiplica_pela_quantidade(api, world):
    one = api.ok(sand(world, sandwich_complements(world, 2, 1), 1), 2000 + 200 + 300)
    two = api.ok(sand(world, sandwich_complements(world, 2, 1), 2), 4000 + 200 + 300)
    assert two["total"] - one["total"] == 2000


def test_opcoes_com_quantidade_zero_sao_ignoradas_e_preco_do_payload_tambem(api, world):
    complements = [
        {"id": sid(world.cmp_req), "options": [{"name": "Molho A", "quantity": 2, "price": 0}]},
        {"id": sid(world.cmp_bacon), "options": [{"name": "Bacon", "quantity": 0, "price": 0}]},
    ]
    data = api.ok(sand(world, complements), 2200)
    complement = data["items"][0]["complements"]
    assert complement == [
        {
            "id": sid(world.cmp_req),
            "name": "Molho",
            "options": [{"name": "Molho A", "price": 100, "quantity": 2}],
        }
    ]
    assert OrderItem.objects.get().complements[0]["options"][0]["price_cents"] == 100


def test_duplicado_fracionario_absurdo_e_negativo(api, world):
    api.rejected(sand(world, [*sandwich_complements(world), *sandwich_complements(world)]), 400)
    api.rejected(sand(world, [opt(world.cmp_req, "Molho A", 1.5)]), 400)
    api.rejected(sand(world, [opt(world.cmp_req, "Molho A", 100)]), 400)
    api.rejected(
        sand(world, [opt(world.cmp_req, "Molho A", -5)]), 400
    )  # conta 0: obrigatorio falha
    api.ok(sand(world, [*sandwich_complements(world), opt(world.cmp_bacon, "Bacon", -3)]), 2200)


def test_quantidade_da_opcao_como_string_numerica_e_aceita(api, world):
    api.ok(sand(world, [opt(world.cmp_req, "Molho A", "2")]), 2200)


def test_complemento_indisponivel_400(api, world):
    world.cmp_bacon.available = False
    world.cmp_bacon.save()
    api.rejected(sand(world, sandwich_complements(world, 2, 1)), 400, "ORDER_INVALID")


def test_complemento_indisponivel_nao_obrigatorio_nao_conta_nas_regras(api, world):
    world.cmp_bacon.available = False
    world.cmp_bacon.save()
    api.ok(sand(world, sandwich_complements(world, 2)), 2200)


def test_complementos_nao_lista_400(api, world):
    api.rejected(sand(world, {"id": sid(world.cmp_req)}), 400, "ORDER_INVALID")
    api.rejected(sand(world, "x"), 400, "ORDER_INVALID")


def test_complementos_null_e_tratado_como_ausente(api, world):
    api.rejected(sand(world, None), 400, "ORDER_INVALID")  # obrigatorio falha, sem 500
    item = {"productId": sid(world.prod_a), "quantity": 1, "complements": None}
    api.ok(base_order(world, items=[item]), 2500)


def test_opcao_sem_nome_string_400(api, world):
    api.rejected(
        sand(world, [{"id": sid(world.cmp_req), "options": [{"name": 5, "quantity": 2}]}]), 400
    )
    api.rejected(sand(world, [{"id": sid(world.cmp_req), "options": [{"quantity": 2}]}]), 400)
