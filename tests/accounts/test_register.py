import datetime as dt
import threading
import uuid

import pytest
import time_machine
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.services import register as register_service
from apps.billing.models import Subscription
from apps.stores.models import Store, StoreSettings
from tests.accounts.conftest import PASSWORD, data, post, register_payload
from tests.factories import StoreFactory

URL = "/api/v1/auth/register"
User = get_user_model()


OWNER = {
    "email": "a@example.com",
    "password": PASSWORD,
    "restaurant_name": "Loja",
    "phone": "11999990000",
}


def counts():
    return (
        User.objects.count(),
        Store.objects.count(),
        StoreSettings.objects.count(),
        Subscription.objects.count(),
    )


class TestRegisterSucesso:
    def test_cria_tudo_e_devolve_tokens(self, api_client):
        response = post(api_client, URL, register_payload())
        assert response.status_code == 201
        body = data(response)
        assert set(body) == {"access", "refresh", "user", "store"}
        assert set(body["user"]) == {"id", "email"}
        assert body["user"]["email"] == "dono@example.com"
        assert "password" not in str(body)
        store = body["store"]
        assert store["restaurantName"] == "Pizzaria do Zé"
        assert store["phone"] == "(11) 99999-0000"
        assert store["publicSlug"] == "pizzaria-do-ze"
        assert store["billingBlocked"] is False
        assert counts() == (1, 1, 1, 1)

    def test_senha_hasheada_e_usuario_comum(self, api_client):
        post(api_client, URL, register_payload())
        user = User.objects.get()
        assert user.check_password(PASSWORD)
        assert user.password != PASSWORD
        assert not user.is_staff
        assert not user.is_superuser
        assert user.last_login is not None

    def test_access_serve_para_rotas_privadas_e_tem_store_id(self, api_client):
        body = data(post(api_client, URL, register_payload()))
        token = AccessToken(body["access"])
        assert token["store_id"] == body["store"]["id"]
        api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {body['access']}")
        assert api_client.get("/api/v1/store").status_code == 200
        assert api_client.get("/api/v1/auth/me").status_code == 200

    def test_assinatura_trial(self, api_client, settings):
        settings.BILLING_PRICE_CENTS = 4590
        settings.TRIAL_PERIOD_MONTHS = 3
        with time_machine.travel(dt.datetime(2026, 11, 30, 15, 0, tzinfo=dt.UTC), tick=False):
            post(api_client, URL, register_payload())
        sub = Subscription.objects.get()
        assert sub.store.owner.email == "dono@example.com"
        assert sub.plan == "basic"
        assert sub.price_cents == 4590
        assert sub.status == "active"
        assert sub.is_trial is True
        assert sub.trial_ends_at == dt.date(2027, 2, 28)
        assert sub.current_period_start == dt.date(2026, 11, 1)
        assert sub.current_period_end == dt.date(2026, 12, 1)
        assert sub.next_billing_date == dt.date(2026, 12, 1)

    def test_data_do_cadastro_usa_fuso_da_loja(self, api_client):
        # 01:30 UTC de 1/dez = 22:30 de 30/nov em Sao Paulo.
        with time_machine.travel(dt.datetime(2026, 12, 1, 1, 30, tzinfo=dt.UTC), tick=False):
            post(api_client, URL, register_payload())
        assert Subscription.objects.get().current_period_start == dt.date(2026, 11, 1)

    def test_settings_padrao(self, api_client):
        post(api_client, URL, register_payload())
        settings_row = StoreSettings.objects.get()
        assert settings_row.orders_sound_enabled is True
        assert settings_row.printer_copies == 1
        assert settings_row.payment_methods  # normalizado com os padroes

    def test_email_preserva_caixa_original_mas_dominio_normalizado(self, api_client):
        post(api_client, URL, register_payload(email="  Dono.Silva@EXAMPLE.com "))
        assert User.objects.get().email == "Dono.Silva@example.com"

    def test_nome_com_espacos_e_aparado(self, api_client):
        response = post(api_client, URL, register_payload(restaurantName="  Pizza Bela  "))
        assert data(response)["store"]["restaurantName"] == "Pizza Bela"

    def test_slug_colide_ganha_sufixo(self, api_client):
        StoreFactory(public_slug="pizzaria-do-ze")
        response = post(api_client, URL, register_payload())
        slug = data(response)["store"]["publicSlug"]
        store_id = data(response)["store"]["id"]
        assert slug == f"pizzaria-do-ze-{uuid.UUID(store_id).hex[:6]}"

    def test_nome_so_com_simbolos_vira_slug_padrao(self, api_client):
        response = post(api_client, URL, register_payload(restaurantName="!!!"))
        assert data(response)["store"]["publicSlug"] == "loja"

    def test_dono_nao_vem_do_corpo(self, api_client):
        other = StoreFactory()
        response = post(
            api_client,
            URL,
            register_payload(ownerId=str(other.owner_id), storeId=str(other.id), isStaff=True),
        )
        assert response.status_code == 201
        assert User.objects.get(email="dono@example.com").is_staff is False
        assert Store.objects.count() == 2


class TestRegisterValidacao:
    def test_email_repetido(self, api_client):
        post(api_client, URL, register_payload())
        response = post(api_client, URL, register_payload(restaurantName="Outra"))
        assert response.status_code == 400
        assert response.json() == {
            "ok": False,
            "code": "EMAIL_IN_USE",
            "message": "Este e-mail já está cadastrado.",
        }
        assert counts() == (1, 1, 1, 1)

    @pytest.mark.parametrize(
        "variant", ["DONO@EXAMPLE.COM", "Dono@Example.Com", " dono@example.com "]
    )
    def test_email_repetido_sem_distinguir_caixa(self, api_client, variant):
        post(api_client, URL, register_payload())
        response = post(api_client, URL, register_payload(email=variant))
        assert response.status_code == 400
        assert response.json()["code"] == "EMAIL_IN_USE"
        assert User.objects.count() == 1

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"email": "dono@example.com"},
            register_payload(email=""),
            register_payload(email="nao-e-email"),
            register_payload(email="a" * 250 + "@x.com"),
            register_payload(email=123),
            register_payload(email=None),
            register_payload(email=["a@b.com"]),
            register_payload(password=""),
            register_payload(password=12345678),
            register_payload(password="a" * 129),
            register_payload(restaurantName=""),
            register_payload(restaurantName="   "),
            register_payload(restaurantName="x" * 121),
            register_payload(restaurantName=123),
            register_payload(restaurantName="a\x00b"),
            register_payload(phone=""),
            register_payload(phone="123"),
            register_payload(phone="abc-defg-hijk"),
            register_payload(phone="1" * 31),
            register_payload(phone=11999990000),
            register_payload(phone="11999990000; DROP TABLE"),
            register_payload(phone="<b>11999990000</b>"),
            register_payload(phone="\uff11" * 11),
            register_payload(phone="+++++++++++++"),
        ],
    )
    def test_corpo_invalido_da_400_sem_criar_nada(self, api_client, payload):
        response = post(api_client, URL, payload)
        assert response.status_code == 400
        body = response.json()
        assert body["ok"] is False
        assert body["code"] == "VALIDATION_ERROR"
        assert counts() == (0, 0, 0, 0)

    @pytest.mark.parametrize(
        "password",
        ["curta1", "12345678", "password", "dono@example.com", "dono@example.com1"],
    )
    def test_senha_fraca_rejeitada_pelos_validators(self, api_client, password):
        response = post(api_client, URL, register_payload(password=password))
        assert response.status_code == 400
        body = response.json()
        assert body["code"] == "VALIDATION_ERROR"
        assert "password" in body["errors"]
        assert counts() == (0, 0, 0, 0)

    def test_senha_de_8_caracteres_aceita(self, api_client):
        assert post(api_client, URL, register_payload(password="Zq9!vk2m")).status_code == 201

    @pytest.mark.parametrize("phone", ["11999990000", "(11) 99999-0000", "+55 11 99999.0000"])
    def test_telefones_aceitos(self, api_client, phone):
        assert post(api_client, URL, register_payload(phone=phone)).status_code == 201

    def test_corpo_nao_json(self, api_client):
        response = api_client.post(URL, "{nao-json", content_type="application/json")
        assert response.status_code == 400
        assert response.json()["code"] == "PARSE_ERROR"

    def test_corpo_lista(self, api_client):
        assert post(api_client, URL, [1, 2]).status_code == 400

    def test_exige_post(self, api_client):
        assert api_client.get(URL).status_code == 405

    def test_com_token_invalido_ainda_funciona_pois_e_publica(self, api_client):
        api_client.credentials(HTTP_AUTHORIZATION="Bearer lixo")
        assert post(api_client, URL, register_payload()).status_code == 201


class TestRegisterAtomico:
    def test_falha_na_assinatura_desfaz_tudo(self, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("falha no billing")

        monkeypatch.setattr(register_service, "create_trial_subscription", boom)
        with pytest.raises(RuntimeError, match="billing"):
            register_service.register_owner(
                email="a@example.com",
                password=PASSWORD,
                restaurant_name="Loja",
                phone="11999990000",
            )
        assert counts() == (0, 0, 0, 0)

    def test_falha_nas_settings_desfaz_tudo(self, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("falha nas settings")

        monkeypatch.setattr(register_service, "upsert_store_settings", boom)
        with pytest.raises(RuntimeError):
            register_service.register_owner(
                email="a@example.com",
                password=PASSWORD,
                restaurant_name="Loja",
                phone="11999990000",
            )
        assert counts() == (0, 0, 0, 0)

    def test_falha_na_loja_desfaz_usuario(self, monkeypatch):
        monkeypatch.setattr(
            Store.objects, "create", lambda **kw: (_ for _ in ()).throw(RuntimeError("x"))
        )
        with pytest.raises(RuntimeError):
            register_service.register_owner(
                email="a@example.com",
                password=PASSWORD,
                restaurant_name="Loja",
                phone="11999990000",
            )
        assert counts() == (0, 0, 0, 0)

    def test_api_devolve_500_json_e_nao_deixa_lixo(self, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("falha")

        monkeypatch.setattr(register_service, "create_trial_subscription", boom)
        client = APIClient(raise_request_exception=False)
        response = post(client, URL, register_payload())
        assert response.status_code == 500
        assert counts() == (0, 0, 0, 0)
        # Depois da falha o mesmo e-mail pode se cadastrar.
        monkeypatch.undo()
        assert post(client, URL, register_payload()).status_code == 201

    def test_corrida_no_slug_tenta_de_novo_com_sufixo(self, monkeypatch):
        StoreFactory(public_slug="loja-x")
        # Simula a corrida: a consulta previa nao viu o slug que outro cadastro acabou de gravar.
        monkeypatch.setattr(register_service, "generate_public_slug", lambda name, sid: "loja-x")
        result = register_service.register_owner(**{**OWNER, "restaurant_name": "Loja X"})
        assert result.store.public_slug == f"loja-x-{result.store.id.hex[:6]}"
        assert counts() == (2, 2, 1, 1)  # o StoreFactory nao cria settings/assinatura

    def test_outra_integrity_error_na_loja_nao_e_engolida(self, monkeypatch):
        from django.db import IntegrityError

        def boom(**kwargs):
            raise IntegrityError("outra constraint")

        monkeypatch.setattr(Store.objects, "create", boom)
        with pytest.raises(IntegrityError):
            register_service.register_owner(**OWNER)
        assert counts() == (0, 0, 0, 0)

    def test_integrity_error_do_usuario_que_nao_e_email_propaga(self, monkeypatch):
        from django.db import IntegrityError

        def boom(*args, **kwargs):
            raise IntegrityError("outra")

        monkeypatch.setattr(User.objects, "create_user", boom)
        with pytest.raises(IntegrityError):
            register_service.register_owner(**OWNER)

    def test_slug_sem_saida_desfaz_tudo(self, monkeypatch):
        StoreFactory(public_slug="loja-x")
        monkeypatch.setattr(register_service, "generate_public_slug", lambda name, sid: "loja-x")
        monkeypatch.setattr(
            register_service, "slugify_store_name", lambda name: "loja-x"
        )  # sufixo nunca bate com o existente, entao forca colisao via uuid fixo
        fixed = uuid.uuid4()
        existing = StoreFactory(public_slug=f"loja-x-{fixed.hex[:6]}")
        monkeypatch.setattr(register_service.uuid, "uuid4", lambda: fixed)
        before = Store.objects.count()
        assert existing.pk != fixed
        with pytest.raises(RuntimeError, match="slug"):
            register_service.register_owner(**{**OWNER, "restaurant_name": "Loja X"})
        assert Store.objects.count() == before
        assert not User.objects.filter(email="a@example.com").exists()


def _run_threads(n, fn):
    barrier = threading.Barrier(n)
    results = [None] * n

    def worker(i):
        try:
            barrier.wait(timeout=10)
            results[i] = fn(i)
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return results


@pytest.mark.django_db(transaction=True)
class TestRegisterConcorrencia:
    def test_mesmo_email_com_caixas_diferentes_so_um_vence(self):
        emails = ["dono@example.com", "DONO@example.com", "Dono@Example.com", "dOnO@example.COM"]

        def attempt(i):
            client = APIClient(REMOTE_ADDR=f"10.0.0.{i + 1}")
            return post(client, URL, register_payload(email=emails[i]))

        responses = _run_threads(len(emails), attempt)
        statuses = sorted(r.status_code for r in responses)
        assert statuses == [201, 400, 400, 400], statuses
        for r in responses:
            if r.status_code == 400:
                assert r.json()["code"] == "EMAIL_IN_USE"
        assert counts() == (1, 1, 1, 1)

    def test_mesmo_nome_de_loja_gera_slugs_distintos(self):
        def attempt(i):
            client = APIClient(REMOTE_ADDR=f"10.0.1.{i + 1}")
            return post(client, URL, register_payload(email=f"u{i}@example.com"))

        responses = _run_threads(4, attempt)
        assert [r.status_code for r in responses] == [201] * 4
        slugs = list(Store.objects.values_list("public_slug", flat=True))
        assert len(set(slugs)) == 4
        assert counts() == (4, 4, 4, 4)
