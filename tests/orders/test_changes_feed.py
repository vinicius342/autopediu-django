"""GET /orders/changes: feed de polling (cursor, sobreposicao de 5 s, removidos, throttle)."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine

from apps.orders.models import Order
from tests.factories import OrderFactory
from tests.utils import owner_client

SP = ZoneInfo("America/Sao_Paulo")
NOON = dt.datetime(2026, 12, 31, 12, 0, tzinfo=SP)
URL = "/api/v1/orders/changes"


@pytest.fixture(autouse=True)
def frozen():
    with time_machine.travel(NOON, tick=False) as traveller:
        yield traveller


@pytest.fixture
def client(store):
    return owner_client(store)


def stamp(order, when, **fields):
    Order.objects.filter(pk=order.pk).update(created_at=when, updated_at=when, **fields)


def feed(client, **params):
    response = client.get(URL, params)
    assert response.status_code == 200, response.content
    return response.json()["data"]


def test_sem_since_devolve_os_pedidos_de_hoje_e_o_cursor(client, store):
    today = OrderFactory(store=store)
    stamp(today, NOON)
    old = OrderFactory(store=store)
    stamp(old, NOON - dt.timedelta(days=2))
    data = feed(client)
    assert [o["id"] for o in data["orders"]] == [str(today.pk)]
    assert data["deletedIds"] == []
    assert data["cursor"] == "2026-12-31T15:00:00Z"  # NOON em UTC, com Z


def test_com_since_devolve_so_o_que_mudou_desde_o_cursor(client, store):
    before = OrderFactory(store=store)
    stamp(before, NOON - dt.timedelta(minutes=10))
    cursor = feed(client)["cursor"]
    new = OrderFactory(store=store)
    stamp(new, NOON + dt.timedelta(seconds=30))
    data = feed(client, since=cursor)
    assert [o["id"] for o in data["orders"]] == [str(new.pk)]


def test_pedido_antigo_alterado_aparece_no_feed(client, store):
    old = OrderFactory(store=store)
    stamp(old, NOON - dt.timedelta(days=5))
    cursor = feed(client)["cursor"]
    assert feed(client, since=cursor)["orders"] == []
    assert (
        client.patch(f"/api/v1/orders/{old.pk}", {"status": "ready"}, format="json").status_code
        == 200
    )
    data = feed(client, since=cursor)
    assert [(o["id"], o["status"]) for o in data["orders"]] == [(str(old.pk), "ready")]


def test_sobreposicao_de_5_segundos_reentrega_mudanca_recem_commitada(client, store):
    order = OrderFactory(store=store)
    stamp(order, NOON - dt.timedelta(seconds=4))  # 4 s antes do cursor: ainda dentro da janela
    assert [o["id"] for o in feed(client, since="2026-12-31T15:00:00Z")["orders"]] == [
        str(order.pk)
    ]
    stamp(order, NOON - dt.timedelta(seconds=6))  # 6 s antes: fora
    assert feed(client, since="2026-12-31T15:00:00Z")["orders"] == []


def test_removidos_vao_em_deleted_ids_e_nao_em_orders(client, store):
    order = OrderFactory(store=store)
    stamp(order, NOON - dt.timedelta(hours=1))
    cursor = feed(client)["cursor"]
    assert client.delete(f"/api/v1/orders/{order.pk}").status_code == 200
    data = feed(client, since=cursor)
    assert data["deletedIds"] == [str(order.pk)]
    assert data["orders"] == []
    # nao aparece mais no feed sem cursor
    assert feed(client)["orders"] == []


def test_removido_ha_muito_tempo_nao_volta_em_deleted_ids(client, store):
    order = OrderFactory(store=store)
    stamp(order, NOON - dt.timedelta(days=3), deleted_at=NOON - dt.timedelta(days=3))
    assert feed(client, since="2026-12-31T14:59:00Z")["deletedIds"] == []


def test_isolamento_entre_lojas_no_feed(client, store, other_store):
    mine = OrderFactory(store=store)
    theirs = OrderFactory(store=other_store)
    gone = OrderFactory(store=other_store, deleted_at=NOON)
    stamp(mine, NOON)
    stamp(theirs, NOON)
    data = feed(client, since="2026-12-31T14:00:00Z")
    assert [o["id"] for o in data["orders"]] == [str(mine.pk)]
    assert data["deletedIds"] == []
    assert str(gone.pk) not in str(data)


def test_ordem_por_updated_at_e_itens_incluidos(client, store):
    first, second = OrderFactory(store=store), OrderFactory(store=store)
    stamp(first, NOON - dt.timedelta(seconds=2))
    stamp(second, NOON - dt.timedelta(seconds=1))
    data = feed(client, since="2026-12-31T14:59:00Z")
    assert [o["id"] for o in data["orders"]] == [str(first.pk), str(second.pk)]
    assert all("items" in o for o in data["orders"])


@pytest.mark.parametrize(
    "since", ["ontem", "2026-12-31", "123", "2026-13-40T00:00:00Z", "2026-12-31T15:00:00"]
)
def test_since_invalido_400(client, since):
    response = client.get(URL, {"since": since})
    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_since_aceita_offset_e_cursor_devolvido_e_reutilizavel(client, store):
    order = OrderFactory(store=store)
    stamp(order, NOON)
    assert len(feed(client, since="2026-12-31T11:59:00-03:00")["orders"]) == 1
    cursor = feed(client)["cursor"]
    assert feed(client, since=cursor)["orders"][0]["id"] == str(order.pk)  # dentro da sobreposicao


def test_since_no_futuro_nao_devolve_nada(client, store):
    stamp(OrderFactory(store=store), NOON)
    assert feed(client, since="2030-01-01T00:00:00Z")["orders"] == []


def test_exige_login_e_loja(api_client):
    assert api_client.get(URL).status_code == 401


def test_throttle_de_120_por_minuto_por_usuario_nao_consome_a_cota_geral(client, other_store):
    for i in range(120):
        assert client.get(URL).status_code == 200, i
    blocked = client.get(URL)
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "RATE_LIMITED"
    assert int(blocked["Retry-After"]) >= 1
    # outro usuario nao e afetado; o mesmo usuario segue usando as demais rotas
    assert owner_client(other_store).get(URL).status_code == 200
    assert client.get("/api/v1/orders").status_code == 200


def test_cota_renova_depois_de_um_minuto(client, frozen):
    for _ in range(120):
        client.get(URL)
    assert client.get(URL).status_code == 429
    frozen.shift(dt.timedelta(seconds=61))
    assert client.get(URL).status_code == 200


def test_cursor_e_lido_antes_da_consulta(client, store, monkeypatch):
    """Um pedido gravado DURANTE a consulta fica depois do cursor e entra na proxima."""
    from apps.orders import selectors

    original = selectors.store_orders_changed_since
    created = {}

    def racing(store_, since):
        created["order"] = OrderFactory(store=store_)  # chega no meio da leitura
        return original(store_, since)

    monkeypatch.setattr(selectors, "store_orders_changed_since", racing)
    first = feed(client, since="2026-12-31T14:00:00Z")
    next_page = feed(client, since=first["cursor"])
    assert str(created["order"].pk) in [o["id"] for o in next_page["orders"]]
