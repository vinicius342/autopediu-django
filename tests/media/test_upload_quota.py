"""Cota diaria de upload por loja (quantidade e bytes declarados) e registro das autorizacoes."""

from datetime import UTC, datetime, timedelta

import pytest
from django.core.cache import cache

from apps.media.models import ImageUploadGrant
from tests.media.test_upload_api import BODY, URL

# 12:00 em Sao Paulo (UTC-3): faltam 12 h para a meia-noite local.
NOON_SP = datetime(2026, 12, 31, 15, tzinfo=UTC)


@pytest.fixture
def clock(monkeypatch):
    state = {"now": NOON_SP}
    monkeypatch.setattr("apps.media.services.timezone.now", lambda: state["now"])
    return state


@pytest.fixture
def quota(r2, settings):
    cache.clear()  # o throttle de 30/min nao interfere
    settings.MEDIA_UPLOAD_DAILY_MAX_COUNT = 3
    settings.MEDIA_UPLOAD_DAILY_MAX_BYTES = 1_000_000
    return settings


def post(client, size=100_000):
    return client.post(URL, {**BODY, "size": size}, format="json")


def test_cada_autorizacao_fica_registrada(quota, clock, auth_client, store):
    data = post(auth_client).json()["data"]
    grant = ImageUploadGrant.objects.get()
    assert grant.store == store
    assert grant.key == data["key"]
    assert (grant.kind, grant.content_type, grant.size) == ("product", "image/webp", 100_000)


def test_limite_de_quantidade_responde_429_com_retry_after_ate_a_meia_noite(
    quota, clock, auth_client
):
    for i in range(3):
        assert post(auth_client).status_code == 201, i
    response = post(auth_client)
    assert response.status_code == 429
    body = response.json()
    assert body["code"] == "UPLOAD_QUOTA_EXCEEDED"
    assert body["retryAfter"] == 12 * 3600
    assert response["Retry-After"] == str(12 * 3600)
    assert ImageUploadGrant.objects.count() == 3


def test_limite_de_bytes_declarados(quota, clock, auth_client):
    assert post(auth_client, size=600_000).status_code == 201
    response = post(auth_client, size=400_001)
    assert response.status_code == 429
    assert response.json()["code"] == "UPLOAD_QUOTA_EXCEEDED"
    assert post(auth_client, size=400_000).status_code == 201  # exatamente no limite


def test_cota_e_por_loja(quota, clock, auth_client, other_client):
    for _ in range(3):
        post(auth_client)
    assert post(auth_client).status_code == 429
    assert post(other_client).status_code == 201


def test_cota_renova_a_meia_noite_do_fuso_da_loja(quota, clock, auth_client):
    for _ in range(3):
        post(auth_client)
    clock["now"] = NOON_SP + timedelta(hours=11, minutes=59)  # 23:59 em SP
    assert post(auth_client).status_code == 429
    clock["now"] = NOON_SP + timedelta(hours=12)  # 00:00 do dia seguinte em SP
    assert post(auth_client).status_code == 201


def test_sem_bucket_nao_consome_cota(quota, clock, auth_client):
    quota.MEDIA_STORAGE_BUCKET = ""
    assert post(auth_client).status_code == 503
    assert ImageUploadGrant.objects.count() == 0


def test_documenta_respostas_de_erro():
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    responses = schema["paths"]["/api/v1/uploads/images"]["post"]["responses"]
    assert {"201", "400", "401", "403", "429", "503"} <= set(responses)
