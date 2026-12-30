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
        indexes = [models.Index(fields=["data_id"], name="ix_mp_webhook_data_id")]

    def __str__(self) -> str:
        return f"{self.data_id} ({self.result or 'sem resultado'})"
