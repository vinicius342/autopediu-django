from __future__ import annotations

from django.db.models import Prefetch, QuerySet

from .models import (
    DeliveryCity,
    DeliveryNeighborhood,
    OpeningHour,
    ScheduledPause,
    Store,
    StoreSettings,
)
from .services.payment_rules import default_payment_methods, normalize_payment_methods


def store_profile_queryset() -> QuerySet[Store]:
    """Lojas com horarios e pausas ja carregados e ordenados (evita N+1 no serializer)."""
    return Store.objects.prefetch_related(
        Prefetch(
            "opening_hours",
            queryset=OpeningHour.objects.order_by("day_of_week", "start_time", "id"),
        ),
        Prefetch(
            "scheduled_pauses",
            queryset=ScheduledPause.objects.order_by("start_date", "start_time", "id"),
        ),
    )


def get_store_profile(store: Store) -> Store:
    return store_profile_queryset().get(pk=store.pk)


def get_store_settings(store: Store) -> StoreSettings:
    """Settings da loja; linha ausente = padroes (instancia NAO salva). `payment_methods` sai
    sempre normalizado."""
    settings = StoreSettings.objects.filter(store=store).first()
    if settings is None:
        settings = StoreSettings(
            store=store,
            payment_methods=default_payment_methods(),
        )
    settings.payment_methods = normalize_payment_methods(settings.payment_methods)
    return settings


def delivery_cities(store: Store) -> QuerySet[DeliveryCity]:
    """Cidades da loja (ordem de cadastro) com bairros ordenados."""
    return (
        DeliveryCity.objects.filter(store=store)
        .order_by("id")
        .prefetch_related(
            Prefetch("neighborhoods", queryset=DeliveryNeighborhood.objects.order_by("id"))
        )
    )
