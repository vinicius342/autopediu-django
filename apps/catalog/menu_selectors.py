"""Leitura agregada do cardapio publico: UMA estrutura com tudo que o autoatendimento precisa.

Reaproveita os selectors de catalogo, complementos e loja. O numero de queries e constante
(nao depende de quantos produtos/pizzas/complementos a loja tem): loja + horarios + pausas +
fatura, categorias, produtos, pizzas + tamanhos + sabores + precos, complementos + opcoes +
3 vinculos, settings, cidades + bairros.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from django.db.models import Prefetch

from apps.catalog import complement_selectors, selectors
from apps.catalog.models import Category, Complement, Pizza, Product
from apps.stores import selectors as store_selectors
from apps.stores.models import DeliveryCity, Store, StoreSettings


@dataclass(frozen=True)
class PublicMenu:
    store: Store
    categories: list[Category]
    products: list[Product]
    pizzas: list[Pizza]  # com `sizes` e `flavors` (com `prices`) ja carregados
    complements: list[Complement]
    settings: StoreSettings
    delivery_cities: list[DeliveryCity]


def public_menu(store_id: uuid.UUID) -> PublicMenu | None:
    """Cardapio publico da loja, ou None se a loja nao existe. Itens indisponiveis vem com
    `available=false` (o cliente filtra), como nas rotas publicas individuais."""
    store = store_selectors.store_profile_queryset().filter(pk=store_id).first()
    if store is None:
        return None
    pizzas: Any = (
        selectors.public_pizzas(store)
        .prefetch_related(
            Prefetch("sizes", queryset=selectors.pizza_size_queryset()),
            Prefetch("flavors", queryset=selectors.pizza_flavor_queryset()),
        )
        .all()
    )
    return PublicMenu(
        store=store,
        categories=list(selectors.public_categories(store)),
        products=list(selectors.public_products(store)),
        pizzas=list(pizzas),
        complements=list(complement_selectors.store_complements(store.pk)),
        settings=store_selectors.get_store_settings(store),
        delivery_cities=list(store_selectors.delivery_cities(store)),
    )
