"""Datas do ciclo de cobranca (porte de `billingDates.ts`): mensal, do dia 1 ao dia 1."""

from __future__ import annotations

import calendar
import datetime as dt
from typing import NamedTuple


class BillingCycle(NamedTuple):
    current_period_start: dt.date
    current_period_end: dt.date
    next_billing_date: dt.date


def add_months(date: dt.date, months: int) -> dt.date:
    """Soma meses (aceita negativo); dia inexistente no destino vira o ultimo dia do mes
    (31/01 + 1 mes = 28/02), sem vazar para o mes seguinte."""
    index = date.year * 12 + (date.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    last_day = calendar.monthrange(year, month)[1]
    return dt.date(year, month, min(date.day, last_day))


def cycle_for_month(date: dt.date) -> BillingCycle:
    """Ciclo cujo periodo e o mes de `date` (fim e proxima cobranca = dia 1 do mes seguinte)."""
    start = date.replace(day=1)
    next_start = add_months(start, 1)
    return BillingCycle(start, next_start, next_start)


def advance_cycle_until_future(next_billing_date: dt.date, today: dt.date) -> BillingCycle:
    """Avanca o ciclo mes a mes ate `next_billing_date > today` (catch-up sem faturas extras).

    Parte do dia 1 do mes de `next_billing_date`; idempotente (rodar de novo nao avanca mais).
    """
    next_date = next_billing_date.replace(day=1)
    while next_date <= today:
        next_date = add_months(next_date, 1)
    return BillingCycle(add_months(next_date, -1), next_date, next_date)
