import pytest

from apps.core.models import JobRun
from apps.core.text import normalize_key
from tests.factories import JobRunFactory
from tests.utils import db_rejects

pytestmark = pytest.mark.django_db


def test_job_run_unique_por_nome_e_chave():
    JobRunFactory(job_name="a", run_key="2026-12-26")
    with db_rejects():
        JobRunFactory(job_name="a", run_key="2026-12-26")


def test_job_run_mesma_chave_em_outro_job_ou_outra_chave_passa():
    JobRunFactory(job_name="a", run_key="2026-12-26")
    JobRunFactory(job_name="b", run_key="2026-12-26")
    JobRunFactory(job_name="a", run_key="2026-12-27")
    assert JobRun.objects.count() == 3


def test_job_run_defaults_e_status_invalido():
    run = JobRunFactory()
    assert run.status == JobRun.Status.RUNNING
    assert run.stats == {}
    assert run.finished_at is None
    with db_rejects():
        JobRunFactory(job_name="x", status="exploded")


def test_job_run_str():
    assert str(JobRunFactory(job_name="j", run_key="k")) == "j@k (running)"


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ("  Bacon ", "bacon"),
        ("CAFÉ", "café"),
        ("cafe\u0301", "café"),  # NFD -> NFC
        ("   ", ""),
    ],
)
def test_normalize_key(raw, key):
    assert normalize_key(raw) == key


def test_normalize_key_trunca_quando_lower_expande():
    assert len(normalize_key("İ" * 120)) == 240
    assert len(normalize_key("İ" * 120, 120)) == 120
