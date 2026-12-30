from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.db.models import QuerySet

from .permissions import StoreOwnerPermission

if TYPE_CHECKING:
    from apps.stores.models import Store


class StoreScopedMixin:
    """Base das views privadas: so o dono da loja acessa, e so os dados da propria loja.

    Combine com `GenericAPIView` (mixin primeiro). `get_queryset()` filtra sempre por
    `request.store`; com isso `get_object()` devolve 404 para objeto de outra loja.
    `store_field` e o caminho ate a loja no model (ex.: "store", "city__store").
    """

    permission_classes: Any = [StoreOwnerPermission]
    store_field = "store"

    @property
    def store(self) -> Store:
        store: Store = self.request.store  # type: ignore[attr-defined]
        return store

    def get_queryset(self) -> QuerySet[Any]:
        queryset: QuerySet[Any] = super().get_queryset()  # type: ignore[misc]
        return queryset.filter(**{self.store_field: self.store})
