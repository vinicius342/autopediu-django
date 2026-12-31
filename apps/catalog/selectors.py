"""Leituras do catalogo. Os querysets NAO filtram por loja: o filtro e feito por quem chama
(`StoreScopedMixin` nas views privadas, `store=` nas funcoes publicas)."""

from __future__ import annotations

from uuid import UUID

from django.db.models import QuerySet

from apps.catalog.models import Category, Pizza, PizzaFlavor, PizzaSize, Product
from apps.stores.models import Store


def category_queryset() -> QuerySet[Category]:
    return Category.objects.order_by("sort_order", "created_at", "id")


def product_queryset() -> QuerySet[Product]:
    return Product.objects.order_by("created_at", "id")


def pizza_queryset() -> QuerySet[Pizza]:
    return Pizza.objects.order_by("sort_order", "created_at", "id")


def pizza_size_queryset() -> QuerySet[PizzaSize]:
    return PizzaSize.objects.order_by("price_cents", "created_at", "id")


def pizza_flavor_queryset() -> QuerySet[PizzaFlavor]:
    """Sabores com os precos por tamanho (`pricesBySizeId`) em 1 query extra, sem N+1."""
    return PizzaFlavor.objects.prefetch_related("prices").order_by("created_at", "id")


def get_public_store(store_id: UUID) -> Store | None:
    return Store.objects.filter(pk=store_id).only("pk").first()


def public_categories(store: Store) -> QuerySet[Category]:
    return category_queryset().filter(store=store)


def public_products(store: Store) -> QuerySet[Product]:
    return product_queryset().filter(store=store)


def public_pizzas(store: Store) -> QuerySet[Pizza]:
    return pizza_queryset().filter(store=store)


def public_pizza_sizes(store: Store, pizza_id: UUID) -> QuerySet[PizzaSize]:
    return pizza_size_queryset().filter(store=store, pizza_id=pizza_id).select_related("pizza")


def public_pizza_flavors(store: Store, pizza_id: UUID) -> QuerySet[PizzaFlavor]:
    return pizza_flavor_queryset().filter(store=store, pizza_id=pizza_id).select_related("pizza")
