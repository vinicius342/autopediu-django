"""Reset (solicitar + confirmar) e troca de senha."""

import datetime as dt
import time

import pytest
import time_machine
from django.contrib.auth import get_user_model
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

from apps.accounts.services import password_reset, tokens
from tests.accounts.conftest import NEW_PASSWORD, PASSWORD, data, post, reset_link_params
from tests.accounts.test_register import _run_threads
from tests.accounts.test_session import REFRESH, bearer, login
from tests.factories import UserFactory

RESET = "/api/v1/auth/password/reset"
CONFIRM = "/api/v1/auth/password/reset/confirm"
CHANGE = "/api/v1/auth/password/change"
User = get_user_model()
INVALID_LINK = {
    "ok": False,
    "code": "INVALID_RESET_TOKEN",
    "message": "Link de redefinição inválido ou expirado.",
}


def request_reset(client, email="lojista@example.com"):
    return post(client, RESET, {"email": email})


def confirm(client, params, new_password=NEW_PASSWORD):
    return post(client, CONFIRM, {**params, "newPassword": new_password})


class TestResetRequest:
    def test_envia_email_com_link(self, api_client, user, outbox, settings):
        settings.FRONTEND_URL = "https://app.example.com"
        response = request_reset(api_client)
        assert response.status_code == 200
        assert response.json() == {"ok": True, "data": True}
        assert len(outbox) == 1
        message = outbox[0]
        assert message.to == [user.email]
        assert "https://app.example.com/reset-password?uid=" in message.body
        assert "&token=" in message.body
        assert PASSWORD not in message.body

    def test_resposta_identica_para_conta_inexistente(self, api_client, user, outbox):
        existing = request_reset(api_client)
        unknown = request_reset(api_client, "ninguem@example.com")
        assert unknown.status_code == existing.status_code == 200
        assert unknown.content == existing.content
        assert len(outbox) == 1  # so a conta real recebeu e-mail

    def test_email_sem_distinguir_caixa(self, api_client, user, outbox):
        request_reset(api_client, "LOJISTA@Example.COM")
        assert len(outbox) == 1

    def test_conta_inativa_nao_recebe_mas_resposta_igual(self, api_client, user, outbox):
        user.is_active = False
        user.save()
        response = request_reset(api_client)
        assert response.status_code == 200
        assert response.json() == {"ok": True, "data": True}
        assert outbox == []

    def test_falha_no_envio_nao_vaza_nem_quebra(self, api_client, user, monkeypatch, caplog):
        def boom(*args, **kwargs):
            raise OSError("smtp fora")

        monkeypatch.setattr(password_reset, "send_mail", boom)
        response = request_reset(api_client)
        assert response.status_code == 200
        assert response.json() == {"ok": True, "data": True}
        assert "password_reset_email_failed" in caplog.text
        assert user.email not in caplog.text

    @pytest.mark.parametrize(
        "payload", [{}, {"email": ""}, {"email": "x"}, {"email": 5}, {"email": None}]
    )
    def test_corpo_invalido(self, api_client, payload):
        response = post(api_client, RESET, payload)
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"

    def test_throttle_por_email(self, user, outbox):
        for i in range(3):
            assert request_reset(APIClient(REMOTE_ADDR=f"10.3.0.{i}")).status_code == 200
        response = request_reset(APIClient(REMOTE_ADDR="10.3.0.99"))
        assert response.status_code == 429
        assert response.json()["code"] == "RATE_LIMITED"
        assert len(outbox) == 3

    def test_throttle_por_email_vale_para_conta_inexistente(self, outbox):
        for i in range(3):
            assert (
                request_reset(APIClient(REMOTE_ADDR=f"10.3.1.{i}"), "x@example.com").status_code
                == 200
            )
        assert request_reset(APIClient(REMOTE_ADDR="10.3.1.99"), "x@example.com").status_code == 429

    def test_throttle_por_ip(self, outbox, db):
        client = APIClient(REMOTE_ADDR="10.3.2.1")
        for i in range(3):
            assert request_reset(client, f"u{i}@example.com").status_code == 200
        assert request_reset(client, "u9@example.com").status_code == 429
        assert request_reset(APIClient(REMOTE_ADDR="10.3.2.2"), "u9@example.com").status_code == 200

    def test_throttle_libera_apos_1_hora(self, user, outbox):
        client = APIClient()
        with time_machine.travel(timezone.now(), tick=False) as traveller:
            for _ in range(3):
                request_reset(client)
            assert request_reset(client).status_code == 429
            traveller.shift(dt.timedelta(hours=1, seconds=1))
            assert request_reset(client).status_code == 200


class TestResetConfirm:
    def _link(self, client, outbox):
        request_reset(client)
        return reset_link_params(outbox[-1])

    def test_ponta_a_ponta(self, api_client, user, outbox):
        params = self._link(api_client, outbox)
        response = confirm(api_client, params)
        assert response.status_code == 200
        assert response.json() == {"ok": True, "data": True}
        user.refresh_from_db()
        assert user.check_password(NEW_PASSWORD)
        assert login(api_client, password=NEW_PASSWORD).status_code == 200
        assert login(api_client, password=PASSWORD).status_code == 401

    def test_token_de_uso_unico(self, api_client, user, outbox):
        params = self._link(api_client, outbox)
        assert confirm(api_client, params).status_code == 200
        again = confirm(api_client, params, "mais-uma-senha-789")
        assert again.status_code == 400
        assert again.json() == INVALID_LINK
        user.refresh_from_db()
        assert user.check_password(NEW_PASSWORD)

    def test_token_expira_em_1_hora(self, api_client, user, outbox):
        params = self._link(api_client, outbox)
        with time_machine.travel(time.time() + 59 * 60, tick=False):
            ok_window = confirm(api_client, params)
        assert ok_window.status_code == 200

    def test_token_expirado(self, api_client, user, outbox):
        params = self._link(api_client, outbox)
        with time_machine.travel(time.time() + 61 * 60, tick=False):
            response = confirm(api_client, params)
        assert response.status_code == 400
        assert response.json() == INVALID_LINK
        user.refresh_from_db()
        assert user.check_password(PASSWORD)

    def test_login_depois_do_pedido_invalida_o_link(self, api_client, user, outbox):
        params = self._link(api_client, outbox)
        login(api_client)  # last_login muda -> token muda
        assert confirm(api_client, params).status_code == 400

    def test_novo_pedido_nao_invalida_o_anterior_mas_ambos_sao_uso_unico(
        self, api_client, user, outbox
    ):
        first = self._link(api_client, outbox)
        second = self._link(APIClient(REMOTE_ADDR="10.4.0.1"), outbox)
        assert confirm(api_client, second).status_code == 200
        assert confirm(api_client, first).status_code == 400

    @pytest.mark.parametrize(
        "params",
        [
            {"uid": "lixo", "token": "lixo"},
            {"uid": "", "token": "x"},
            {"uid": "AAAA", "token": "abc-def"},
            {"uid": "x" * 101, "token": "t"},
        ],
    )
    def test_uid_ou_token_invalidos(self, api_client, user, params):
        response = confirm(api_client, params)
        assert response.status_code == 400
        assert response.json()["code"] in {"INVALID_RESET_TOKEN", "VALIDATION_ERROR"}

    def test_uid_valido_de_usuario_inexistente(self, api_client, user, outbox):
        params = self._link(api_client, outbox)
        ghost = UserFactory()
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        ghost_uid = urlsafe_base64_encode(force_bytes(str(ghost.pk)))
        ghost.delete()
        response = confirm(api_client, {"uid": ghost_uid, "token": params["token"]})
        assert response.status_code == 400
        assert response.json() == INVALID_LINK

    def test_token_de_outro_usuario_nao_serve(self, api_client, user, outbox):
        params = self._link(api_client, outbox)
        other = UserFactory()
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        other_uid = urlsafe_base64_encode(force_bytes(str(other.pk)))
        assert confirm(api_client, {"uid": other_uid, "token": params["token"]}).status_code == 400
        other.refresh_from_db()
        assert other.check_password(PASSWORD)

    def test_conta_inativa(self, api_client, user, outbox):
        params = self._link(api_client, outbox)
        user.is_active = False
        user.save()
        assert confirm(api_client, params).status_code == 400

    @pytest.mark.parametrize("password", ["curta1", "12345678", "password", "lojista@example.com"])
    def test_senha_fraca(self, api_client, user, outbox, password):
        params = self._link(api_client, outbox)
        response = confirm(api_client, params, password)
        assert response.status_code == 400
        body = response.json()
        assert body["code"] == "VALIDATION_ERROR"
        assert "newPassword" in body["errors"]
        user.refresh_from_db()
        assert user.check_password(PASSWORD)
        # O link continua valido para uma senha boa.
        assert confirm(api_client, params).status_code == 200

    def test_senha_fraca_nao_confirma_validade_de_link_invalido(self, api_client, user):
        response = confirm(api_client, {"uid": "lixo", "token": "lixo"}, "123")
        assert response.json() == INVALID_LINK

    @pytest.mark.parametrize(
        "payload", [{}, {"uid": "a", "token": "b"}, {"uid": "a", "newPassword": "x" * 20}]
    )
    def test_corpo_invalido(self, api_client, payload):
        assert post(api_client, CONFIRM, payload).status_code == 400

    def test_revoga_todas_as_sessoes(self, api_client, user, outbox):
        pair = data(login(api_client))
        params = self._link(api_client, outbox)
        # O login acima aconteceu ANTES do pedido; last_login nao muda o token.
        assert confirm(api_client, params).status_code == 200
        assert post(APIClient(), REFRESH, {"refresh": pair["refresh"]}).status_code == 401
        assert BlacklistedToken.objects.count() == 1

    def test_confirm_nao_exige_autenticacao_e_ignora_token_ruim(self, api_client, user, outbox):
        params = self._link(api_client, outbox)
        api_client.credentials(HTTP_AUTHORIZATION="Bearer lixo")
        assert confirm(api_client, params).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_confirmacao_concorrente_so_uma_vence():
    UserFactory(email="lojista@example.com")
    mail.outbox.clear()
    request_reset(APIClient())
    params = reset_link_params(mail.outbox[-1])

    def attempt(i):
        client = APIClient(REMOTE_ADDR=f"10.5.0.{i + 1}")
        return confirm(client, params, f"senha-nova-{i}-forte-9")

    responses = _run_threads(4, attempt)
    assert sorted(r.status_code for r in responses) == [200, 400, 400, 400]


def test_ip_bloqueado_nao_grava_linha_por_email_no_cache(db):
    from django.db import connection

    client = APIClient(REMOTE_ADDR="10.6.0.1")
    statuses = [request_reset(client, f"alvo{i}@example.com").status_code for i in range(30)]
    assert statuses[:3] == [200] * 3
    assert set(statuses[3:]) == {429}
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM django_cache_table")
        rows = cursor.fetchone()[0]
    # 1 do IP + 3 e-mails aceitos; os 27 bloqueados nao gravam nada por e-mail.
    assert rows <= 5


def test_cache_nao_zera_tudo_ao_encher(settings):
    assert settings.CACHES["default"]["OPTIONS"]["CULL_FREQUENCY"] == 3


class TestChangePassword:
    def test_senha_nova_igual_a_atual(self, api_client, user):
        bearer(api_client, tokens.issue_token_pair(user).access)
        response = post(api_client, CHANGE, {"currentPassword": PASSWORD, "newPassword": PASSWORD})
        assert response.status_code == 400
        assert "newPassword" in response.json()["errors"]

    def test_throttle_5_por_minuto_por_usuario(self, api_client, user):
        bearer(api_client, tokens.issue_token_pair(user).access)
        wrong = {"currentPassword": "errada-123456", "newPassword": NEW_PASSWORD}
        for _ in range(5):
            assert post(api_client, CHANGE, wrong).status_code == 400
        response = post(api_client, CHANGE, wrong)
        assert response.status_code == 429
        assert response.json()["code"] == "RATE_LIMITED"
        # Outro usuario nao e afetado, mesmo no mesmo IP.
        other = UserFactory()
        other_client = bearer(APIClient(), tokens.issue_token_pair(other).access)
        assert post(other_client, CHANGE, wrong).status_code == 400

    def test_troca_e_devolve_novo_par(self, api_client, user):
        pair = data(login(api_client))
        bearer(api_client, pair["access"])
        response = post(
            api_client, CHANGE, {"currentPassword": PASSWORD, "newPassword": NEW_PASSWORD}
        )
        assert response.status_code == 200
        new_pair = data(response)
        assert set(new_pair) == {"access", "refresh"}
        user.refresh_from_db()
        assert user.check_password(NEW_PASSWORD)
        # Sessao atual segue valida com o par novo.
        assert post(APIClient(), REFRESH, {"refresh": new_pair["refresh"]}).status_code == 200

    def test_revoga_as_outras_sessoes(self, api_client, user):
        pair = data(login(api_client))
        other_session = data(login(APIClient()))
        bearer(api_client, pair["access"])
        post(api_client, CHANGE, {"currentPassword": PASSWORD, "newPassword": NEW_PASSWORD})
        for old in (pair, other_session):
            assert post(APIClient(), REFRESH, {"refresh": old["refresh"]}).status_code == 401

    def test_senha_atual_errada(self, api_client, user):
        bearer(api_client, tokens.issue_token_pair(user).access)
        response = post(
            api_client, CHANGE, {"currentPassword": "errada-123456", "newPassword": NEW_PASSWORD}
        )
        assert response.status_code == 400
        assert response.json() == {
            "ok": False,
            "code": "WRONG_PASSWORD",
            "message": "Senha atual incorreta.",
        }
        user.refresh_from_db()
        assert user.check_password(PASSWORD)

    @pytest.mark.parametrize("new", ["curta1", "12345678", "password", "lojista@example.com"])
    def test_senha_nova_fraca(self, api_client, user, new):
        bearer(api_client, tokens.issue_token_pair(user).access)
        response = post(api_client, CHANGE, {"currentPassword": PASSWORD, "newPassword": new})
        assert response.status_code == 400
        assert "newPassword" in response.json()["errors"]
        user.refresh_from_db()
        assert user.check_password(PASSWORD)

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"currentPassword": PASSWORD},
            {"newPassword": NEW_PASSWORD},
            {"currentPassword": 1, "newPassword": NEW_PASSWORD},
            {"currentPassword": PASSWORD, "newPassword": "x" * 129},
        ],
    )
    def test_corpo_invalido(self, api_client, user, payload):
        bearer(api_client, tokens.issue_token_pair(user).access)
        assert post(api_client, CHANGE, payload).status_code == 400

    def test_exige_autenticacao(self, api_client):
        response = post(
            api_client, CHANGE, {"currentPassword": PASSWORD, "newPassword": NEW_PASSWORD}
        )
        assert response.status_code == 401

    def test_funciona_sem_loja(self, api_client, user):
        # conta sem loja (ex.: staff) tambem troca a propria senha
        bearer(api_client, tokens.issue_token_pair(user).access)
        response = post(
            api_client, CHANGE, {"currentPassword": PASSWORD, "newPassword": NEW_PASSWORD}
        )
        assert response.status_code == 200

    def test_nao_aceita_user_id_no_corpo(self, api_client, user):
        victim = UserFactory()
        bearer(api_client, tokens.issue_token_pair(user).access)
        post(
            api_client,
            CHANGE,
            {
                "currentPassword": PASSWORD,
                "newPassword": NEW_PASSWORD,
                "userId": str(victim.pk),
                "email": victim.email,
            },
        )
        victim.refresh_from_db()
        assert victim.check_password(PASSWORD)
