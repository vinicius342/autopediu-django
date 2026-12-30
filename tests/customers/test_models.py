import pytest

from apps.customers.models import Address, Customer
from tests.factories import AddressFactory, CustomerFactory, StoreFactory
from tests.utils import db_rejects

pytestmark = pytest.mark.django_db


def test_mesmo_telefone_em_lojas_diferentes_passa():
    CustomerFactory(phone_number="11999998888")
    CustomerFactory(phone_number="11999998888")
    assert Customer.objects.filter(phone_number="11999998888").count() == 2


def test_mesmo_telefone_na_mesma_loja_falha():
    store = StoreFactory()
    CustomerFactory(store=store, phone_number="11999998888")
    with db_rejects():
        CustomerFactory(store=store, phone_number="11999998888")


@pytest.mark.parametrize("phone", ["1199998888", "11999998888", "5511999998888"])
def test_telefone_valido(phone):
    assert CustomerFactory(phone_number=phone).pk


@pytest.mark.parametrize(
    "phone",
    ["119999888", "11 99999-8888", "abcdefghijk", "1199999888a", ""],
)
def test_telefone_invalido_barrado_pelo_banco(phone):
    with db_rejects():
        CustomerFactory(phone_number=phone)


def test_nome_pode_ser_nulo():
    customer = CustomerFactory(name=None)
    customer.refresh_from_db()
    assert customer.name is None
    assert str(customer) == customer.phone_number


def test_apagar_cliente_apaga_enderecos():
    address = AddressFactory()
    address.customer.delete()
    assert not Address.objects.exists()


def test_apagar_loja_apaga_clientes():
    customer = CustomerFactory()
    customer.store.delete()
    assert not Customer.objects.exists()


def test_endereco_campos_opcionais_tem_default_vazio():
    address = AddressFactory()
    assert address.complement == ""
    assert address.reference_point == ""
    assert address.postal_code == ""
    assert str(address) == "Rua das Flores, 100 - Centro"
