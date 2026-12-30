"""Regras PURAS de disponibilidade (sem banco, sem relogio global).

Portadas de `storeAvailability.ts`: recebem os dados e `now` e avaliam no fuso da loja
(America/Sao_Paulo). Horarios invalidos nunca abrem a loja/pausa.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

STORE_TIME_ZONE = ZoneInfo("America/Sao_Paulo")

# Indice = dia da semana no padrao do front (0 = domingo).
DAY_KEYS = ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")

TimeLike = time | str | None


@dataclass(frozen=True, slots=True)
class OpeningRange:
    day_of_week: int  # 0 = domingo .. 6 = sabado
    start: TimeLike
    end: TimeLike


@dataclass(frozen=True, slots=True)
class PauseRange:
    start_date: date | None
    start_time: TimeLike
    end_date: date | None
    end_time: TimeLike


def to_store_time(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("`now` precisa ser um datetime com fuso (aware).")
    return now.astimezone(STORE_TIME_ZONE)


def local_day_and_minutes(now: datetime) -> tuple[int, int]:
    """(dia da semana com 0 = domingo, minutos desde 00:00) no fuso da loja."""
    local = to_store_time(now)
    return (local.weekday() + 1) % 7, local.hour * 60 + local.minute


def to_minutes(value: object) -> int:
    """`time` ou "HH:MM" -> minutos desde 00:00; invalido -> -1."""
    if isinstance(value, time):
        return value.hour * 60 + value.minute
    if not isinstance(value, str):
        return -1
    parts = value.strip().split(":")
    if len(parts) < 2:
        return -1
    try:
        hours, minutes = int(parts[0]), int(parts[1])
    except ValueError:
        return -1
    if not (0 <= hours <= 23 and 0 <= minutes <= 59):
        return -1
    return hours * 60 + minutes


def _in_range(minutes: int, start: int, end: int) -> bool:
    return start <= minutes < end


def is_store_open(
    opening_hours: Iterable[OpeningRange],
    now: datetime,
    closed_for_today_until: datetime | None = None,
) -> bool:
    """Loja aberta pelos horarios semanais (nao considera pausas agendadas).

    - `closed_for_today_until` no futuro (> now) = fechada manualmente;
    - sem horarios = fechada;
    - faixa `start <= end` vale no proprio dia (start inclusivo, end exclusivo; `start == end`
      nunca abre);
    - faixa `start > end` atravessa a meia-noite (vale tambem no dia seguinte ate `end`).
    """
    if closed_for_today_until is not None and now < closed_for_today_until:
        return False

    current_day, current_minutes = local_day_and_minutes(now)
    for rng in opening_hours:
        start, end = to_minutes(rng.start), to_minutes(rng.end)
        if start < 0 or end < 0 or not 0 <= rng.day_of_week <= 6:
            continue
        if start <= end:
            if rng.day_of_week == current_day and _in_range(current_minutes, start, end):
                return True
        elif (rng.day_of_week == current_day and current_minutes >= start) or (
            (rng.day_of_week + 1) % 7 == current_day and current_minutes < end
        ):
            return True
    return False


def _pause_instant(day: date | None, at: TimeLike) -> datetime | None:
    minutes = to_minutes(at)
    if day is None or minutes < 0:
        return None
    return datetime.combine(day, time(minutes // 60, minutes % 60), tzinfo=STORE_TIME_ZONE)


def is_paused(pauses: Iterable[PauseRange], now: datetime) -> bool:
    """Alguma pausa agendada ativa: `start <= now < end`, datas/horas no fuso da loja.

    Pausa com data/hora ausente ou invalida (ou com inicio depois do fim) e ignorada.
    """
    for pause in pauses:
        start = _pause_instant(pause.start_date, pause.start_time)
        end = _pause_instant(pause.end_date, pause.end_time)
        if start is None or end is None:
            continue
        if start <= now < end:
            return True
    return False


def is_accepting_orders(
    opening_hours: Iterable[OpeningRange],
    pauses: Iterable[PauseRange],
    now: datetime,
    closed_for_today_until: datetime | None = None,
) -> bool:
    """Aberta pelos horarios (e sem fechamento manual) e fora de qualquer pausa agendada."""
    return is_store_open(opening_hours, now, closed_for_today_until) and not is_paused(pauses, now)


def is_category_available_now(available_days: object, now: datetime) -> bool:
    """Disponibilidade de categoria (copia da regra do front, no fuso da loja).

    - sem `available_days` (nao-lista ou vazia) = disponivel;
    - dia ausente ou `enabled` diferente de `True` = indisponivel;
    - dia sem faixas validas = disponivel;
    - faixa `start > end` e avaliada no MESMO dia (`m >= start or m < end`), sem olhar o dia
      anterior: peculiaridade do front mantida de proposito.
    """
    if not isinstance(available_days, Sequence) or isinstance(available_days, str):
        return True
    if len(available_days) == 0:
        return True

    day_index, minutes = local_day_and_minutes(now)
    day_key = DAY_KEYS[day_index]
    day: Mapping[str, Any] | None = next(
        (d for d in available_days if isinstance(d, Mapping) and d.get("day") == day_key), None
    )
    if day is None or day.get("enabled") is not True:
        return False

    raw_ranges = day.get("time_ranges", day.get("timeRanges"))
    ranges = (
        raw_ranges if isinstance(raw_ranges, Sequence) and not isinstance(raw_ranges, str) else []
    )
    valid: list[tuple[int, int]] = []
    for rng in ranges:
        if not isinstance(rng, Mapping):
            continue
        start, end = to_minutes(rng.get("start")), to_minutes(rng.get("end"))
        if start >= 0 and end >= 0:
            valid.append((start, end))
    if not valid:
        return True

    return any(
        (start <= minutes < end) if start <= end else (minutes >= start or minutes < end)
        for start, end in valid
    )
