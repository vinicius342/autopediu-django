from django.db import models

from apps.core.models import TimestampedModel, UUIDPrimaryKeyModel
from apps.stores.models import Store

REFERENCE_MONTH_REGEX = r"^\d{4}-\d{2}$"


class SubscriptionStatus(models.TextChoices):
    ACTIVE = "active", "Ativa"
    PENDING = "pending", "Pendente"
    CANCELLED = "cancelled", "Cancelada"
    OVERDUE = "overdue", "Em atraso"


class Subscription(UUIDPrimaryKeyModel, TimestampedModel):
    """Assinatura da loja (substitui `billing`). Valores em centavos."""

    Status = SubscriptionStatus

    store = models.OneToOneField(Store, on_delete=models.CASCADE, related_name="subscription")
    plan = models.CharField(max_length=16, default="basic")
    price_cents = models.IntegerField()
    status = models.CharField(
        max_length=10, choices=SubscriptionStatus.choices, default=SubscriptionStatus.ACTIVE
    )
    is_trial = models.BooleanField(default=True)
    trial_ends_at = models.DateField(null=True, blank=True)
    current_period_start = models.DateField()
    current_period_end = models.DateField()
    next_billing_date = models.DateField()

    class Meta:
        db_table = "billing_subscription"
        indexes = [
            models.Index(fields=["status", "next_billing_date"], name="ix_subscription_status_next")
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price_cents__gte=0), name="ck_subscription_price_gte_0"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=SubscriptionStatus.values),
                name="ck_subscription_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.store_id} ({self.status})"


class InvoiceStatus(models.TextChoices):
    PENDING = "pending", "Pendente"
    APPROVED = "approved", "Aprovada"
    REJECTED = "rejected", "Rejeitada"


class Invoice(UUIDPrimaryKeyModel, TimestampedModel):
    Status = InvoiceStatus

    class Method(models.TextChoices):
        PIX = "pix", "Pix"

    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="invoices")
    subscription = models.ForeignKey(
        Subscription, on_delete=models.PROTECT, related_name="invoices"
    )
    amount_cents = models.IntegerField()
    method = models.CharField(max_length=8, choices=Method.choices, default=Method.PIX)
    status = models.CharField(
        max_length=10, choices=InvoiceStatus.choices, default=InvoiceStatus.PENDING
    )
    reference_month = models.CharField(max_length=7)  # YYYY-MM
    due_date = models.DateTimeField()
    payment_id_mp = models.CharField(max_length=32, null=True, blank=True)  # noqa: DJ001
    pix_code = models.TextField(blank=True, default="")
    qr_code_base64 = models.TextField(blank=True, default="")
    pix_expires_at = models.DateTimeField(null=True, blank=True)
    mp_status = models.CharField(max_length=32, blank=True, default="")
    mp_status_detail = models.CharField(max_length=64, blank=True, default="")
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "billing_invoice"
        indexes = [
            models.Index(
                fields=["store", "status", "due_date"], name="ix_invoice_store_status_due"
            ),
            models.Index(
                fields=["pix_expires_at"],
                condition=models.Q(status="pending"),
                name="ix_invoice_pix_expiry_pending",
            ),
        ]
        constraints = [
            # Uma fatura por loja/mes em qualquer status (fecha a corrida job x geracao manual).
            models.UniqueConstraint(
                fields=["store", "reference_month"], name="uq_invoice_store_month"
            ),
            # Um pagamento do MP pertence a uma unica fatura (o indice tambem serve a busca).
            models.UniqueConstraint(
                fields=["payment_id_mp"],
                condition=models.Q(payment_id_mp__isnull=False),
                name="uq_invoice_payment_id_mp",
            ),
            models.CheckConstraint(
                condition=models.Q(amount_cents__gt=0), name="ck_invoice_amount_gt_0"
            ),
            models.CheckConstraint(
                condition=models.Q(reference_month__regex=REFERENCE_MONTH_REGEX),
                name="ck_invoice_reference_month_format",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=InvoiceStatus.values), name="ck_invoice_status_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.store_id} {self.reference_month} ({self.status})"
