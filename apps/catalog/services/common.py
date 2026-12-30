from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.db import models, transaction
from django.http import Http404
from rest_framework.exceptions import ValidationError


def apply_update[M: models.Model](
    instance: M, data: Mapping[str, Any], fields: tuple[str, ...]
) -> M:
    """Aplica so os campos da whitelist presentes em `data` e salva apenas eles. Linha apagada
    em paralelo -> 404 (e nao o `DatabaseError` do save sem linhas afetadas)."""
    changed = [f for f in fields if f in data]
    for field in changed:
        setattr(instance, field, data[field])
    if changed:
        with transaction.atomic():
            lock_row(instance)
            instance.save(update_fields=[*changed, "updated_at"])
    return instance


def invalid(field: str, message: str) -> ValidationError:
    """400 VALIDATION_ERROR ligado a um campo do corpo."""
    return ValidationError({field: [message]})


def lock_row(instance: Any) -> None:
    """Trava a linha ate o fim da transacao; inexistente (apagada em paralelo) -> 404."""
    if not type(instance).objects.select_for_update().filter(pk=instance.pk).exists():
        raise Http404


def lock_pizza(pizza: Any) -> None:
    """Trava a linha da pizza ate o fim da transacao (evita filho orfao se ela for apagada)."""
    lock_row(pizza)
