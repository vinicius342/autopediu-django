"""login / refresh / logout / me."""

import datetime as dt

import pytest
import time_machine
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.accounts.services import tokens
from tests.accounts.conftest import PASSWORD, data, post
from tests.accounts.test_register import _run_threads
from tests.factories import StoreFactory, UserFactory

LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"
INVALID = {"ok": False, "code": "INVALID_CREDENTIALS", "message": "E-mail ou senha inválidos."}
SESSION = {
    "ok": False,
    "code": "INVALID_REFRESH_TOKEN",
    "message": "Sessão inválida ou expirada. Faça login novamente.",
}


def login(client, email="lojista@example.com", password=PASSWORD):
    return post(client, LOGIN, {"email": email, "password": password})


def bearer(client, access):
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    return client


class TestLogin:
    def test_sucesso(self, api_client, user):
        response = login(api_client)
        assert response.status_code == 200
        body = data(response)
        assert set(body) == {"access", "refresh"}
        assert AccessToken(body["access"])["user_id"] == str(user.pk)

    def test_atualiza_last_login(self, api_client, user):
        assert user.last_login is None
        login(api_client)
        user.refresh_from_db()
        assert user.last_login is not None

    def test_claim_store_id(self, api_client, user):
        store = StoreFactory(owner=user)
        body = data(login(api_client))
        assert AccessToken(body["access"])["store_id"] == str(store.pk)
        assert RefreshToken(body["refresh"])["store_id"] == str(store.pk)

    def test_usuario_sem_loja_loga_sem_claim(self, api_client, user):
        body = data(login(api_client))
        assert "store_id" not in AccessToken(body["access"])

    @pytest.mark.parametrize(
        "email", ["LOJISTA@example.com", "Lojista@EXAMPLE.com", " lojista@example.com "]
    )
    def test_email_sem_distinguir_caixa(self, api_client, user, email):
        assert login(api_client, email=email).status_code == 200

    def test_senha_errada(self, api_client, user):
        response = login(api_client, password="errada-123456")
        assert response.status_code == 401
        assert response.json() == INVALID

    def test_usuario_inexistente_mesma_resposta(self, api_client, user):
        wrong_pw = login(api_client, password="errada-123456")
        unknown = login(api_client, email="ninguem@example.com")
        assert unknown.status_code == wrong_pw.status_code == 401
        assert unknown.json() == wrong_pw.json() == INVALID

    def test_conta_inativa_mesma_resposta(self, api_client, user):
        user.is_active = False
        user.save()
        response = login(api_client)
        assert response.status_code == 401
        assert response.json() == INVALID

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"email": "lojista@example.com"},
            {"password": PASSWORD},
            {"email": "nao-email", "password": PASSWORD},
            {"email": "lojista@example.com", "password": ""},
            {"email": "lojista@example.com", "password": 123},
            {"email": ["lojista@example.com"], "password": PASSWORD},
            {"email": "lojista@example.com", "password": "x" * 129},
        ],
    )
    def test_corpo_invalido(self, api_client, user, payload):
        response = post(api_client, LOGIN, payload)
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"

    def test_senha_com_espacos_nas_pontas_nao_e_aparada(self, api_client, db):
        UserFactory(email="a@example.com", password=" com espacos ")
        assert login(api_client, "a@example.com", " com espacos ").status_code == 200
        assert login(api_client, "a@example.com", "com espacos").status_code == 401

    def test_emite_refresh_rastreado_na_blacklist_app(self, api_client, user):
        login(api_client)
        assert OutstandingToken.objects.filter(user=user).count() == 1

    def test_throttle_por_ip_e_email(self, api_client, user):
        for _ in range(5):
            assert login(api_client, password="errada-123456").status_code == 401
        response = login(api_client, password="errada-123456")
        assert response.status_code == 429
        body = response.json()
        assert body["code"] == "RATE_LIMITED"
        assert body["retryAfter"] >= 1
        assert response["Retry-After"]
        # Mesmo com a senha certa, enquanto limitado.
        assert login(api_client).status_code == 429

    def test_throttle_nao_vaza_nem_afeta_outro_email(self, api_client, user):
        for _ in range(6):
            login(api_client, email="ninguem@example.com", password="x" * 10)
        assert login(api_client, email="ninguem@example.com").status_code == 429
        assert login(api_client).status_code == 200  # outro e-mail, mesmo IP

    def test_throttle_e_por_ip(self, user):
        for _ in range(6):
            login(APIClient(REMOTE_ADDR="10.1.1.1"), password="errada-123456")
        assert login(APIClient(REMOTE_ADDR="10.1.1.1")).status_code == 429
        assert login(APIClient(REMOTE_ADDR="10.1.1.2")).status_code == 200

    def test_throttle_caixa_do_email_nao_burla(self, api_client, user):
        for email in ["a@x.com", "A@x.com", "a@X.com", "A@X.COM", " a@x.com", "a@x.com "]:
            login(api_client, email=email, password="errada-123456")
        assert login(api_client, email="a@x.com").status_code == 429

    def test_throttle_restabelece_com_o_tempo(self, api_client, user):
        with time_machine.travel(timezone.now(), tick=False) as traveller:
            for _ in range(5):
                login(api_client, password="errada-123456")
            assert login(api_client).status_code == 429
            traveller.shift(dt.timedelta(seconds=61))
            assert login(api_client).status_code == 200

    def test_corpo_sem_dict_nao_quebra_o_throttle(self, api_client):
        assert post(api_client, LOGIN, [1, 2]).status_code == 400


class TestLoginEmailThrottle:
    def test_20_por_hora_por_email_de_qualquer_ip(self, user):
        for i in range(20):
            client = APIClient(REMOTE_ADDR=f"10.9.{i // 200}.{i % 200 + 1}")
            assert login(client, password="errada-123456").status_code == 401, i
        response = login(APIClient(REMOTE_ADDR="10.9.9.9"))
        assert response.status_code == 429
        assert response.json()["code"] == "RATE_LIMITED"

    def test_nao_afeta_outro_email(self, user):
        for i in range(20):
            login(APIClient(REMOTE_ADDR=f"10.8.0.{i + 1}"), password="errada-123456")
        assert login(APIClient(REMOTE_ADDR="10.8.1.1"), "outro@example.com").status_code == 401

    def test_libera_apos_1_hora(self, user):
        with time_machine.travel(timezone.now(), tick=False) as traveller:
            for i in range(20):
                login(APIClient(REMOTE_ADDR=f"10.7.0.{i + 1}"), password="errada-123456")
            assert login(APIClient(REMOTE_ADDR="10.7.1.1")).status_code == 429
            traveller.shift(dt.timedelta(hours=1, seconds=1))
            assert login(APIClient(REMOTE_ADDR="10.7.1.1")).status_code == 200


class TestForwardedFor:
    """NUM_PROXIES=1 (Railway na frente): vale o ULTIMO item de X-Forwarded-For; itens a
    esquerda sao controlados pelo cliente e nao podem burlar o limite."""

    def _login(self, xff, remote="10.0.0.1"):
        client = APIClient(REMOTE_ADDR=remote, HTTP_X_FORWARDED_FOR=xff)
        return login(client, password="errada-123456")

    def test_ultimo_item_e_o_ip_do_cliente(self, user):
        for i in range(5):
            assert self._login(f"6.6.6.{i}, 203.0.113.7").status_code == 401
        # Mesmo ultimo item, "clientes" diferentes a esquerda: limitado.
        assert self._login("1.2.3.4, 203.0.113.7").status_code == 429

    def test_ultimo_item_diferente_e_outro_cliente(self, user):
        for _ in range(5):
            self._login("1.1.1.1, 203.0.113.7")
        assert self._login("1.1.1.1, 203.0.113.8").status_code == 401

    def test_sem_header_usa_remote_addr(self, user):
        for _ in range(5):
            login(APIClient(REMOTE_ADDR="10.0.5.5"), password="errada-123456")
        assert login(APIClient(REMOTE_ADDR="10.0.5.5"), password="errada-123456").status_code == 429
        assert login(APIClient(REMOTE_ADDR="10.0.5.6"), password="errada-123456").status_code == 401

    def test_cadastro_usa_o_mesmo_ip(self, db):
        def reg(xff):
            client = APIClient(HTTP_X_FORWARDED_FOR=xff)
            return post(client, "/api/v1/auth/register", {})

        for i in range(5):
            assert reg(f"9.9.9.{i}, 198.51.100.1").status_code == 400
        assert reg("8.8.8.8, 198.51.100.1").status_code == 429


class TestRefresh:
    def _login_tokens(self, client):
        return data(login(client))

    def test_rotaciona(self, api_client, user):
        first = self._login_tokens(api_client)
        response = post(api_client, REFRESH, {"refresh": first["refresh"]})
        assert response.status_code == 200
        second = data(response)
        assert set(second) == {"access", "refresh"}
        assert second["refresh"] != first["refresh"]
        assert AccessToken(second["access"])["user_id"] == str(user.pk)
        assert BlacklistedToken.objects.count() == 1

    def test_novo_refresh_funciona_e_o_antigo_nao(self, api_client, user):
        first = self._login_tokens(api_client)
        second = data(post(api_client, REFRESH, {"refresh": first["refresh"]}))
        assert post(api_client, REFRESH, {"refresh": second["refresh"]}).status_code == 200
        reused = post(api_client, REFRESH, {"refresh": first["refresh"]})
        assert reused.status_code == 401
        assert reused.json() == SESSION

    def test_mantem_claim_store_id(self, api_client, user):
        store = StoreFactory(owner=user)
        first = self._login_tokens(api_client)
        second = data(post(api_client, REFRESH, {"refresh": first["refresh"]}))
        assert AccessToken(second["access"])["store_id"] == str(store.pk)

    def test_access_token_nao_serve_como_refresh(self, api_client, user):
        first = self._login_tokens(api_client)
        response = post(api_client, REFRESH, {"refresh": first["access"]})
        assert response.status_code == 401

    @pytest.mark.parametrize("token", ["lixo", "a.b.c", "x" * 500])
    def test_token_malformado(self, api_client, token):
        response = post(api_client, REFRESH, {"refresh": token})
        assert response.status_code == 401
        assert response.json() == SESSION

    @pytest.mark.parametrize(
        "payload", [{}, {"refresh": ""}, {"refresh": 5}, {"refresh": "x" * 2049}]
    )
    def test_corpo_invalido(self, api_client, payload):
        assert post(api_client, REFRESH, payload).status_code == 400

    def test_expirado(self, api_client, user):
        first = self._login_tokens(api_client)
        with time_machine.travel(timezone.now() + dt.timedelta(days=8), tick=False):
            response = post(api_client, REFRESH, {"refresh": first["refresh"]})
        assert response.status_code == 401
        assert response.json() == SESSION

    def test_access_expira_em_15_minutos(self, api_client, user):
        first = self._login_tokens(api_client)
        bearer(api_client, first["access"])
        assert api_client.get(ME).status_code == 200
        with time_machine.travel(timezone.now() + dt.timedelta(minutes=16), tick=False):
            response = api_client.get(ME)
        assert response.status_code == 401
        assert response.json() == {
            "ok": False,
            "message": "Sessão inválida ou expirada. Faça login novamente.",
        }

    def test_usuario_inativo_nao_renova(self, api_client, user):
        first = self._login_tokens(api_client)
        user.is_active = False
        user.save()
        assert post(api_client, REFRESH, {"refresh": first["refresh"]}).status_code == 401

    def test_usuario_removido_nao_renova(self, api_client, user):
        first = self._login_tokens(api_client)
        user.delete()
        assert post(api_client, REFRESH, {"refresh": first["refresh"]}).status_code == 401

    def test_refresh_de_chave_diferente_rejeitado(self, api_client, user, settings):
        first = self._login_tokens(api_client)
        forged = first["refresh"][:-4] + "AAAA"
        assert post(api_client, REFRESH, {"refresh": forged}).status_code == 401


@pytest.mark.django_db(transaction=True)
def test_refresh_concorrente_so_um_vence():
    user = UserFactory(email="lojista@example.com")
    refresh = tokens.issue_token_pair(user).refresh

    def attempt(i):
        return post(APIClient(REMOTE_ADDR=f"10.2.0.{i + 1}"), REFRESH, {"refresh": refresh})

    responses = _run_threads(4, attempt)
    assert sorted(r.status_code for r in responses) == [200, 401, 401, 401]
    assert BlacklistedToken.objects.count() == 1


class TestLogout:
    def test_revoga_o_refresh(self, api_client, user):
        pair = data(login(api_client))
        bearer(api_client, pair["access"])
        response = post(api_client, LOGOUT, {"refresh": pair["refresh"]})
        assert response.status_code == 204
        assert response.content == b""
        assert post(APIClient(), REFRESH, {"refresh": pair["refresh"]}).status_code == 401

    def test_idempotente(self, api_client, user):
        pair = data(login(api_client))
        bearer(api_client, pair["access"])
        assert post(api_client, LOGOUT, {"refresh": pair["refresh"]}).status_code == 204
        assert post(api_client, LOGOUT, {"refresh": pair["refresh"]}).status_code == 204

    def test_refresh_invalido_ou_expirado_e_204(self, api_client, user):
        bearer(api_client, data(login(api_client))["access"])
        assert post(api_client, LOGOUT, {"refresh": "lixo"}).status_code == 204

    def test_nao_exige_access(self, api_client, user):
        """Logout so com o refresh: revoga mesmo sem access (ou com ele vencido)."""
        pair = data(login(api_client))
        assert post(APIClient(), LOGOUT, {"refresh": pair["refresh"]}).status_code == 204
        assert post(APIClient(), REFRESH, {"refresh": pair["refresh"]}).status_code == 401

    def test_access_vencido_no_header_e_ignorado(self, api_client, user):
        pair = data(login(api_client))
        bearer(api_client, "token.vencido.invalido")
        assert post(api_client, LOGOUT, {"refresh": pair["refresh"]}).status_code == 204
        assert post(APIClient(), REFRESH, {"refresh": pair["refresh"]}).status_code == 401

    def test_access_nao_serve_como_refresh(self, api_client, user):
        pair = data(login(api_client))
        assert post(APIClient(), LOGOUT, {"refresh": pair["access"]}).status_code == 204
        assert BlacklistedToken.objects.count() == 0
        assert post(APIClient(), REFRESH, {"refresh": pair["refresh"]}).status_code == 200

    def test_revoga_so_o_refresh_informado(self, api_client, user):
        other = UserFactory()
        other_pair = tokens.issue_token_pair(other)
        mine = data(login(api_client))
        assert post(APIClient(), LOGOUT, {"refresh": other_pair.refresh}).status_code == 204
        assert post(APIClient(), REFRESH, {"refresh": mine["refresh"]}).status_code == 200

    def test_corpo_invalido(self, api_client, user):
        assert post(APIClient(), LOGOUT, {}).status_code == 400

    def test_logout_mantem_outras_sessoes(self, api_client, user):
        a = data(login(api_client))
        b = data(login(APIClient()))
        bearer(api_client, a["access"])
        post(api_client, LOGOUT, {"refresh": a["refresh"]})
        assert post(APIClient(), REFRESH, {"refresh": b["refresh"]}).status_code == 200


class TestMe:
    def test_com_loja(self, api_client, store):
        pair = tokens.issue_token_pair(store.owner)
        bearer(api_client, pair.access)
        response = api_client.get(ME)
        assert response.status_code == 200
        body = data(response)
        assert body["user"] == {"id": str(store.owner.pk), "email": store.owner.email}
        assert body["store"]["id"] == str(store.pk)
        assert body["store"]["publicSlug"] == store.public_slug
        assert "openingHours" in body["store"]

    def test_sem_loja(self, api_client, user):
        bearer(api_client, tokens.issue_token_pair(user).access)
        body = data(api_client.get(ME))
        assert body["store"] is None
        assert body["user"]["email"] == user.email

    def test_nao_expoe_hash_da_senha(self, api_client, user):
        bearer(api_client, tokens.issue_token_pair(user).access)
        assert "password" not in api_client.get(ME).content.decode().lower()

    def test_sem_token(self, api_client):
        assert api_client.get(ME).status_code == 401

    def test_refresh_nao_serve_como_access(self, api_client, user):
        bearer(api_client, tokens.issue_token_pair(user).refresh)
        assert api_client.get(ME).status_code == 401

    def test_conta_inativa(self, api_client, user):
        bearer(api_client, tokens.issue_token_pair(user).access)
        user.is_active = False
        user.save()
        assert api_client.get(ME).status_code == 401


class TestTokensService:
    def test_revoke_all(self, user):
        pairs = [tokens.issue_token_pair(user) for _ in range(3)]
        assert tokens.revoke_all_refresh_tokens(user) == 3
        assert tokens.revoke_all_refresh_tokens(user) == 0
        for pair in pairs:
            with pytest.raises(tokens.InvalidRefreshToken):
                tokens.rotate_refresh_token(pair.refresh)
