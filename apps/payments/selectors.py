from __future__ import annotations

from uuid import UUID

from apps.billing.models import Invoice
from apps.billing.selectors import store_invoices
from apps.stores.models import Store


def lock_store_invoice(store: Store, invoice_id: UUID) -> Invoice | None:
    """Fatura da loja com `SELECT ... FOR UPDATE` (exige transacao). De outra loja: None."""
    return store_invoices(store).select_for_update().filter(pk=invoice_id).first()


def lock_invoice(invoice_id: UUID) -> Invoice | None:
    """Fatura por id com `SELECT ... FOR UPDATE` (webhook: a loja vem do pagamento)."""
    return Invoice.objects.select_for_update().filter(pk=invoice_id).first()
