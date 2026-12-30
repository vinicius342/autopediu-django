from __future__ import annotations

import datetime as dt

from django.conf import settings

from apps.billing.dates import add_months, cycle_for_month
from apps.billing.models import Subscription, SubscriptionStatus
from apps.stores.models import Store


def create_trial_subscription(store: Store, today: dt.date) -> Subscription:
    """Assinatura em trial da loja recem-criada (regra do antigo trigger de criacao de loja).

    Preco = `BILLING_PRICE_CENTS`; trial termina `TRIAL_PERIOD_MONTHS` meses depois de `today`;
    o ciclo e o mes corrente. Idempotente: se ja existe assinatura, devolve a existente.
    """
    cycle = cycle_for_month(today)
    subscription, _ = Subscription.objects.get_or_create(
        store=store,
        defaults={
            "plan": "basic",
            "price_cents": settings.BILLING_PRICE_CENTS,
            "status": SubscriptionStatus.ACTIVE,
            "is_trial": True,
            "trial_ends_at": add_months(today, settings.TRIAL_PERIOD_MONTHS),
            "current_period_start": cycle.current_period_start,
            "current_period_end": cycle.current_period_end,
            "next_billing_date": cycle.next_billing_date,
        },
    )
    return subscription
