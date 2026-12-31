from __future__ import annotations

from uuid import UUID

from django.db.models import QuerySet
from rest_framework.exceptions import NotFound

from .models import Address, Customer


def find_customer_by_phone(store_id: UUID, phone_number: str) -> Customer | None:
    return Customer.objects.filter(store_id=store_id, phone_number=phone_number).first()


def get_store_customer(store_id: UUID, customer_id: UUID) -> Customer:
    """Cliente da loja; de outra loja ou inexistente = 404 (mesma resposta)."""
    customer = Customer.objects.filter(pk=customer_id, store_id=store_id).first()
    if customer is None:
        raise NotFound("Cliente não encontrado.")
    return customer


def customer_addresses(customer: Customer) -> QuerySet[Address]:
    return Address.objects.filter(customer=customer).order_by("created_at", "id")


def get_customer_address(customer: Customer, address_id: UUID) -> Address:
    """Endereco do cliente; de outro cliente ou inexistente = 404."""
    address = Address.objects.filter(pk=address_id, customer=customer).first()
    if address is None:
        raise NotFound("Endereço não encontrado.")
    return address
