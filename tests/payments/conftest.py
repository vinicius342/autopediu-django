import pytest


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch):
    """Retentativas do cliente do MP sem pausa real nos testes."""
    monkeypatch.setattr("apps.payments.mercadopago.client.RETRY_DELAY_SECONDS", 0)
