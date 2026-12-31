from __future__ import annotations

from typing import Any

from django.db import IntegrityError, transaction
from rest_framework import status

from apps.core.exceptions import DomainError
from apps.customers import selectors
from apps.customers.models import Address, Customer
from apps.stores.models import Store

PHONE_IN_USE_MESSAGE = "Já existe um cliente com este telefone nesta loja."

ADDRESS_FIELDS = ("street", "number", "complement", "district", "reference_point", "city")
ADDRESS_ALL_FIELDS = (*ADDRESS_FIELDS, "postal_code")


def get_or_create_customer(
    store: Store, phone_number: str, name: str | None
) -> tuple[Customer, bool]:
    """Cliente por (loja, telefone): devolve o existente (sem alterar o nome) ou cria.

    Atomico contra a corrida: o UNIQUE (loja, telefone) decide e o perdedor le o vencedor.
    """
    existing = selectors.find_customer_by_phone(store.pk, phone_number)
    if existing is not None:
        return existing, False
    try:
        with transaction.atomic():
            return Customer.objects.create(
                store=store, phone_number=phone_number, name=name or None
            ), True
    except IntegrityError:
        winner = selectors.find_customer_by_phone(store.pk, phone_number)
        if winner is None:
            raise
        return winner, False


def update_customer(customer: Customer, data: dict[str, Any]) -> Customer:
    """Atualiza nome e/ou telefone (so campos presentes). Telefone ja usado por outro cliente
    da loja: 409."""
    update_fields = []
    if "name" in data:
        customer.name = data["name"]
        update_fields.append("name")
    if "phone_number" in data:
        customer.phone_number = data["phone_number"]
        update_fields.append("phone_number")
    try:
        with transaction.atomic():
            customer.save(update_fields=[*update_fields, "updated_at"])
    except IntegrityError:
        raise DomainError(
            "CUSTOMER_PHONE_IN_USE", PHONE_IN_USE_MESSAGE, status_code=status.HTTP_409_CONFLICT
        ) from None
    return customer


def create_address(customer: Customer, data: dict[str, Any]) -> Address:
    return Address.objects.create(
        customer=customer, **{key: data[key] for key in ADDRESS_ALL_FIELDS if key in data}
    )


def update_address(address: Address, data: dict[str, Any]) -> Address:
    """So campos da whitelist presentes em `data`; `id` e dono nunca mudam."""
    fields = [key for key in ADDRESS_ALL_FIELDS if key in data]
    for key in fields:
        setattr(address, key, data[key])
    address.save(update_fields=[*fields, "updated_at"])
    return address


def delete_address(address: Address) -> None:
    address.delete()
