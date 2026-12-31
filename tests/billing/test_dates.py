import datetime as dt

import pytest

from apps.billing.dates import add_months, cycle_for_month
from apps.billing.services.subscription import create_trial_subscription
from tests.factories import StoreFactory

D = dt.date


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (D(2026, 1, 31), 1, D(2026, 2, 28)),
        (D(2028, 1, 31), 1, D(2028, 2, 29)),
        (D(2026, 11, 30), 3, D(2027, 2, 28)),
        (D(2026, 12, 15), 1, D(2027, 1, 15)),
        (D(2026, 1, 15), -1, D(2025, 12, 15)),
        (D(2026, 3, 31), -1, D(2026, 2, 28)),
        (D(2026, 5, 10), 0, D(2026, 5, 10)),
        (D(2026, 1, 1), 24, D(2028, 1, 1)),
    ],
)
def test_add_months(start, months, expected):
    assert add_months(start, months) == expected


def test_cycle_for_month():
    cycle = cycle_for_month(D(2026, 12, 17))
    assert cycle == (D(2026, 12, 1), D(2027, 1, 1), D(2027, 1, 1))
    assert cycle_for_month(D(2026, 2, 28)).next_billing_date == D(2026, 3, 1)


def test_trial_idempotente(db):
    store = StoreFactory()
    first = create_trial_subscription(store, D(2026, 12, 30))
    second = create_trial_subscription(store, D(2027, 3, 1))
    assert first.pk == second.pk
    assert second.current_period_start == D(2026, 12, 1)
    assert first.trial_ends_at == D(2027, 3, 30)


@pytest.mark.parametrize(
    ("next_date", "today", "expected"),
    [
        # Ja no futuro: nao avanca.
        (D(2027, 1, 1), D(2026, 12, 31), (D(2026, 12, 1), D(2027, 1, 1), D(2027, 1, 1))),
        # Vence hoje: avanca um mes.
        (D(2027, 1, 1), D(2027, 1, 1), (D(2027, 1, 1), D(2027, 2, 1), D(2027, 2, 1))),
        # Catch-up de varios meses sem faturas extras.
        (D(2026, 9, 1), D(2026, 12, 15), (D(2026, 12, 1), D(2027, 1, 1), D(2027, 1, 1))),
        # Dia diferente de 1 e normalizado para o dia 1.
        (D(2026, 11, 20), D(2026, 11, 25), (D(2026, 11, 1), D(2026, 12, 1), D(2026, 12, 1))),
    ],
)
def test_advance_cycle_until_future(next_date, today, expected):
    from apps.billing.dates import advance_cycle_until_future

    cycle = advance_cycle_until_future(next_date, today)
    assert tuple(cycle) == expected
    # Idempotente: avancar de novo a partir do resultado nao muda nada.
    assert advance_cycle_until_future(cycle.next_billing_date, today) == cycle
