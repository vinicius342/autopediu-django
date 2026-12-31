"""Jobs agendados do billing (porte de `generateBillingInvoicesDaily` e `expirePixInvoices`).

Disparados pelo `run_scheduled_jobs` (cron unico, D13) ou pelos comandos avulsos. Ambos sao
idempotentes: rodar de novo nao cria fatura nem avanca ciclo a mais.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.billing.dates import add_months, advance_cycle_until_future
from apps.billing.models import Invoice, InvoiceStatus, Subscription, SubscriptionStatus
from apps.billing.services.invoices import create_invoice, local_today

logger = logging.getLogger(__name__)

PIX_EXPIRY_LOOKBACK = dt.timedelta(days=7)
MAX_FAILED_LISTED = 50


def _process_subscription(
    subscription: Subscription, today: dt.date, now: dt.datetime, stats: dict[str, int]
) -> None:
    changed: list[str] = []
    if subscription.is_trial:
        if subscription.trial_ends_at is None or subscription.trial_ends_at > today:
            # Trial em curso, ou trial sem data (seguranca: nao cobra).
            stats["skipped"] += 1
            return
        # Fim do trial: reancora o ciclo no mes atual (a 1a fatura e do mes corrente).
        anchor = today.replace(day=1)
        subscription.is_trial = False
        subscription.current_period_start = add_months(anchor, -1)
        subscription.current_period_end = anchor
        subscription.next_billing_date = anchor
        changed += ["is_trial", "current_period_start", "current_period_end", "next_billing_date"]
        stats["trial_ended"] += 1

    next_date = subscription.next_billing_date
    if next_date > today or subscription.price_cents <= 0:
        if changed:
            subscription.save(update_fields=[*changed, "updated_at"])
        stats["skipped"] += 1
        return

    # No maximo UMA fatura; ciclo atrasado (catch-up) usa o mes corrente como referencia.
    reference = max(next_date, today.replace(day=1))
    _, created = create_invoice(subscription, reference, now=now)
    stats["created" if created else "skipped"] += 1

    # Avanca ate next > hoje mesmo se a fatura ja existia (senao reprocessaria todo dia).
    cycle = advance_cycle_until_future(next_date, today)
    subscription.current_period_start = cycle.current_period_start
    subscription.current_period_end = cycle.current_period_end
    subscription.next_billing_date = cycle.next_billing_date
    changed += ["current_period_start", "current_period_end", "next_billing_date"]
    subscription.save(update_fields=[*dict.fromkeys(changed), "updated_at"])


def generate_billing_invoices(now: dt.datetime | None = None) -> dict[str, Any]:
    """Ciclo diario de cobranca para as assinaturas `active`.

    Cada assinatura roda na propria transacao com `select_for_update(skip_locked=True)` (a que
    estiver travada por uma geracao manual fica para a proxima execucao). Erro numa loja desfaz
    so o que foi feito nela (inclusive o fim do trial) e nao derruba o job.
    """
    now = now or timezone.now()
    today = local_today(now)
    stats = {"processed": 0, "created": 0, "skipped": 0, "trial_ended": 0, "errors": 0}
    failed: list[str] = []
    ids = list(
        Subscription.objects.filter(status=SubscriptionStatus.ACTIVE)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    for pk in ids:
        stats["processed"] += 1
        try:
            with transaction.atomic():
                subscription = (
                    Subscription.objects.select_for_update(skip_locked=True)
                    .filter(pk=pk, status=SubscriptionStatus.ACTIVE)
                    .first()
                )
                if subscription is None:
                    stats["skipped"] += 1
                    continue
                _process_subscription(subscription, today, now, stats)
        except Exception:
            stats["errors"] += 1
            if len(failed) < MAX_FAILED_LISTED:
                failed.append(str(pk))
            logger.exception("generate_billing_invoices_failed", extra={"subscription_id": pk})
    logger.info("generate_billing_invoices_finished", extra={"today": str(today), "stats": stats})
    # Lojas com falha: o job fica `partial` (nao e retentado hoje); amanha elas sao tentadas de
    # novo, porque o ciclo delas nao avancou.
    return {"today": today.isoformat(), **stats, "failed_subscriptions": failed}


def expire_pix_invoices(now: dt.datetime | None = None) -> dict[str, Any]:
    """Rejeita faturas com Pix vencido nos ultimos 7 dias (um UPDATE, naturalmente idempotente).

    Nunca toca fatura paga (`approved` ou `mp_status` approved) nem as ja rejeitadas.
    """
    now = now or timezone.now()
    expired = (
        Invoice.objects.filter(
            status=InvoiceStatus.PENDING,
            pix_expires_at__lte=now,
            pix_expires_at__gt=now - PIX_EXPIRY_LOOKBACK,
        )
        .exclude(mp_status="approved")
        .update(status=InvoiceStatus.REJECTED, mp_status_detail="expired", updated_at=now)
    )
    logger.info("expire_pix_invoices_finished", extra={"expired": expired})
    return {"expired": expired}
