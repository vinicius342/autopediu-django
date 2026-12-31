"""Importa config.settings.prod num subprocesso com ambiente isolado (sem herdar o do pytest)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SECRET = "s" * 40
JWT = "j" * 40

VALID_ENV = {
    "DJANGO_SECRET_KEY": SECRET,
    "JWT_SIGNING_KEY": JWT,
    "ADMIN_URL": "painel-x7/",
    "DJANGO_ALLOWED_HOSTS": "api.example.com",
    "DATABASE_URL": "sqlite:///:memory:",
    "RESEND_API_KEY": "re_" + "x" * 20,
    "DEFAULT_FROM_EMAIL": "AutoPediu <no-reply@example.com>",
    "FRONTEND_URL": "https://app.example.com",
    "MERCADOPAGO_ACCESS_TOKEN": "APP_USR-" + "x" * 20,
    "MERCADOPAGO_WEBHOOK_SECRET": "w" * 40,
    "MERCADOPAGO_NOTIFICATION_URL": "https://api.example.com/api/v1/webhooks/mercadopago",
}

R2_ENV = {
    "AWS_S3_ENDPOINT_URL": "https://conta.r2.example.com",
    "AWS_STORAGE_BUCKET_NAME": "autopediu-img",
    "AWS_ACCESS_KEY_ID": "AKIDEXEMPLO",
    "AWS_SECRET_ACCESS_KEY": "s" * 40,
    "MEDIA_PUBLIC_BASE_URL": "https://img.example.com",
}

PROGRAM = (
    "import json;"
    "from config.settings import prod as p;"
    "print(json.dumps({'hosts': p.ALLOWED_HOSTS, 'admin': p.ADMIN_URL, 'debug': p.DEBUG,"
    " 'hasher': p.PASSWORD_HASHERS[0], 'ssl': p.SECURE_SSL_REDIRECT,"
    " 'exempt': p.SECURE_REDIRECT_EXEMPT, 'hashers': p.PASSWORD_HASHERS}))"
)


def run_prod(**overrides: str) -> subprocess.CompletedProcess[str]:
    env = {"PYTHONPATH": str(ROOT), **VALID_ENV, **overrides}
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", PROGRAM],
        env=env,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_prod_valido():
    result = run_prod()
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["debug"] is False
    assert data["admin"] == "painel-x7/"
    assert data["ssl"] is True
    assert data["exempt"] == [r"^healthz"]
    assert "healthcheck.railway.app" in data["hosts"]
    assert data["hasher"] == "django.contrib.auth.hashers.Argon2PasswordHasher"
    assert not any("SHA1" in h for h in data["hashers"])


@pytest.mark.parametrize(
    ("overrides", "fragmento"),
    [
        ({"DJANGO_SECRET_KEY": "curta"}, "DJANGO_SECRET_KEY deve ter pelo menos 32"),
        ({"JWT_SIGNING_KEY": "curta"}, "JWT_SIGNING_KEY deve ter pelo menos 32"),
        ({"DJANGO_SECRET_KEY": "dev-only-" + "x" * 40}, "valor de dev/test/build"),
        ({"JWT_SIGNING_KEY": "test-only-" + "x" * 40}, "valor de dev/test/build"),
        ({"DJANGO_SECRET_KEY": "build-only-" + "x" * 40}, "valor de dev/test/build"),
        ({"JWT_SIGNING_KEY": SECRET}, "distintos"),
        ({"DJANGO_ALLOWED_HOSTS": "*"}, "'*'"),
        ({"DJANGO_ALLOWED_HOSTS": "api.example.com,*"}, "'*'"),
        ({"DJANGO_ALLOWED_HOSTS": ""}, "obrigatorio"),
        ({"RESEND_API_KEY": ""}, "RESEND_API_KEY"),
        ({"DEFAULT_FROM_EMAIL": "AutoPediu <no-reply@localhost>"}, "DEFAULT_FROM_EMAIL"),
        ({"DEFAULT_FROM_EMAIL": "sem-arroba"}, "DEFAULT_FROM_EMAIL"),
        ({"FRONTEND_URL": "http://app.example.com"}, "FRONTEND_URL"),
        ({"MERCADOPAGO_ACCESS_TOKEN": ""}, "MERCADOPAGO_ACCESS_TOKEN"),
        ({"MERCADOPAGO_ACCESS_TOKEN": "   "}, "MERCADOPAGO_ACCESS_TOKEN"),
        ({"MERCADOPAGO_WEBHOOK_SECRET": ""}, "MERCADOPAGO_WEBHOOK_SECRET"),
        ({"MERCADOPAGO_NOTIFICATION_URL": ""}, "MERCADOPAGO_NOTIFICATION_URL"),
        (
            {"MERCADOPAGO_NOTIFICATION_URL": "http://api.example.com/x"},
            "MERCADOPAGO_NOTIFICATION_URL",
        ),
        ({"AWS_S3_ENDPOINT_URL": "http://conta.r2.example.com"}, "AWS_S3_ENDPOINT_URL"),
        ({"MEDIA_PUBLIC_BASE_URL": "http://img.example.com"}, "MEDIA_PUBLIC_BASE_URL"),
        # R2 parcial: tudo ou nada
        ({"AWS_S3_ENDPOINT_URL": "https://conta.r2.example.com"}, "R2 incompleta"),
        ({"AWS_SECRET_ACCESS_KEY": "s" * 40}, "R2 incompleta"),
        ({**R2_ENV, "AWS_ACCESS_KEY_ID": ""}, "Faltando: AWS_ACCESS_KEY_ID"),
        ({**R2_ENV, "MEDIA_PUBLIC_BASE_URL": ""}, "Faltando: MEDIA_PUBLIC_BASE_URL"),
    ],
)
def test_prod_invalido(overrides, fragmento):
    result = run_prod(**overrides)
    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert fragmento in result.stderr


def test_prod_aceita_r2_completo_em_https_ou_ausente():
    assert run_prod(**R2_ENV).returncode == 0
    assert run_prod().returncode == 0


@pytest.mark.parametrize(
    "ausente",
    [
        "DJANGO_SECRET_KEY",
        "JWT_SIGNING_KEY",
        "ADMIN_URL",
        "MERCADOPAGO_ACCESS_TOKEN",
        "MERCADOPAGO_WEBHOOK_SECRET",
        "MERCADOPAGO_NOTIFICATION_URL",
    ],
)
def test_prod_exige_variaveis(ausente):
    env = {"PYTHONPATH": str(ROOT), **{k: v for k, v in VALID_ENV.items() if k != ausente}}
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", PROGRAM],
        env=env,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
