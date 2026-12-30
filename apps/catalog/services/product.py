from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.db import transaction

from apps.catalog.models import Category, Product
from apps.stores.models import Store

from .common import apply_update, invalid

UPDATABLE = ("name", "description", "price_cents", "available", "image_url", "category")
CATEGORY_MESSAGE = "Categoria não encontrada."


def _resolve_category(store: Store, data: Mapping[str, Any]) -> dict[str, Any]:
    """Troca `category_id` pela categoria DA LOJA (travada ate o fim da transacao)."""
    values = {k: v for k, v in data.items() if k != "category_id"}
    if "category_id" in data:
        category = (
            Category.objects.select_for_update().filter(store=store, pk=data["category_id"]).first()
        )
        if category is None:
            raise invalid("category_id", CATEGORY_MESSAGE)
        values["category"] = category
    return values


@transaction.atomic
def create_product(store: Store, data: Mapping[str, Any]) -> Product:
    values = _resolve_category(store, data)
    return Product.objects.create(
        store=store, **{k: v for k, v in values.items() if k in UPDATABLE}
    )


@transaction.atomic
def update_product(product: Product, data: Mapping[str, Any]) -> Product:
    return apply_update(product, _resolve_category(product.store, data), UPDATABLE)


def delete_product(product: Product) -> None:
    product.delete()
