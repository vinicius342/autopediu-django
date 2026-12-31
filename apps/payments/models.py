from django.db import models

from apps.billing.models import Invoice


class MpWebhookEvent(models.Model):
    """Auditoria/dedupe de webhooks do Mercado Pago (retencao de 90 dias)."""

    request_id = models.CharField(max_length=64, blank=True, default="")
    data_id = models.CharField(max_length=64, blank=True, default="")
    received_at = models.DateTimeField(auto_now_add=True)
    signature_ok = models.BooleanField(default=False)
    processed = models.BooleanField(default=False)
    result = models.CharField(max_length=32, blank=True, default="")
    invoice = models.ForeignKey(
        Invoice, on_delete=models.SET_NULL, null=True, blank=True, related_name="webhook_events"
    )

    class Meta:
        db_table = "payments_mp_webhook_event"
        indexes = [
            models.Index(fields=["data_id"], name="ix_mp_webhook_data_id"),
            models.Index(fields=["received_at"], name="ix_mp_webhook_received_at"),
        ]
        constraints = [
            # Dedupe/replay: a mesma notificacao assinada (x-request-id + data.id) so e
            # processada uma vez. Eventos com assinatura invalida ou sem id nao entram.
            models.UniqueConstraint(
                fields=["request_id", "data_id"],
                condition=models.Q(signature_ok=True) & ~models.Q(data_id=""),
                name="uq_mp_webhook_signed_event",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.data_id} ({self.result or 'sem resultado'})"
