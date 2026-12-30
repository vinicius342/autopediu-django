"""CRUD de complementos (escrita). Leitura em `apps.catalog.complement_selectors`.

Decisoes:
- `options` enviado SUBSTITUI as opcoes: as antigas sao apagadas e as novas criadas; um `id`
  enviado que pertence a este complemento e preservado, qualquer outro `id` e ignorado (nova
  opcao com id novo). Nomes sao gravados sem espacos nas pontas.
- Vinculos M2M (`linked*Ids`) substituem o conjunto quando o campo vem; todos precisam ser da
  mesma loja (senao 400, sem revelar se o id existe em outra loja).
- Dois PATCH simultaneos no mesmo complemento serializam pelo lock da linha.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from typing import Any

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound

from apps.catalog.models import Category, Complement, ComplementOption, Pizza, Product
from apps.core.text import normalize_key
from apps.stores.models import Store

from .complement_validation import (
    ComplementInvalidError,
    OptionData,
    duplicate_message,
    find_duplicate_option_name,
    parse_options,
)

MAX_LINKS = 200
SCALAR_FIELDS = (
    "name",
    "description",
    "required",
    "available",
    "min_quantity",
    "max_quantity",
    "is_global",
)
LINK_FIELDS = (
    ("linked_category_ids", "categories", Category),
    ("linked_product_ids", "products", Product),
    ("linked_pizza_ids", "pizzas", Pizza),
)
_LINK_ERROR = "Algum vínculo informado não existe nesta loja."
_RANGE_ERROR = "A quantidade mínima não pode ser maior que a máxima."
_NAME_KEY_LENGTH = 120
DUPLICATE_FALLBACK = "O complemento possui opções com o mesmo nome."


def _check_range(minimum: int | None, maximum: int | None) -> None:
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ComplementInvalidError(_RANGE_ERROR)


def _resolve_links(store_id: uuid.UUID, data: dict[str, Any]) -> dict[str, list[Any]]:
    """Carrega os alvos dos vinculos enviados, exigindo que sejam todos da loja."""
    resolved: dict[str, list[Any]] = {}
    for field, relation, model in LINK_FIELDS:
        if field not in data:
            continue
        ids = list(dict.fromkeys(data[field]))
        if len(ids) > MAX_LINKS:
            raise ComplementInvalidError(f"Envie no máximo {MAX_LINKS} vínculos por tipo.")
        # FOR NO KEY UPDATE: um DELETE concorrente do alvo espera esta transacao terminar.
        targets = (
            list(model.objects.select_for_update(no_key=True).filter(store_id=store_id, pk__in=ids))
            if ids
            else []
        )
        if len(targets) != len(ids):
            raise ComplementInvalidError(_LINK_ERROR)
        resolved[relation] = targets
    return resolved


def _replace_options(complement: Complement, options: Iterable[OptionData]) -> None:
    # So preserva ids que ja eram deste complemento.
    kept = set(complement.options.values_list("id", flat=True))
    complement.options.all().delete()
    used: set[uuid.UUID] = set()
    rows: list[ComplementOption] = []
    for position, option in enumerate(options):
        option_id = option.id if option.id in kept and option.id not in used else uuid.uuid4()
        used.add(option_id)
        rows.append(
            ComplementOption(
                id=option_id,
                complement=complement,
                name=option.name,
                # bulk_create nao chama save(): preenche a chave explicitamente.
                name_key=normalize_key(option.name, _NAME_KEY_LENGTH),
                price_cents=option.price_cents,
                available=option.available,
                position=position,
            )
        )
    ComplementOption.objects.bulk_create(rows)


def _persist(
    complement: Complement,
    data: dict[str, Any],
    options: list[OptionData] | None,
    links: dict[str, list[Any]],
) -> None:
    for field in SCALAR_FIELDS:
        if field in data:
            setattr(complement, field, data[field])
    _check_range(complement.min_quantity, complement.max_quantity)
    complement.save()
    if options is not None:
        _replace_options(complement, options)
    for relation, targets in links.items():
        getattr(complement, relation).set(targets)


def _integrity_to_domain(exc: IntegrityError, options: list[OptionData] | None) -> Exception:
    """Constraint do banco como garantia final (corrida entre requests)."""
    text = str(exc)
    if "uq_complement_option_name" in text:
        name = find_duplicate_option_name([o.name for o in options or []])
        message = duplicate_message(name) if name else DUPLICATE_FALLBACK
        return ComplementInvalidError(message)
    if re.search(r"catalog_complement_(pizzas|products|categories)", text):
        return ComplementInvalidError(_LINK_ERROR)  # alvo apagado entre a leitura e o commit
    if "ck_complement_min_lte_max" in text:
        return ComplementInvalidError(_RANGE_ERROR)
    return exc


def _write(
    complement: Complement, data: dict[str, Any], store_id: uuid.UUID, locked: bool = False
) -> Complement:
    options = parse_options(data["options"]) if "options" in data else None
    try:
        with transaction.atomic():
            if locked:
                # Serializa PATCH concorrentes: a escrita parte da linha TRAVADA (valores
                # atuais), nunca da copia lida antes do lock (evita lost update).
                fresh = Complement.objects.select_for_update().filter(pk=complement.pk).first()
                if fresh is None:  # apagado entre get_object e o lock
                    raise NotFound
                complement = fresh
            # Vinculos resolvidos dentro da transacao: alvo apagado em paralelo vira 400.
            links = _resolve_links(store_id, data)
            _persist(complement, data, options, links)
    except IntegrityError as exc:
        raise _integrity_to_domain(exc, options) from exc
    return complement


def create_complement(store: Store, data: dict[str, Any]) -> Complement:
    return _write(Complement(store=store), data, store.pk)


def update_complement(complement: Complement, data: dict[str, Any]) -> Complement:
    """`complement` ja deve ter sido carregado filtrando pela loja (get_object)."""
    return _write(complement, data, complement.store_id, locked=True)


def delete_complement(complement: Complement) -> None:
    complement.delete()  # ja apagado em paralelo: no-op (DELETE idempotente)


def unlink_category(complement: Complement, category_id: uuid.UUID) -> None:
    complement.categories.remove(category_id)  # type: ignore[arg-type]


def unlink_pizza(complement: Complement, pizza_id: uuid.UUID) -> None:
    complement.pizzas.remove(pizza_id)  # type: ignore[arg-type]
