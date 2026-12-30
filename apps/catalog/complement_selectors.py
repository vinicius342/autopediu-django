"""Leituras de complementos (queries com prefetch constante, sem N+1)."""

from __future__ import annotations

import uuid

from django.db.models import Prefetch, QuerySet

from .models import Category, Complement, ComplementOption, Pizza, Product


def complement_queryset(store_id: uuid.UUID | None = None) -> QuerySet[Complement]:
    """Complementos com opcoes (ordenadas) e ids dos vinculos ja carregados: 5 queries fixas,
    qualquer que seja o numero de complementos. Com `store_id`, os vinculos so trazem alvos
    dessa loja (defesa contra vinculo cruzado gravado direto no banco)."""
    scope: dict[str, uuid.UUID] = {"store_id": store_id} if store_id is not None else {}
    return Complement.objects.prefetch_related(
        Prefetch(
            "options",
            queryset=ComplementOption.objects.order_by("position", "id"),
        ),
        Prefetch("categories", queryset=Category.objects.filter(**scope).only("id")),
        Prefetch("products", queryset=Product.objects.filter(**scope).only("id")),
        Prefetch("pizzas", queryset=Pizza.objects.filter(**scope).only("id")),
    )


def store_complements(
    store_id: uuid.UUID,
    *,
    product_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    pizza_id: uuid.UUID | None = None,
) -> QuerySet[Complement]:
    """Complementos da loja, opcionalmente vinculados ao produto/categoria/pizza informados
    (filtros combinam com AND). Ids de outra loja simplesmente nao casam."""
    queryset = complement_queryset(store_id).filter(store_id=store_id)
    if product_id is not None:
        queryset = queryset.filter(products=product_id)
    if category_id is not None:
        queryset = queryset.filter(categories=category_id)
    if pizza_id is not None:
        queryset = queryset.filter(pizzas=pizza_id)
    return queryset.order_by("name", "id")
