from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.db import transaction
from django.db.models import RestrictedError

from apps.catalog.models import Category, Product
from apps.core.exceptions import DomainError
from apps.stores.models import Store

from .common import apply_update

UPDATABLE = ("name", "description", "sort_order", "available", "available_days")
HAS_PRODUCTS_MESSAGE = (
    "A categoria possui produtos. Mova ou exclua os produtos antes, "
    "ou exclua a categoria junto com os produtos."
)


def create_category(store: Store, data: Mapping[str, Any]) -> Category:
    return Category.objects.create(store=store, **{k: v for k, v in data.items() if k in UPDATABLE})


def update_category(category: Category, data: Mapping[str, Any]) -> Category:
    return apply_update(category, data, UPDATABLE)


@transaction.atomic
def delete_category(category: Category, *, with_products: bool = False) -> None:
    """D8: categoria com produtos -> 409, a menos que `with_products` (apaga tudo na mesma
    transacao). A linha da categoria e travada para um produto novo nao entrar no meio."""
    locked = Category.objects.select_for_update().filter(pk=category.pk).first()
    if locked is None:  # apagada por outra requisicao
        return
    if with_products:
        Product.objects.filter(category=locked).delete()
    try:
        locked.delete()
    except RestrictedError as exc:
        raise DomainError("CATEGORY_HAS_PRODUCTS", HAS_PRODUCTS_MESSAGE, status_code=409) from exc
