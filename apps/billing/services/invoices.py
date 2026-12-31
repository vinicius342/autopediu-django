"""Geracao de faturas (porte de `createInvoice.ts` e `generateBillingInvoiceNow`).

"Hoje" do billing = data local da loja (America/Sao_Paulo), de forma consistente (o sistema
anterior usava a data UTC; o job roda as 06:00 locais, quando as duas coincidem).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.billing.exceptions import BillingError, SubscriptionNotFoundError
from apps.billing.models import Invoice, InvoiceStatus, Subscription, SubscriptionStatus
from apps.stores.models import Store
from apps.stores.services.availability import STORE_TIME_ZONE

DUE_DAYS = 2


def local_today(now: dt.datetime) -> dt.date:
    return now.astimezone(STORE_TIME_ZONE).date()


@dataclass(frozen=True)
class GenerateResult:
    created: bool
    invoice: Invoice


def create_invoice(
    subscription: Subscription, reference_date: dt.date, *, now: dt.datetime
) -> tuple[Invoice, bool]:
    """Cria a fatura do mes de `reference_date`, se ainda nao existe (qualquer status).

    Uma fatura `rejected` (Pix expirado) conta como existente: o lojista gera outro Pix na MESMA
    fatura. Vencimento = max(agora, inicio do dia de referencia) + 2 dias (nunca nasce vencida).
    A constraint `uq_invoice_store_month` fecha a corrida entre job e geracao manual: quem perde
    recebe a fatura do vencedor com `created=False`.
    """
    amount = subscription.price_cents
    if amount <= 0:
        raise ValueError("price_cents deve ser positivo")
    reference_month = reference_date.strftime("%Y-%m")
    lookup = Invoice.objects.filter(store_id=subscription.store_id, reference_month=reference_month)
    existing = lookup.first()
    if existing is not None:
        return existing, False

    reference_start = dt.datetime.combine(reference_date, dt.time.min, tzinfo=STORE_TIME_ZONE)
    due_date = max(now, reference_start) + dt.timedelta(days=DUE_DAYS)
    try:
        with transaction.atomic():
            invoice = Invoice.objects.create(
                store_id=subscription.store_id,
                subscription=subscription,
                amount_cents=amount,
                method=Invoice.Method.PIX,
                status=InvoiceStatus.PENDING,
                reference_month=reference_month,
                due_date=due_date,
            )
    except IntegrityError:
        existing = lookup.first()
        if existing is None:
            raise
        return existing, False
    return invoice, True


def generate_invoice_now(store: Store, *, now: dt.datetime | None = None) -> GenerateResult:
    """Geracao manual pelo lojista (mesmas regras e mensagens do backend anterior)."""
    now = now or timezone.now()
    today = local_today(now)
    with transaction.atomic():
        # Trava a assinatura: serializa cliques simultaneos e o job diario (skip_locked la).
        subscription = Subscription.objects.select_for_update().filter(store=store).first()
        if subscription is None:
            raise SubscriptionNotFoundError()
        if subscription.status != SubscriptionStatus.ACTIVE:
            raise BillingError(
                "SUBSCRIPTION_INACTIVE", "Billing não está ativo para geração de cobrança."
            )
        if subscription.is_trial:
            ends = subscription.trial_ends_at
            if ends is None or ends > today:
                message = (
                    f"Conta em período de teste até {ends.isoformat()}."
                    if ends
                    else "Conta em período de teste."
                )
                raise BillingError("TRIAL_ACTIVE", message)
        if subscription.price_cents <= 0:
            raise BillingError("INVALID_PRICE", "Valor de cobrança inválido no billing.")
        invoice, created = create_invoice(subscription, today, now=now)
    return GenerateResult(created, invoice)
