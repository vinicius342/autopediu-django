from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from django.db import transaction

from apps.core.text import normalize_key
from apps.stores.models import DeliveryCity, DeliveryNeighborhood, Store

CITY_KEY_MAX = 100


@transaction.atomic
def replace_delivery_area(store: Store, cities: Sequence[Mapping[str, Any]]) -> None:
    """Substituicao total da area de entrega, em uma transacao.

    Usa `bulk_create`, que nao chama `save()`: o `name_key` e preenchido aqui. Nomes repetidos
    (mesma chave) ja foram barrados pelo serializer; o UNIQUE do banco e a rede de seguranca.
    """
    Store.objects.select_for_update().only("pk").get(pk=store.pk)
    DeliveryCity.objects.filter(store=store).delete()  # cascata para os bairros

    created = DeliveryCity.objects.bulk_create(
        DeliveryCity(store=store, name=c["name"], name_key=normalize_key(c["name"], CITY_KEY_MAX))
        for c in cities
    )
    DeliveryNeighborhood.objects.bulk_create(
        DeliveryNeighborhood(
            city=city,
            name=n["name"],
            name_key=normalize_key(n["name"], CITY_KEY_MAX),
            delivery_time_minutes=n["delivery_time_minutes"],
            delivery_fee_cents=n["delivery_fee_cents"],
        )
        for city, c in zip(created, cities, strict=True)
        for n in c["neighborhoods"]
    )
    store.save(update_fields=["updated_at"])
