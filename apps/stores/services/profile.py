from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from django.db import transaction

from apps.stores.models import OpeningHour, ScheduledPause, Store

DEFAULT_SLUG = "loja"
_SLUG_SUFFIX_LEN = 7  # "-" + 6 hex
_SLUG_MAX_LEN = 80


def slugify_store_name(name: str) -> str:
    """NFD sem acento, [a-z0-9-], espacos viram "-"; vazio -> "loja"."""
    text = unicodedata.normalize("NFD", name)
    text = re.sub(r"[\u0300-\u036f]", "", text).lower().strip()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"-+", "-", text).strip("-")
    # Deixa folga para o sufixo de colisao dentro do max_length da coluna.
    text = text[: _SLUG_MAX_LEN - _SLUG_SUFFIX_LEN].strip("-")
    return text or DEFAULT_SLUG


def generate_public_slug(restaurant_name: str, store_id: uuid.UUID) -> str:
    """Slug unico para a loja `store_id`. Colisao -> `{base}-{store_id.hex[:6]}`.

    So deve ser usado na criacao (o slug e imutavel depois). A unicidade final e garantida pelo
    UNIQUE do banco (quem cria a loja trata a corrida).
    """
    base = slugify_store_name(restaurant_name)
    if Store.objects.filter(public_slug=base).exclude(pk=store_id).exists():
        return f"{base}-{store_id.hex[:6]}"
    return base


def update_store_profile(store: Store, data: Mapping[str, Any]) -> Store:
    """Atualiza SO os campos de perfil. `public_slug`, `owner` e datas nunca vem do cliente.

    Campos de texto ausentes viram "" (comportamento do upsert legado). `closed_for_today`:
    ausente = mantem, None = limpa, `{"resume_at": dt}` = fecha ate dt.
    """
    store.restaurant_name = data["restaurant_name"]
    for field in ("logo_url", "description", "phone", "address"):
        setattr(store, field, data.get(field, ""))
    fields = ["restaurant_name", "logo_url", "description", "phone", "address", "updated_at"]
    if "closed_for_today" in data:
        closed = data["closed_for_today"]
        store.closed_for_today_until = None if closed is None else closed["resume_at"]
        fields.append("closed_for_today_until")
    store.save(update_fields=fields)
    return store


def _lock_store(store: Store) -> None:
    """Serializa substituicoes concorrentes da mesma loja (precisa estar em transaction)."""
    Store.objects.select_for_update().only("pk").get(pk=store.pk)


@transaction.atomic
def replace_opening_hours(store: Store, ranges: Sequence[Mapping[str, Any]]) -> Store:
    """Substituicao total dos horarios de funcionamento."""
    _lock_store(store)
    OpeningHour.objects.filter(store=store).delete()
    OpeningHour.objects.bulk_create(
        OpeningHour(
            store=store,
            day_of_week=r["day_of_week"],
            start_time=r["start_time"],
            end_time=r["end_time"],
        )
        for r in ranges
    )
    store.save(update_fields=["updated_at"])
    return store


@transaction.atomic
def replace_scheduled_pauses(store: Store, pauses: Sequence[Mapping[str, Any]]) -> Store:
    """Substituicao total das pausas agendadas (inicio > fim ja foi barrado pelo serializer)."""
    _lock_store(store)
    ScheduledPause.objects.filter(store=store).delete()
    ScheduledPause.objects.bulk_create(
        ScheduledPause(
            store=store,
            start_date=p["start_date"],
            start_time=p["start_time"],
            end_date=p["end_date"],
            end_time=p["end_time"],
        )
        for p in pauses
    )
    store.save(update_fields=["updated_at"])
    return store
