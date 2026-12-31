import pytest

from tests.media.test_upload_api import R2


@pytest.fixture
def r2(settings):
    """Bucket R2 ficticio configurado (sem rede: so a assinatura e calculada)."""
    for name, value in R2.items():
        setattr(settings, name, value)
    return settings
