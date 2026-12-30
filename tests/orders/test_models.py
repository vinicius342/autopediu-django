import pytest
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError

from apps.catalog.models import Product
from apps.orders.models import Order, OrderItem
from tests.factories import (
    AddressFactory,
    CustomerFactory,
    OrderFactory,
    OrderItemFactory,
    PizzaSizeFactory,
    ProductFactory,
    StoreFactory,
)
from tests.utils import db_rejects

pytestmark = pytest.mark.django_db


# --- Idempotencia --------------------------------------------------------------------------


def test_client_request_id_repetido_na_mesma_loja_falha():
    order = OrderFactory(client_request_id="req-abcdef12")
    with db_rejects():
        OrderFactory(store=order.store, client_request_id="req-abcdef12")


def test_client_request_id_em_lojas_diferentes_passa():
    OrderFactory(client_request_id="req-abcdef12")
    OrderFactory(client_request_id="req-abcdef12")
    assert Order.objects.filter(client_request_id="req-abcdef12").count() == 2


def test_client_request_id_nulo_pode_repetir():
    store = StoreFactory()
    OrderFactory(store=store, client_request_id=None)
    OrderFactory(store=store, client_request_id=None)
    assert Order.objects.filter(store=store).count() == 2


@pytest.mark.parametrize("value", ["short", "com espaco!", "acentuaçao1"])
def test_client_request_id_formato_invalido_barrado(value):
    with db_rejects():
        OrderFactory(client_request_id=value)


@pytest.mark.parametrize("value", ["abcdefgh", "A_b-c_d-1234", "x" * 64])
def test_client_request_id_formato_valido(value):
    assert OrderFactory(client_request_id=value).pk


# --- Dinheiro ------------------------------------------------------------------------------


def test_total_deve_ser_itens_mais_frete():
    assert OrderFactory(items_total_cents=2500, delivery_fee_cents=500, total_cents=3000).pk
    with db_rejects():
        OrderFactory(items_total_cents=2500, delivery_fee_cents=500, total_cents=2500)


@pytest.mark.parametrize("field", ["items_total_cents", "delivery_fee_cents"])
def test_valores_negativos_barrados(field):
    # mantem a soma consistente para isolar o CHECK >= 0
    kwargs = {"items_total_cents": 100, "delivery_fee_cents": 0, "total_cents": 100}
    kwargs[field] = -50
    kwargs["total_cents"] = kwargs["items_total_cents"] + kwargs["delivery_fee_cents"]
    with db_rejects():
        OrderFactory(**kwargs)


def test_total_negativo_barrado():
    with db_rejects():
        OrderFactory(items_total_cents=-100, delivery_fee_cents=0, total_cents=-100)


def test_pedido_gratis_e_permitido():
    assert OrderFactory(items_total_cents=0, delivery_fee_cents=0, total_cents=0).pk


@pytest.mark.parametrize(
    ("field", "value"),
    [("status", "done"), ("delivery_type", "drone"), ("payment_method", "boleto")],
)
def test_valores_fora_das_choices_barrados(field, value):
    with db_rejects():
        OrderFactory(**{field: value})


@pytest.mark.parametrize("status", Order.Status.values)
def test_todos_os_status_validos(status):
    assert OrderFactory(status=status).status == status


def test_defaults_do_pedido():
    order = OrderFactory()
    assert order.status == Order.Status.PENDING
    assert order.production is False
    assert order.delivery is False
    assert order.deleted_at is None
    assert order.request_fingerprint is None
    assert order.pk.version == 4


# --- Relacionamentos -----------------------------------------------------------------------


def test_apagar_loja_com_pedido_e_protegido():
    order = OrderFactory()
    with pytest.raises(ProtectedError):
        order.store.delete()


def test_apagar_cliente_mantem_pedido_com_customer_nulo():
    order = OrderFactory()
    order.customer.delete()
    order.refresh_from_db()
    assert order.customer_id is None


def test_apagar_endereco_mantem_pedido():
    address = AddressFactory()
    order = OrderFactory(store=address.customer.store, customer=address.customer, address=address)
    address.delete()
    order.refresh_from_db()
    assert order.address_id is None


def test_clean_cliente_de_outra_loja():
    order = OrderFactory.build(store=StoreFactory(), customer=CustomerFactory())
    with pytest.raises(ValidationError) as exc:
        order.clean()
    assert "customer" in exc.value.message_dict


def test_clean_endereco_de_outro_cliente():
    customer = CustomerFactory()
    order = OrderFactory.build(store=customer.store, customer=customer, address=AddressFactory())
    with pytest.raises(ValidationError) as exc:
        order.clean()
    assert "address" in exc.value.message_dict


def test_clean_ok_e_formato_do_client_request_id():
    customer = CustomerFactory()
    address = AddressFactory(customer=customer)
    OrderFactory.build(store=customer.store, customer=customer, address=address).clean()
    with pytest.raises(ValidationError):
        OrderFactory.build(client_request_id="curto").clean()


def test_soft_delete_usa_deleted_at():
    from django.utils import timezone

    order = OrderFactory()
    order.deleted_at = timezone.now()
    order.save()
    assert Order.objects.filter(deleted_at__isnull=False).count() == 1


# --- Itens ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("qty", "ok"), [(1, True), (99, True), (0, False), (100, False)])
def test_item_quantidade_1_a_99(qty, ok):
    if ok:
        assert OrderItemFactory(quantity=qty).pk
    else:
        with db_rejects():
            OrderItemFactory(quantity=qty)


def test_item_valores_negativos_barrados():
    with db_rejects():
        OrderItemFactory(unit_price_cents=-1)
    with db_rejects():
        OrderItemFactory(total_cents=-1)


def test_item_defaults_json():
    item = OrderItemFactory()
    item.refresh_from_db()
    assert item.flavors == []
    assert item.complements == []
    assert item.observations == ""
    assert isinstance(item.pk, int)


def test_apagar_pedido_apaga_itens():
    item = OrderItemFactory()
    item.order.delete()
    assert not OrderItem.objects.exists()


def test_apagar_produto_e_tamanho_mantem_item_com_referencia_nula():
    product = ProductFactory()
    size = PizzaSizeFactory()
    item = OrderItemFactory(product=product, pizza_size=size, product_ref="pizza-size-x-flavors-1")
    product.delete()
    size.delete()
    item.refresh_from_db()
    assert item.product_id is None
    assert item.pizza_size_id is None
    assert item.product_ref == "pizza-size-x-flavors-1"
    assert not Product.objects.exists()


def test_item_guarda_snapshot_de_complementos():
    complements = [
        {
            "id": "c1",
            "name": "Extras",
            "options": [{"name": "Bacon", "priceCents": 300, "quantity": 2}],
        }
    ]
    item = OrderItemFactory(complements=complements, flavors=[{"id": "f1", "name": "Calabresa"}])
    item.refresh_from_db()
    assert item.complements == complements
    assert item.flavors[0]["name"] == "Calabresa"


def test_queryset_update_comum_nao_renova_updated_at():
    order = OrderFactory()
    before = order.updated_at
    Order.objects.filter(pk=order.pk).update(production=True)
    order.refresh_from_db()
    assert order.production is True
    assert order.updated_at == before  # armadilha documentada: update() ignora auto_now


def test_touch_update_renova_updated_at_e_aplica_os_campos():
    from django.utils import timezone

    order = OrderFactory()
    before = order.updated_at
    now = timezone.now()
    assert Order.objects.filter(pk=order.pk).touch_update(deleted_at=now, delivery=True) == 1
    order.refresh_from_db()
    assert order.deleted_at == now
    assert order.delivery is True
    assert order.updated_at > before
