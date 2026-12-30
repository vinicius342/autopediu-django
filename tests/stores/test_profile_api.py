import datetime as dt

import pytest

from apps.stores.models import OpeningHour, ScheduledPause
from tests.factories import (
    InvoiceFactory,
    OpeningHourFactory,
    ScheduledPauseFactory,
    SubscriptionFactory,
)

URL = "/api/v1/store"
HOURS_URL = "/api/v1/store/opening-hours"
PAUSES_URL = "/api/v1/store/scheduled-pauses"

PROFILE_KEYS = {
    "id",
    "publicSlug",
    "restaurantName",
    "logoUrl",
    "description",
    "phone",
    "address",
    "openingHours",
    "scheduledPauses",
    "closedForToday",
    "billingBlocked",
    "createdAt",
    "updatedAt",
}


def data(response):
    return response.json()["data"]


class TestGetProfile:
    def test_formato(self, auth_client, store):
        response = auth_client.get(URL)
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert set(body["data"]) == PROFILE_KEYS
        assert body["data"]["id"] == str(store.id)
        assert body["data"]["publicSlug"] == store.public_slug
        assert body["data"]["openingHours"] == []
        assert body["data"]["scheduledPauses"] == []
        assert body["data"]["closedForToday"] is None
        assert body["data"]["billingBlocked"] is False

    def test_nao_expoe_dono_nem_email(self, auth_client, store):
        text = auth_client.get(URL).content.decode()
        assert store.owner.email not in text
        assert "owner" not in text

    def test_horarios_e_pausas_ordenados(self, auth_client, store):
        OpeningHourFactory(store=store, day_of_week=3, start_time=dt.time(18), end_time=dt.time(22))
        OpeningHourFactory(store=store, day_of_week=1, start_time=dt.time(10), end_time=dt.time(14))
        OpeningHourFactory(store=store, day_of_week=1, start_time=dt.time(8), end_time=dt.time(9))
        ScheduledPauseFactory(
            store=store, start_date=dt.date(2026, 12, 30), end_date=dt.date(2026, 12, 31)
        )
        ScheduledPauseFactory(
            store=store, start_date=dt.date(2026, 12, 24), end_date=dt.date(2026, 12, 25)
        )
        body = data(auth_client.get(URL))
        assert [(h["dayOfWeek"], h["startTime"]) for h in body["openingHours"]] == [
            (1, "08:00"),
            (1, "10:00"),
            (3, "18:00"),
        ]
        assert body["openingHours"][0] == {"dayOfWeek": 1, "startTime": "08:00", "endTime": "09:00"}
        assert [p["startDate"] for p in body["scheduledPauses"]] == ["2026-12-24", "2026-12-30"]
        assert set(body["scheduledPauses"][0]) == {"startDate", "startTime", "endDate", "endTime"}

    def test_billing_blocked_calculado(self, auth_client, store):
        sub = SubscriptionFactory(store=store)
        InvoiceFactory(
            subscription=sub,
            due_date=dt.datetime.now(dt.UTC) - dt.timedelta(days=20),
        )
        assert data(auth_client.get(URL))["billingBlocked"] is True

    def test_billing_blocked_dentro_do_prazo(self, auth_client, store):
        InvoiceFactory(
            subscription=SubscriptionFactory(store=store),
            due_date=dt.datetime.now(dt.UTC) - dt.timedelta(days=10),
        )
        assert data(auth_client.get(URL))["billingBlocked"] is False

    def test_numero_de_queries_nao_cresce_com_horarios(
        self, auth_client, store, django_assert_max_num_queries
    ):
        for day in range(7):
            OpeningHourFactory(store=store, day_of_week=day)
        with django_assert_max_num_queries(12):  # constante: inclui auth, throttle e cache
            assert auth_client.get(URL).status_code == 200


class TestPutProfile:
    def test_atualiza_campos(self, auth_client, store):
        response = auth_client.put(
            URL,
            {
                "restaurantName": "Pizzaria Nova",
                "logoUrl": "https://cdn.example.com/logo.png",
                "description": "A melhor",
                "phone": "11988887777",
                "address": "Rua A, 10",
            },
            format="json",
        )
        assert response.status_code == 200
        assert data(response)["restaurantName"] == "Pizzaria Nova"
        store.refresh_from_db()
        assert (store.logo_url, store.description, store.phone, store.address) == (
            "https://cdn.example.com/logo.png",
            "A melhor",
            "11988887777",
            "Rua A, 10",
        )

    def test_campos_de_texto_ausentes_viram_vazio(self, auth_client, store):
        store.description = "antiga"
        store.save()
        auth_client.put(URL, {"restaurantName": "X"}, format="json")
        store.refresh_from_db()
        assert store.description == ""
        assert store.phone == ""

    def test_slug_e_imutavel(self, auth_client, store):
        slug = store.public_slug
        response = auth_client.put(
            URL, {"restaurantName": "Outro Nome Total", "publicSlug": "hack"}, format="json"
        )
        assert response.status_code == 200
        assert data(response)["publicSlug"] == slug
        store.refresh_from_db()
        assert store.public_slug == slug

    def test_campos_controlados_pelo_servidor_sao_ignorados(self, auth_client, store, other_store):
        created = store.created_at
        response = auth_client.put(
            URL,
            {
                "restaurantName": "X",
                "billingBlocked": True,
                "createdAt": "2000-01-01T00:00:00Z",
                "updatedAt": "2000-01-01T00:00:00Z",
                "owner": str(other_store.owner_id),
                "openingHours": [{"dayOfWeek": 1, "startTime": "10:00", "endTime": "12:00"}],
            },
            format="json",
        )
        assert response.status_code == 200
        assert data(response)["billingBlocked"] is False
        assert data(response)["openingHours"] == []
        store.refresh_from_db()
        assert store.created_at == created
        assert store.updated_at.year >= 2026
        assert store.owner_id != other_store.owner_id

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"restaurantName": ""},
            {"restaurantName": "   "},
            {"restaurantName": "x" * 121},
            {"restaurantName": None},
            {"restaurantName": "ok", "phone": "1" * 31},
            {"restaurantName": "ok", "logoUrl": "nao-e-url"},
            {"restaurantName": "ok", "logoUrl": "javascript:alert(1)"},
            {"restaurantName": "ok", "address": "x" * 256},
            {"restaurantName": "ok", "description": "x" * 2001},
            {"restaurantName": "bad\x00name"},
        ],
    )
    def test_validacao(self, auth_client, payload):
        response = auth_client.put(URL, payload, format="json")
        assert response.status_code == 400
        body = response.json()
        assert body["ok"] is False
        assert body["code"] == "VALIDATION_ERROR"
        assert body["errors"]

    def test_corpo_nao_objeto(self, auth_client):
        response = auth_client.put(URL, [1, 2], format="json")
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"

    def test_json_malformado(self, auth_client):
        response = auth_client.put(URL, "{nope", content_type="application/json")
        assert response.status_code == 400
        assert response.json()["code"] == "PARSE_ERROR"

    def test_nome_unicode_e_aceito(self, auth_client):
        response = auth_client.put(URL, {"restaurantName": "Açaí do Zé 🍕"}, format="json")
        assert response.status_code == 200


class TestClosedForToday:
    RESUME = "2030-01-01T15:00:00-03:00"

    def test_define(self, auth_client, store):
        response = auth_client.put(
            URL, {"restaurantName": "X", "closedForToday": {"resumeAt": self.RESUME}}, format="json"
        )
        assert response.status_code == 200
        resume = data(response)["closedForToday"]["resumeAt"]
        assert dt.datetime.fromisoformat(resume.replace("Z", "+00:00")) == dt.datetime(
            2030, 1, 1, 18, 0, tzinfo=dt.UTC
        )
        store.refresh_from_db()
        assert store.closed_for_today_until == dt.datetime(2030, 1, 1, 18, 0, tzinfo=dt.UTC)

    def test_ausente_mantem(self, auth_client, store):
        until = dt.datetime(2030, 1, 1, 18, 0, tzinfo=dt.UTC)
        store.closed_for_today_until = until
        store.save()
        response = auth_client.put(URL, {"restaurantName": "Y"}, format="json")
        assert data(response)["closedForToday"] is not None
        store.refresh_from_db()
        assert store.closed_for_today_until == until

    def test_null_limpa(self, auth_client, store):
        store.closed_for_today_until = dt.datetime(2030, 1, 1, tzinfo=dt.UTC)
        store.save()
        response = auth_client.put(
            URL, {"restaurantName": "Y", "closedForToday": None}, format="json"
        )
        assert data(response)["closedForToday"] is None
        store.refresh_from_db()
        assert store.closed_for_today_until is None

    @pytest.mark.parametrize(
        "value", [{}, {"resumeAt": None}, {"resumeAt": "ontem"}, "2030-01-01", 5]
    )
    def test_invalido(self, auth_client, value):
        response = auth_client.put(
            URL, {"restaurantName": "Y", "closedForToday": value}, format="json"
        )
        assert response.status_code == 400


class TestOpeningHours:
    def test_substituicao_total(self, auth_client, store):
        OpeningHourFactory(store=store, day_of_week=0)
        OpeningHourFactory(store=store, day_of_week=6)
        response = auth_client.put(
            HOURS_URL,
            {
                "openingHours": [
                    {"dayOfWeek": 2, "startTime": "11:00", "endTime": "15:00"},
                    {"dayOfWeek": 2, "startTime": "18:00", "endTime": "02:00"},
                ]
            },
            format="json",
        )
        assert response.status_code == 200
        assert [
            (h["dayOfWeek"], h["startTime"], h["endTime"]) for h in data(response)["openingHours"]
        ] == [
            (2, "11:00", "15:00"),
            (2, "18:00", "02:00"),
        ]
        assert OpeningHour.objects.filter(store=store).count() == 2

    def test_lista_vazia_limpa(self, auth_client, store):
        OpeningHourFactory(store=store)
        response = auth_client.put(HOURS_URL, {"openingHours": []}, format="json")
        assert response.status_code == 200
        assert data(response)["openingHours"] == []
        assert not OpeningHour.objects.filter(store=store).exists()

    def test_nao_afeta_outra_loja(self, auth_client, other_store):
        OpeningHourFactory(store=other_store)
        auth_client.put(HOURS_URL, {"openingHours": []}, format="json")
        assert OpeningHour.objects.filter(store=other_store).count() == 1

    def test_preserva_pausas_e_perfil(self, auth_client, store):
        ScheduledPauseFactory(store=store)
        auth_client.put(
            HOURS_URL,
            {"openingHours": [{"dayOfWeek": 1, "startTime": "10:00", "endTime": "11:00"}]},
            format="json",
        )
        assert ScheduledPause.objects.filter(store=store).count() == 1

    @pytest.mark.parametrize(
        "item",
        [
            {"dayOfWeek": 7, "startTime": "10:00", "endTime": "11:00"},
            {"dayOfWeek": -1, "startTime": "10:00", "endTime": "11:00"},
            {"dayOfWeek": "x", "startTime": "10:00", "endTime": "11:00"},
            {"dayOfWeek": 1, "startTime": "25:00", "endTime": "11:00"},
            {"dayOfWeek": 1, "startTime": "10:61", "endTime": "11:00"},
            {"dayOfWeek": 1, "startTime": "abc", "endTime": "11:00"},
            {"dayOfWeek": 1, "startTime": "", "endTime": "11:00"},
            {"dayOfWeek": 1, "startTime": "10:00"},
            {"dayOfWeek": 1, "endTime": "10:00"},
            {"startTime": "10:00", "endTime": "11:00"},
            None,
            "x",
        ],
    )
    def test_item_invalido(self, auth_client, store, item):
        OpeningHourFactory(store=store)
        response = auth_client.put(HOURS_URL, {"openingHours": [item]}, format="json")
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert OpeningHour.objects.filter(store=store).count() == 1  # nada mudou

    @pytest.mark.parametrize(
        "payload", [{}, {"openingHours": None}, {"openingHours": "x"}, [], {"openingHours": {}}]
    )
    def test_corpo_invalido(self, auth_client, payload):
        assert auth_client.put(HOURS_URL, payload, format="json").status_code == 400

    def test_limite_de_faixas(self, auth_client):
        item = {"dayOfWeek": 1, "startTime": "10:00", "endTime": "11:00"}
        response = auth_client.put(HOURS_URL, {"openingHours": [item] * 101}, format="json")
        assert response.status_code == 400
        ok = auth_client.put(HOURS_URL, {"openingHours": [item] * 100}, format="json")
        assert ok.status_code == 200


def pause(sd="2026-12-24", st="10:00", ed="2026-12-24", et="12:00"):
    return {"startDate": sd, "startTime": st, "endDate": ed, "endTime": et}


class TestScheduledPauses:
    def test_substituicao_total(self, auth_client, store):
        ScheduledPauseFactory(store=store)
        response = auth_client.put(
            PAUSES_URL,
            {"scheduledPauses": [pause(), pause("2026-12-30", "00:00", "2026-12-31", "23:59")]},
            format="json",
        )
        assert response.status_code == 200
        assert data(response)["scheduledPauses"] == [
            pause(),
            pause("2026-12-30", "00:00", "2026-12-31", "23:59"),
        ]
        assert ScheduledPause.objects.filter(store=store).count() == 2

    def test_lista_vazia_limpa(self, auth_client, store):
        ScheduledPauseFactory(store=store)
        auth_client.put(PAUSES_URL, {"scheduledPauses": []}, format="json")
        assert not ScheduledPause.objects.filter(store=store).exists()

    @pytest.mark.parametrize(
        "item",
        [
            pause("2026-12-24", "12:00", "2026-12-24", "10:00"),  # mesmo dia, hora invertida
            pause("2026-12-25", "10:00", "2026-12-24", "12:00"),  # data invertida
            pause("2026-12-25", "00:00", "2026-12-24", "23:59"),
        ],
    )
    def test_inicio_depois_do_fim_e_400_validation_error(self, auth_client, store, item):
        ScheduledPauseFactory(store=store)
        response = auth_client.put(PAUSES_URL, {"scheduledPauses": [item]}, format="json")
        assert response.status_code == 400
        body = response.json()
        assert body["ok"] is False
        assert body["code"] == "VALIDATION_ERROR"
        assert "início" in body["message"]
        assert ScheduledPause.objects.filter(store=store).count() == 1  # nada mudou

    def test_inicio_igual_ao_fim_e_aceito(self, auth_client):
        item = pause("2026-12-24", "10:00", "2026-12-24", "10:00")
        assert (
            auth_client.put(PAUSES_URL, {"scheduledPauses": [item]}, format="json").status_code
            == 200
        )

    def test_um_item_invalido_barra_todos(self, auth_client, store):
        bad = pause("2026-12-25", "10:00", "2026-12-24", "10:00")
        response = auth_client.put(PAUSES_URL, {"scheduledPauses": [pause(), bad]}, format="json")
        assert response.status_code == 400
        assert not ScheduledPause.objects.filter(store=store).exists()

    @pytest.mark.parametrize(
        "item",
        [
            pause(sd="2026-13-40"),
            pause(sd="24/12/2026"),
            pause(sd="2026-12-24T00:00:00Z"),
            pause(sd=""),
            pause(st="25:00"),
            pause(et="ab"),
            {"startDate": "2026-12-24", "startTime": "10:00"},
            None,
        ],
    )
    def test_formatos_invalidos(self, auth_client, item):
        response = auth_client.put(PAUSES_URL, {"scheduledPauses": [item]}, format="json")
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"

    def test_limite(self, auth_client):
        response = auth_client.put(PAUSES_URL, {"scheduledPauses": [pause()] * 201}, format="json")
        assert response.status_code == 400

    def test_nao_afeta_outra_loja(self, auth_client, other_store):
        ScheduledPauseFactory(store=other_store)
        auth_client.put(PAUSES_URL, {"scheduledPauses": []}, format="json")
        assert ScheduledPause.objects.filter(store=other_store).count() == 1
