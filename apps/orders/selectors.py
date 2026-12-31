"""Leituras de pedidos e dos dados que o preco do pedido consulta."""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, datetime, time, timedelta
from uuid import UUID

from django.db.models import Prefetch, QuerySet

from apps.catalog.models import Category, PizzaFlavor, PizzaFlavorPrice, PizzaSize, Product
from apps.customers.models import Address, Customer
from apps.stores.models import DeliveryNeighborhood, Store
from apps.stores.services.availability import STORE_TIME_ZONE

from .models import Order, OrderItem

# Sobreposicao do feed de polling: um commit que comecou antes do cursor pode ficar visivel
# depois dele; reler os ultimos segundos evita perder a mudanca (o cliente deduplica por id).
CHANGES_OVERLAP_SECONDS = 5


# --- Leituras para precificar o pedido (sempre escopadas pela loja) -----------------------------


def products_by_id(store_id: UUID, ids: Collection[UUID]) -> dict[UUID, Product]:
    queryset = Product.objects.filter(pk__in=ids, store_id=store_id).select_related("category")
    return {p.pk: p for p in queryset}


def pizza_sizes_by_id(store_id: UUID, ids: Collection[UUID]) -> dict[UUID, PizzaSize]:
    queryset = PizzaSize.objects.filter(pk__in=ids, store_id=store_id).select_related("pizza")
    return {s.pk: s for s in queryset}


def flavors_by_id(store_id: UUID, ids: Collection[UUID]) -> dict[UUID, PizzaFlavor]:
    return {f.pk: f for f in PizzaFlavor.objects.filter(pk__in=ids, store_id=store_id)}


def flavor_prices(
    flavor_ids: Collection[UUID], size_ids: Collection[UUID]
) -> dict[tuple[UUID, UUID], int]:
    """Preco por (sabor, tamanho); par sem preco cadastrado nao aparece (sabor indisponivel)."""
    rows = PizzaFlavorPrice.objects.filter(
        flavor_id__in=flavor_ids, size_id__in=size_ids
    ).values_list("flavor_id", "size_id", "price_cents")
    return {(flavor, size): price for flavor, size, price in rows}


def find_store_customer(store_id: UUID, customer_id: UUID) -> Customer | None:
    return Customer.objects.filter(pk=customer_id, store_id=store_id).first()


def find_customer_address(customer: Customer, address_id: UUID) -> Address | None:
    return Address.objects.filter(pk=address_id, customer=customer).first()


def find_neighborhood(
    store_id: UUID, city_key: str, district_key: str
) -> DeliveryNeighborhood | None:
    """Bairro da area de entrega casado por `name_key` (NFC + strip + lower, sem tirar acento)."""
    return DeliveryNeighborhood.objects.filter(
        city__store_id=store_id, city__name_key=city_key, name_key=district_key
    ).first()


def category_of(product: Product, store_id: UUID) -> Category | None:
    """Categoria do produto se for da mesma loja (senao e tratada como inexistente)."""
    category = product.category
    return category if category.store_id == store_id else None


# --- Pedidos ----------------------------------------------------------------------------------


def order_queryset() -> QuerySet[Order]:
    """Pedidos nao removidos com os itens ja carregados (ordem de `position`)."""
    return Order.objects.filter(deleted_at__isnull=True).prefetch_related(
        Prefetch("items", queryset=OrderItem.objects.order_by("position", "id"))
    )


def find_order_by_request_id(store_id: UUID, client_request_id: str) -> Order | None:
    """Pedido da idempotencia (inclui removidos: a UNIQUE continua valendo para eles)."""
    return (
        Order.objects.filter(store_id=store_id, client_request_id=client_request_id)
        .prefetch_related(Prefetch("items", queryset=OrderItem.objects.order_by("position", "id")))
        .first()
    )


def customer_orders(store_id: UUID, customer_id: UUID, limit: int = 100) -> list[Order]:
    """Pedidos do cliente NESTA loja, do mais recente ao mais antigo."""
    queryset = order_queryset().filter(store_id=store_id, customer_id=customer_id)
    return list(queryset.order_by("-created_at", "-id")[:limit])


def store_day_bounds(day: date) -> tuple[datetime, datetime]:
    """[00:00 do dia, 00:00 do dia seguinte) no fuso da loja."""
    start = datetime.combine(day, time.min, tzinfo=STORE_TIME_ZONE)
    return start, datetime.combine(day + timedelta(days=1), time.min, tzinfo=STORE_TIME_ZONE)


def store_orders_between(store: Store, first_day: date, last_day: date) -> QuerySet[Order]:
    """Pedidos criados de `first_day` a `last_day` (inclusive, fuso da loja), recentes antes."""
    start, _ = store_day_bounds(first_day)
    _, end = store_day_bounds(last_day)
    return (
        order_queryset()
        .filter(store=store, created_at__gte=start, created_at__lt=end)
        .order_by("-created_at", "-id")
    )


def store_orders_changed_since(store: Store, since: datetime) -> QuerySet[Order]:
    """Pedidos criados/alterados desde `since` (menos a sobreposicao do feed)."""
    floor = since - timedelta(seconds=CHANGES_OVERLAP_SECONDS)
    return order_queryset().filter(store=store, updated_at__gt=floor).order_by("updated_at", "id")


def store_deleted_order_ids_since(store: Store, since: datetime) -> list[UUID]:
    floor = since - timedelta(seconds=CHANGES_OVERLAP_SECONDS)
    return list(
        Order.objects.filter(store=store, deleted_at__gt=floor)
        .order_by("deleted_at", "id")
        .values_list("pk", flat=True)
    )


def get_order(order_id: UUID) -> Order:
    """Pedido (qualquer estado) com itens carregados, para serializar apos criar/atualizar."""
    return (
        Order.objects.prefetch_related(
            Prefetch("items", queryset=OrderItem.objects.order_by("position", "id"))
        )
    ).get(pk=order_id)
