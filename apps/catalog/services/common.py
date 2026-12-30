from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.db import models
from django.http import Http404
from rest_framework.exceptions import ValidationError


def apply_update[M: models.Model](
    instance: M, data: Mapping[str, Any], fields: tuple[str, ...]
) -> M:
    """Aplica so os campos da whitelist presentes em `data` e salva apenas eles."""
    changed = [f for f in fields if f in data]
    for field in changed:
        setattr(instance, field, data[field])
    if changed:
        instance.save(update_fields=[*changed, "updated_at"])
    return instance


def invalid(field: str, message: str) -> ValidationError:
    """400 VALIDATION_ERROR ligado a um campo do corpo."""
    return ValidationError({field: [message]})


def lock_pizza(pizza: Any) -> None:
    """Trava a linha da pizza ate o fim da transacao (evita filho orfao se ela for apagada)."""
    if not type(pizza).objects.select_for_update().filter(pk=pizza.pk).exists():
        raise Http404
