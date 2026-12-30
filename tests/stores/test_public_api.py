import datetime as dt

from rest_framework.throttling import AnonRateThrottle

from tests.factories import (
    InvoiceFactory,
    OpeningHourFactory,
    ScheduledPauseFactory,
    StoreFactory,
    SubscriptionFactory,
)

URL = "/api/v1/public/stores/by-slug/{}"

PUBLIC_KEYS = {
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
}


def test_perfil_publico(api_client, store):
    OpeningHourFactory(store=store, day_of_week=1)
    ScheduledPauseFactory(store=store)
    response = api_client.get(URL.format(store.public_slug))
    assert response.status_code == 200
    body = response.json()["data"]
    assert set(body) == PUBLIC_KEYS
    assert body["id"] == str(store.id)
    assert body["restaurantName"] == store.restaurant_name
    assert len(body["openingHours"]) == 1
    assert len(body["scheduledPauses"]) == 1


def test_sem_owner_nem_email_nem_datas(api_client, store):
    text = api_client.get(URL.format(store.public_slug)).content.decode()
    assert store.owner.email not in text
    assert "owner" not in text.lower()
    assert "email" not in text.lower()
    assert "createdAt" not in text
    assert "updatedAt" not in text


def test_slug_inexistente_404(api_client, db):
    response = api_client.get(URL.format("nao-existe"))
    assert response.status_code == 404
    assert response.json() == {"ok": False, "code": "NOT_FOUND", "message": "Não encontrado."}


def test_slug_e_exato(api_client, store):
    assert api_client.get(URL.format(store.public_slug.upper())).status_code == 404
    assert api_client.get(URL.format(store.public_slug[:-1])).status_code == 404


def test_nao_mistura_lojas(api_client, store):
    other = StoreFactory(restaurant_name="Outra Loja")
    assert api_client.get(URL.format(other.public_slug)).json()["data"]["id"] == str(other.id)


def test_billing_blocked_publico_e_calculado(api_client, store):
    InvoiceFactory(
        subscription=SubscriptionFactory(store=store),
        due_date=dt.datetime.now(dt.UTC) - dt.timedelta(days=30),
    )
    assert api_client.get(URL.format(store.public_slug)).json()["data"]["billingBlocked"] is True


def test_closed_for_today_publico(api_client, store):
    store.closed_for_today_until = dt.datetime(2030, 1, 1, 12, 0, tzinfo=dt.UTC)
    store.save()
    body = api_client.get(URL.format(store.public_slug)).json()["data"]
    assert body["closedForToday"] == {"resumeAt": "2030-01-01T12:00:00Z"}


def test_token_invalido_e_ignorado(api_client, store):
    api_client.credentials(HTTP_AUTHORIZATION="Bearer lixo")
    assert api_client.get(URL.format(store.public_slug)).status_code == 200


def test_metodos_de_escrita_nao_permitidos(auth_client, store):
    assert auth_client.put(URL.format(store.public_slug), {}, format="json").status_code == 405
    assert auth_client.delete(URL.format(store.public_slug)).status_code == 405


def test_throttle_anon_retorna_429(api_client, store, monkeypatch):
    monkeypatch.setitem(AnonRateThrottle.THROTTLE_RATES, "anon", "2/min")
    url = URL.format(store.public_slug)
    assert api_client.get(url).status_code == 200
    assert api_client.get(url).status_code == 200
    response = api_client.get(url)
    assert response.status_code == 429
    body = response.json()
    assert body["code"] == "RATE_LIMITED"
    assert body["retryAfter"] >= 1
    assert "Retry-After" in response


def test_throttle_vale_para_settings_e_area_de_entrega(api_client, store, monkeypatch):
    monkeypatch.setitem(AnonRateThrottle.THROTTLE_RATES, "anon", "1/min")
    assert api_client.get(f"/api/v1/public/stores/{store.id}/settings").status_code == 200
    assert api_client.get(f"/api/v1/public/stores/{store.id}/delivery-area").status_code == 429
