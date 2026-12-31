import pytest
from django.db import IntegrityError

from apps.customers import selectors
from apps.customers.models import Customer
from apps.customers.services import customers as service
from tests.factories import CustomerFactory


def test_get_or_create_com_erro_de_integridade_sem_vencedor_e_propagado(db, store, monkeypatch):
    def boom(*args, **kwargs):
        raise IntegrityError("falha qualquer")

    monkeypatch.setattr(Customer.objects, "create", boom)
    with pytest.raises(IntegrityError):
        service.get_or_create_customer(store, "11999990001", None)


def test_get_or_create_perdedor_da_corrida_le_o_vencedor(db, store, monkeypatch):
    winner = CustomerFactory(store=store, phone_number="11999990001")
    calls = iter([None, winner])  # a 1a leitura ainda nao via o vencedor
    monkeypatch.setattr(selectors, "find_customer_by_phone", lambda *a, **k: next(calls))
    customer, created = service.get_or_create_customer(store, "11999990001", "Perdedor")
    assert customer == winner and created is False
