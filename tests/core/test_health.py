import pytest


def test_healthz_ok(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_healthz_jobs_stub(client):
    response = client.get("/healthz/jobs")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_healthz_sem_banco_retorna_503(client, monkeypatch):
    class BrokenConnection:
        def cursor(self):
            raise RuntimeError("db down")

    monkeypatch.setattr("apps.core.views.connection", BrokenConnection())
    response = client.get("/healthz")
    assert response.status_code == 503
    assert response.json()["status"] == "error"


@pytest.mark.parametrize("path", ["/api/schema/", "/api/docs/", "/api/redoc/"])
def test_documentacao_publica(client, path):
    assert client.get(path).status_code == 200
