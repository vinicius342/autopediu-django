import pytest
from django.core.exceptions import ValidationError
from django.db.models import RestrictedError

from apps.catalog.models import (
    Category,
    Complement,
    ComplementOption,
    Pizza,
    PizzaFlavor,
    PizzaSize,
    Product,
)
from apps.core.text import normalize_key
from tests.factories import (
    CategoryFactory,
    ComplementFactory,
    ComplementOptionFactory,
    PizzaFactory,
    PizzaFlavorFactory,
    PizzaFlavorPriceFactory,
    PizzaSizeFactory,
    ProductFactory,
    StoreFactory,
    make_world,
)
from tests.utils import db_rejects

pytestmark = pytest.mark.django_db


# --- Product / Category -------------------------------------------------------------------


def test_preco_do_produto_nao_negativo():
    assert ProductFactory(price_cents=0).pk
    with db_rejects():
        ProductFactory(price_cents=-1)


def test_categoria_com_produtos_nao_pode_ser_apagada():
    product = ProductFactory()
    with pytest.raises(RestrictedError):
        product.category.delete()
    with pytest.raises(RestrictedError):
        Category.objects.filter(pk=product.category_id).delete()
    assert Category.objects.filter(pk=product.category_id).exists()
    product.delete()
    product.category.delete()
    assert not Category.objects.exists()


def test_produto_em_categoria_de_outra_loja_falha_no_clean():
    product = ProductFactory.build(store=StoreFactory(), category=CategoryFactory())
    with pytest.raises(ValidationError) as exc:
        product.clean()
    assert "category" in exc.value.message_dict
    ProductFactory.build().clean()  # mesma loja: ok


# --- Pizza ---------------------------------------------------------------------------------


def test_pizza_size_default_de_sabores_e_um():
    size = PizzaSizeFactory()
    size.refresh_from_db()
    assert size.available_flavor_quantities == [1]


@pytest.mark.parametrize("qty", [[1], [1, 2, 3], [10], list(range(1, 11))])
def test_pizza_size_quantidades_validas(qty):
    assert PizzaSizeFactory(available_flavor_quantities=qty).pk


@pytest.mark.parametrize("qty", [[], [0], [11], [1, 2, 11], [1, 0]])
def test_pizza_size_quantidades_invalidas_barradas_pelo_banco(qty):
    with db_rejects():
        PizzaSizeFactory(available_flavor_quantities=qty)


def test_pizza_size_preco_nao_negativo():
    with db_rejects():
        PizzaSizeFactory(price_cents=-1)


def test_apagar_pizza_apaga_tamanhos_sabores_e_precos():
    flavor_price = PizzaFlavorPriceFactory()
    flavor_price.flavor.pizza.delete()
    assert not PizzaSize.objects.exists()
    assert not PizzaFlavor.objects.exists()


def test_preco_do_sabor_unico_por_tamanho_e_nao_negativo():
    price = PizzaFlavorPriceFactory()
    with db_rejects():
        PizzaFlavorPriceFactory(flavor=price.flavor, size=price.size)
    with db_rejects():
        PizzaFlavorPriceFactory(price_cents=-1)


def test_preco_do_sabor_exige_mesma_pizza_no_clean():
    flavor = PizzaFlavorFactory()
    other_size = PizzaSizeFactory()
    price = PizzaFlavorPriceFactory.build(flavor=flavor, size=other_size)
    with pytest.raises(ValidationError):
        price.clean()
    PizzaFlavorPriceFactory.build(flavor=flavor, size=PizzaSizeFactory(pizza=flavor.pizza)).clean()


def test_tamanho_e_sabor_de_pizza_de_outra_loja_falham_no_clean():
    pizza = PizzaFactory()
    other_store = StoreFactory()
    with pytest.raises(ValidationError):
        PizzaSizeFactory.build(pizza=pizza, store=other_store).clean()
    with pytest.raises(ValidationError):
        PizzaFlavorFactory.build(pizza=pizza, store=other_store).clean()
    PizzaSizeFactory.build(pizza=pizza).clean()
    PizzaFlavorFactory.build(pizza=pizza).clean()


# --- Complement ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("min_q", "max_q", "ok"),
    [
        (None, None, True),
        (0, 3, True),
        (2, 2, True),
        (None, 5, True),
        (1, None, True),
        (3, 2, False),
    ],
)
def test_complemento_min_menor_ou_igual_max(min_q, max_q, ok):
    if ok:
        assert ComplementFactory(min_quantity=min_q, max_quantity=max_q).pk
    else:
        with db_rejects():
            ComplementFactory(min_quantity=min_q, max_quantity=max_q)


def test_opcao_preco_nao_negativo():
    with db_rejects():
        ComplementOptionFactory(price_cents=-1)


def test_opcao_name_key_preenchido_no_save_nfc_strip_lower():
    option = ComplementOptionFactory(name="  CAFE\u0301 ")
    assert option.name_key == "café"


@pytest.mark.parametrize("dup", ["bacon", "BACON", "  Bacon  ", "Bacon "])
def test_opcao_nome_duplicado_no_complemento_falha(dup):
    complement = ComplementFactory()
    ComplementOptionFactory(complement=complement, name="Bacon")
    with db_rejects():
        ComplementOptionFactory(complement=complement, name=dup)


def test_opcao_nome_duplicado_em_nfd_falha():
    complement = ComplementFactory()
    ComplementOptionFactory(complement=complement, name="Caf\u00e9")
    with db_rejects():
        ComplementOptionFactory(complement=complement, name="Cafe\u0301")


def test_opcao_mesmo_nome_em_outro_complemento_passa():
    ComplementOptionFactory(name="Bacon")
    ComplementOptionFactory(name="Bacon")
    assert ComplementOption.objects.filter(name_key="bacon").count() == 2


def test_opcao_nome_vazio_pode_repetir():
    complement = ComplementFactory()
    ComplementOptionFactory(complement=complement, name="")
    ComplementOptionFactory(complement=complement, name="   ")
    assert ComplementOption.objects.filter(complement=complement, name_key="").count() == 2


def test_name_key_acompanha_name_em_save_com_update_fields():
    option = ComplementOptionFactory(name="Bacon")
    option.name = "Queijo"
    option.save(update_fields=["name"])
    option.refresh_from_db()
    assert option.name_key == "queijo"


def test_apagar_complemento_apaga_opcoes():
    option = ComplementOptionFactory()
    option.complement.delete()
    assert not ComplementOption.objects.exists()


def test_vinculos_m2m_tabelas_e_unicidade_do_par():
    from django.db import connection

    complement = ComplementFactory()
    product = ProductFactory(store=complement.store)
    category = product.category
    pizza = PizzaFactory(store=complement.store)
    complement.products.add(product, product)
    complement.categories.add(category)
    complement.pizzas.add(pizza)
    assert list(product.complements.all()) == [complement]
    assert complement.products.through._meta.db_table == "catalog_complement_products"
    assert complement.categories.through._meta.db_table == "catalog_complement_categories"
    assert complement.pizzas.through._meta.db_table == "catalog_complement_pizzas"
    assert "catalog_complement_products" in connection.introspection.table_names()
    through = complement.products.through
    with db_rejects():  # o banco barra o par duplicado (add() ja ignora silenciosamente)
        through.objects.create(complement=complement, product=product)


def test_apagar_produto_remove_o_vinculo_e_nao_o_complemento():
    complement = ComplementFactory()
    product = ProductFactory(store=complement.store)
    complement.products.add(product)
    through = complement.products.through
    product.delete()
    assert not through.objects.exists()
    assert Complement.objects.filter(pk=complement.pk).exists()


def test_apagar_pizza_remove_o_vinculo():
    complement = ComplementFactory()
    pizza = PizzaFactory(store=complement.store)
    complement.pizzas.add(pizza)
    pizza.delete()
    assert complement.pizzas.count() == 0


# --- Cascata da loja ----------------------------------------------------------------------


def test_apagar_loja_apaga_todo_o_catalogo_inclusive_produtos():
    world = make_world()
    world["subscription"].delete()  # Subscription cascateia; Invoice e Order e que protegem
    world["store"].delete()
    for model in (
        Category,
        Product,
        Pizza,
        PizzaSize,
        PizzaFlavor,
        Complement,
        ComplementOption,
    ):
        assert not model.objects.exists(), model


def test_opcao_bulk_create_sem_name_key_falha():
    complement = ComplementFactory()
    with db_rejects():
        ComplementOption.objects.bulk_create(
            [ComplementOption(complement=complement, name="Bacon", price_cents=0)]
        )


def test_opcao_bulk_create_com_name_key_ou_nome_em_branco_passa():
    complement = ComplementFactory()
    ComplementOption.objects.bulk_create(
        [
            ComplementOption(complement=complement, name="Bacon", name_key=normalize_key("Bacon")),
            ComplementOption(complement=complement, name="  ", name_key=""),
        ]
    )
    assert ComplementOption.objects.filter(complement=complement).count() == 2


def test_name_key_truncado_ao_tamanho_da_coluna():
    # "İ".lower() tem 2 caracteres: 120 deles viram 240, acima do varchar(120).
    option = ComplementOptionFactory(name="İ" * 120)
    option.refresh_from_db()
    assert len(option.name_key) == 120
