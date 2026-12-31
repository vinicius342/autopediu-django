"""Grupo 2 do order.test.js: pizza (meio a meio, floor por sabor) e a regra D7 (pizza desligada)."""

import pytest

from apps.catalog.models import PizzaFlavorPrice
from apps.orders.models import Order
from tests.orders.world import base_order, pizza_item, sandwich_complements, sid


def order(world, *items):
    return base_order(world, items=list(items))


def test_um_sabor(api, world):
    api.ok(order(world, pizza_item(world.sz1, 1, [world.f1])), 3000 + 1001)


def test_meio_a_meio_usa_floor_por_sabor_e_devolve_o_snapshot(api, world):
    data = api.ok(order(world, pizza_item(world.sz1, 2, [world.f1, world.f2])), 3000 + 500 + 1000)
    item = data["items"][0]
    assert item["flavorIds"] == [sid(world.f1), sid(world.f2)]
    assert item["flavorNames"] == ["Calabresa", "Mussarela"]
    assert item["flavorQty"] == 2
    assert item["price"] == 3000
    assert item["name"] == "Pizza Grande - 2 sabores"
    assert item["productId"] == f"pizza-size-{sid(world.sz1)}-flavors-2"


def test_nome_no_singular(api, world):
    data = api.ok(order(world, pizza_item(world.sz1, 1, [world.f1])))
    assert data["items"][0]["name"] == "Pizza Grande - 1 sabor"


def test_tres_sabores(api, world):
    api.ok(
        order(world, pizza_item(world.sz1, 3, [world.f1, world.f2, world.f3])),
        3000 + 333 + 666 + 500,
    )


def test_quantidade_multiplica_base_e_sabores_mas_nao_o_complemento(api, world):
    borda = {"id": sid(world.cmp_pizza), "options": [{"name": "Catupiry", "quantity": 1}]}
    item = pizza_item(world.sz1, 2, [world.f1, world.f2], quantity=2, complements=[borda])
    api.ok(order(world, item), (3000 + 500 + 1000) * 2 + 500)


@pytest.mark.parametrize(
    "flavors",
    [
        pytest.param(lambda w: [w.f1, w.f1], id="sabor-repetido"),
        pytest.param(lambda w: [w.f1, w.f4], id="sabor-de-outra-pizza"),
        pytest.param(lambda w: [w.f1, w.f_off], id="sabor-indisponivel"),
        pytest.param(lambda w: [w.f1], id="poucos-sabores"),
        pytest.param(lambda w: [w.f1, w.f2, w.f3], id="sabores-demais"),
        pytest.param(lambda w: [], id="nenhum-sabor"),
    ],
)
def test_sabores_invalidos_400(api, world, flavors):
    api.rejected(order(world, pizza_item(world.sz1, 2, flavors(world))), 400, "ORDER_INVALID")


def test_sem_flavor_ids_400(api, world):
    item = {"productId": f"pizza-size-{sid(world.sz1)}-flavors-2", "quantity": 1}
    body = api.rejected(order(world, item), 400, "ORDER_INVALID")
    assert body["error"] == "Selecione exatamente 2 sabor(es) distintos."


def test_sabor_repetido_com_caixa_diferente_conta_como_repetido(api, world):
    item = pizza_item(world.sz1, 2, [world.f1, world.f1])
    item["flavorIds"][1] = item["flavorIds"][1].upper()
    api.rejected(order(world, item), 400, "ORDER_INVALID")


@pytest.mark.parametrize(
    ("size", "qty", "flavors"),
    [
        pytest.param("sz2", 2, ["f4", "f4"], id="qtd-nao-permitida-pelo-tamanho"),
        pytest.param("sz1", 0, [], id="zero-sabores"),
        pytest.param("sz1", 99, ["f1"], id="99-sabores"),
        pytest.param("sz_off", 1, ["f1"], id="tamanho-indisponivel"),
        pytest.param("sz_other", 1, ["f1"], id="tamanho-de-outra-loja"),
    ],
)
def test_tamanho_ou_quantidade_de_sabores_invalidos_400(api, world, size, qty, flavors):
    chosen = [getattr(world, f) for f in flavors]
    api.rejected(order(world, pizza_item(getattr(world, size), qty, chosen)), 400, "ORDER_INVALID")


@pytest.mark.parametrize(
    "product_id",
    [
        "pizza-size-sz-1-flavors-1",
        "pizza-size-",
        "pizza-size-flavors-1",
        "pizza-size-00000000-0000-0000-0000-000000000000-flavors-1",  # tamanho inexistente
        "pizza-size-00000000-0000-0000-0000-000000000000-flavors-123",
        "pizza-size-00000000-0000-0000-0000-000000000000-flavors-x",
        "PIZZA-SIZE-00000000-0000-0000-0000-000000000000-flavors-1",
    ],
)
def test_id_sintetico_malformado_ou_inexistente_400(api, world, product_id):
    api.rejected(order(world, {"productId": product_id, "quantity": 1, "flavorIds": []}), 400)


def test_sabor_sem_preco_para_o_tamanho_e_indisponivel_400(api, world):
    # Desvio consciente do backend antigo (que contava 0): sem preco cadastrado nao se vende.
    PizzaFlavorPrice.objects.filter(flavor=world.f1, size=world.sz1).delete()
    body = api.rejected(order(world, pizza_item(world.sz1, 1, [world.f1])), 400, "ORDER_INVALID")
    assert body["error"] == "Sabor indisponível neste tamanho."
    assert not Order.objects.exists()


def test_sabor_com_preco_zero_conta_zero(api, world):
    PizzaFlavorPrice.objects.filter(flavor=world.f1).update(price_cents=0)
    api.ok(order(world, pizza_item(world.sz1, 1, [world.f1])), 3000)


def test_tamanho_so_com_um_sabor_permitido_rejeita_dois(api, world):
    type(world.sz1).objects.filter(pk=world.sz1.pk).update(available_flavor_quantities=[1])
    api.ok(order(world, pizza_item(world.sz1, 1, [world.f1])))
    api.rejected(order(world, pizza_item(world.sz1, 2, [world.f1, world.f2])), 400)


def test_complemento_de_produto_comum_em_pizza_400(api, world):
    item = pizza_item(
        world.sz1, 1, [world.f1],
        complements=[{"id": sid(world.cmp_only_a), "options": [{"name": "Gelo", "quantity": 1}]}],
    )  # fmt: skip
    api.rejected(order(world, item), 400, "ORDER_INVALID")


def test_pizza_nao_depende_de_categoria(api, world):
    world.cat1.available = False
    world.cat1.save()
    world.cat2.available = False
    world.cat2.save()
    api.ok(order(world, pizza_item(world.sz1, 1, [world.f1])))


def test_mesmo_item_de_pizza_repetido_soma_dois_itens(api, world):
    item = pizza_item(world.sz1, 1, [world.f1])
    api.ok(order(world, item, item), (3000 + 1001) * 2)


def test_sabor_de_outra_loja_400(api, world):
    from tests.factories import PizzaFlavorFactory, PizzaFlavorPriceFactory

    pizza = world.sz_other.pizza
    foreign = PizzaFlavorFactory(pizza=pizza)
    PizzaFlavorPriceFactory(flavor=foreign, size=world.sz_other)
    api.rejected(order(world, pizza_item(world.sz1, 1, [foreign])), 400, "ORDER_INVALID")


# --- D7: Pizza.available=false desliga a pizza inteira (tamanhos e sabores) ----------------------


@pytest.fixture
def pizza_off(world):
    world.pz1.available = False
    world.pz1.save()
    return world


def test_d7_pizza_desligada_rejeita_pedido_mesmo_com_tamanho_e_sabores_disponiveis(api, pizza_off):
    w = pizza_off
    assert w.sz1.available and w.f1.available
    body = api.rejected(order(w, pizza_item(w.sz1, 1, [w.f1])), 400, "ORDER_INVALID")
    assert body["error"] == "Pizza inexistente ou indisponível."


def test_d7_pizza_desligada_nao_afeta_outra_pizza_nem_produtos(api, pizza_off):
    w = pizza_off
    api.ok(order(w, pizza_item(w.sz2, 1, [w.f4])), 2000 + 500)
    api.ok(base_order(w), 2500)


def test_d7_religar_a_pizza_volta_a_aceitar(api, pizza_off):
    w = pizza_off
    api.rejected(order(w, pizza_item(w.sz1, 1, [w.f1])), 400)
    w.pz1.available = True
    w.pz1.save()
    api.ok(order(w, pizza_item(w.sz1, 1, [w.f1])), 4001)


def test_d7_pizza_desligada_tem_precedencia_sobre_complementos_invalidos(api, pizza_off):
    w = pizza_off
    item = pizza_item(
        w.sz1,
        1,
        [w.f1],
        complements=[{"id": sid(w.cmp_only_a), "options": [{"name": "Gelo", "quantity": 1}]}],
    )
    body = api.rejected(order(w, item), 400)
    assert body["error"] == "Pizza inexistente ou indisponível."


def test_complemento_obrigatorio_do_sanduiche_segue_funcionando(api, world):
    item = {
        "productId": sid(world.prod_b),
        "quantity": 1,
        "complements": sandwich_complements(world),
    }
    api.ok(order(world, item), 2200)
