import pytest

from apps.payments.models import MpWebhookEvent
from tests.factories import InvoiceFactory, MpWebhookEventFactory

pytestmark = pytest.mark.django_db


def test_evento_de_webhook_defaults():
    event = MpWebhookEventFactory()
    assert event.signature_ok is False
    assert event.processed is False
    assert event.result == ""
    assert event.invoice is None
    assert event.received_at is not None
    assert "sem resultado" in str(event)


def test_apagar_fatura_mantem_evento_com_invoice_nulo():
    invoice = InvoiceFactory()
    event = MpWebhookEventFactory(invoice=invoice, result="approved")
    invoice.delete()
    event.refresh_from_db()
    assert event.invoice_id is None
    assert MpWebhookEvent.objects.count() == 1
