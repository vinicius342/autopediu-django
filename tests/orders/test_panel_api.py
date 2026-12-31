"""Painel do lojista: listagem, detalhe, PATCH (D9), soft delete e isolamento entre lojas."""

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest
import time_machine
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.orders.models import Order
from tests.factories import OrderFactory, OrderItemFactory, StoreFactory
from tests.utils import owner_client

SP = ZoneInfo("America/Sao_Paulo")
NOON = dt.datetime(2026, 12, 31, 12, 0, tzinfo=SP)


@pytest.fixture
def frozen():  # antes de `panel`: o JWT e emitido ja no relogio congelado
    with time_machine.travel(NOON, tick=False):
        yield


def make_order(store, created, **fields):
    order = OrderFactory(store=store, **fields)
    Order.objects.filter(pk=order.pk).update(created_at=created, updated_at=created)
    order.refresh_from_db()
    return order


def ids(response):
    assert response.status_code == 200, response.content
    return [o["id"] for o in response.json()["data"]]


@pytest.fixture
def panel(frozen, store, other_store):
    return owner_client(store), store, other_store


def test_lista_padrao_e_hoje_no_fuso_da_loja_do_mais_novo_ao_mais_antigo(panel, frozen):
    client, store, _ = panel
    morning = make_order(store, NOON.replace(hour=8))
    evening = make_order(store, NOON.replace(hour=20))
    last_night = make_order(store, NOON.replace(day=30, hour=23, minute=59))  # ontem
    tomorrow = make_order(store, NOON.replace(year=2027, month=1, day=1, hour=0, minute=0))
    assert ids(client.get("/api/v1/orders")) == [str(evening.pk), str(morning.pk)]
    assert str(last_night.pk) not in ids(client.get("/api/v1/orders"))
    assert str(tomorrow.pk) not in ids(client.get("/api/v1/orders"))


def test_virada_do_dia_usa_o_fuso_de_sao_paulo_e_nao_utc(panel, frozen):
    client, store, _ = panel
    # 23:30 SP de hoje = 02:30 UTC de amanha: continua sendo "hoje" para a loja.
    late = make_order(store, NOON.replace(hour=23, minute=30))
    assert ids(client.get("/api/v1/orders")) == [str(late.pk)]


def test_periodo_from_to_inclusivo(panel, frozen):
    client, store, _ = panel
    a = make_order(store, NOON.replace(day=28))
    b = make_order(store, NOON.replace(day=29, hour=23, minute=59))
    c = make_order(store, NOON.replace(day=30, hour=0, minute=0))
    d = make_order(store, NOON)
    got = ids(client.get("/api/v1/orders", {"from": "2026-12-29", "to": "2026-12-30"}))
    assert got == [str(c.pk), str(b.pk)]
    assert ids(client.get("/api/v1/orders", {"from": "2026-12-28"})) == [
        str(d.pk),
        str(c.pk),
        str(b.pk),
        str(a.pk),
    ]
    assert ids(client.get("/api/v1/orders", {"to": "2026-12-28"})) == [str(a.pk)]


def test_janela_maxima_de_366_dias_e_validacoes(panel, frozen):
    client, *_ = panel
    ok = client.get("/api/v1/orders", {"from": "2026-01-01", "to": "2026-12-31"})
    assert ok.status_code == 200  # 365 dias
    assert (
        client.get("/api/v1/orders", {"from": "2025-12-31", "to": "2026-12-31"}).status_code == 200
    )  # 366
    too_long = client.get("/api/v1/orders", {"from": "2025-12-30", "to": "2026-12-31"})
    assert too_long.status_code == 400
    assert too_long.json()["code"] == "VALIDATION_ERROR"
    reversed_ = client.get("/api/v1/orders", {"from": "2026-12-31", "to": "2026-12-01"})
    assert reversed_.status_code == 400
    for bad in ({"from": "ontem"}, {"to": "2026-13-01"}, {"from": "2026-12-01T10:00:00"}):
        assert client.get("/api/v1/orders", bad).status_code == 400


def test_lista_so_tem_pedidos_da_propria_loja_e_nao_removidos(panel, frozen):
    client, store, other = panel
    mine = make_order(store, NOON)
    make_order(other, NOON)
    gone = make_order(store, NOON, deleted_at=NOON)
    got = ids(client.get("/api/v1/orders"))
    assert got == [str(mine.pk)]
    assert str(gone.pk) not in got


def test_lista_traz_itens_sem_n_mais_1(panel):
    client, store, _ = panel

    def queries_for(count):
        for _ in range(count):
            order = make_order(store, NOON)
            OrderItemFactory(order=order)
            OrderItemFactory(order=order)
        with CaptureQueriesContext(connection) as captured:
            response = client.get("/api/v1/orders")
        assert response.status_code == 200
        assert all(len(o["items"]) == 2 for o in response.json()["data"])
        return len(captured)

    assert queries_for(2) == queries_for(8)  # constante no numero de pedidos


def test_detalhe_de_outra_loja_ou_removido_ou_inexistente_404(panel, frozen):
    client, store, other = panel
    mine = make_order(store, NOON)
    theirs = make_order(other, NOON)
    gone = make_order(store, NOON, deleted_at=NOON)
    assert client.get(f"/api/v1/orders/{mine.pk}").status_code == 200
    for pk in (theirs.pk, gone.pk, uuid.uuid4()):
        assert client.get(f"/api/v1/orders/{pk}").status_code == 404


def test_resposta_do_painel_nao_expoe_fingerprint(panel, frozen):
    client, store, _ = panel
    order = make_order(store, NOON, client_request_id="req-12345678", request_fingerprint="a" * 64)
    for response in (client.get(f"/api/v1/orders/{order.pk}"), client.get("/api/v1/orders")):
        assert "ingerprint" not in response.content.decode()
        assert "a" * 64 not in response.content.decode()


# --- PATCH (D9: transicoes livres; so status/production/delivery) --------------------------------


def test_patch_altera_so_status_production_e_delivery(panel, frozen):
    client, store, _ = panel
    order = make_order(store, NOON)
    response = client.patch(
        f"/api/v1/orders/{order.pk}",
        {
            "status": "confirmed",
            "production": True,
            "delivery": True,
            "total": 1,
            "paymentMethod": "cash",
            "id": str(uuid.uuid4()),
            "storeId": str(uuid.uuid4()),
            "customerId": None,
            "requestFingerprint": "x",
            "deletedAt": "2020-01-01",
            "clientName": "HACK",
        },
        format="json",
    )
    assert response.status_code == 200, response.content
    data = response.json()["data"]
    assert (data["status"], data["production"], data["delivery"]) == ("confirmed", True, True)
    order.refresh_from_db()
    assert (order.total_cents, order.payment_method, order.client_name) == (2500, "pix", "Cliente")
    assert order.store_id == store.pk and order.customer_id is not None and order.deleted_at is None
    assert order.request_fingerprint is None


@pytest.mark.parametrize(
    "target", ["pending", "confirmed", "preparing", "ready", "delivered", "cancelled"]
)
@pytest.mark.parametrize("source", ["delivered", "cancelled", "pending"])
def test_d9_transicoes_de_status_sao_livres(panel, frozen, source, target):
    client, store, _ = panel
    order = make_order(store, NOON, status=source)
    response = client.patch(f"/api/v1/orders/{order.pk}", {"status": target}, format="json")
    assert response.status_code == 200
    order.refresh_from_db()
    assert order.status == target


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"foo": 1},
        {"total": 5},
        {"status": "done"},
        {"status": ""},
        {"status": None},
        {"status": 5},
        {"production": "true"},
        {"production": 1},
        {"delivery": None},
        {"status": {"a": 1}},
    ],
    ids=repr,
)
def test_patch_invalido_400_e_nada_muda(panel, frozen, body):
    client, store, _ = panel
    order = make_order(store, NOON)
    response = client.patch(f"/api/v1/orders/{order.pk}", body, format="json")
    assert response.status_code == 400, response.content
    assert response.json()["ok"] is False
    order.refresh_from_db()
    assert (order.status, order.production, order.delivery) == ("pending", False, False)


def test_patch_renova_updated_at_para_o_feed(panel):
    client, store, _ = panel
    order = make_order(store, dt.datetime(2020, 1, 1, tzinfo=dt.UTC))
    before = order.updated_at
    assert (
        client.patch(f"/api/v1/orders/{order.pk}", {"production": True}, format="json").status_code
        == 200
    )
    order.refresh_from_db()
    assert order.updated_at > before


def test_patch_de_outra_loja_removido_ou_inexistente_404_e_nao_altera(panel, frozen):
    client, store, other = panel
    theirs = make_order(other, NOON)
    gone = make_order(store, NOON, deleted_at=NOON)
    for pk in (theirs.pk, gone.pk, uuid.uuid4()):
        assert (
            client.patch(f"/api/v1/orders/{pk}", {"status": "ready"}, format="json").status_code
            == 404
        )
    theirs.refresh_from_db()
    gone.refresh_from_db()
    assert theirs.status == "pending" and gone.status == "pending"


# --- soft delete ---------------------------------------------------------------------------------


def test_delete_e_soft_delete_some_da_lista_e_renova_updated_at(panel, frozen):
    client, store, _ = panel
    order = make_order(store, dt.datetime(2020, 1, 1, tzinfo=dt.UTC))
    before = order.updated_at
    response = client.delete(f"/api/v1/orders/{order.pk}")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "data": True}
    order.refresh_from_db()  # a linha continua no banco
    assert order.deleted_at is not None and order.updated_at > before
    assert ids(client.get("/api/v1/orders")) == []
    assert client.get(f"/api/v1/orders/{order.pk}").status_code == 404
    assert client.delete(f"/api/v1/orders/{order.pk}").status_code == 404  # ja removido


def test_delete_de_outra_loja_404_e_pedido_intacto(panel, frozen):
    client, _, other = panel
    theirs = make_order(other, NOON)
    assert client.delete(f"/api/v1/orders/{theirs.pk}").status_code == 404
    theirs.refresh_from_db()
    assert theirs.deleted_at is None


def test_removido_nao_aparece_para_o_cliente_na_lista_de_pedidos(panel, frozen):
    from tests.factories import CustomerFactory

    client, store, _ = panel
    customer = CustomerFactory(store=store)
    kept = OrderFactory(store=store, customer=customer)
    removed = OrderFactory(store=store, customer=customer)
    client.delete(f"/api/v1/orders/{removed.pk}")
    from rest_framework.test import APIClient

    response = APIClient().get(f"/api/v1/public/stores/{store.pk}/customers/{customer.pk}/orders")
    assert [o["id"] for o in response.json()["data"]] == [str(kept.pk)]


def test_soft_delete_nao_libera_o_client_request_id(panel, frozen):
    client, store, _ = panel
    order = make_order(store, NOON, client_request_id="req-12345678")
    client.delete(f"/api/v1/orders/{order.pk}")
    with pytest.raises(Exception):  # noqa: B017 (IntegrityError dentro de savepoint)
        from django.db import transaction

        with transaction.atomic():
            OrderFactory(store=store, client_request_id="req-12345678")


def test_outra_loja_nao_tem_acesso_cruzado_por_id(frozen):  # JWT emitido no relogio congelado
    mine, theirs = StoreFactory(), StoreFactory()
    order = make_order(mine, NOON)
    client = owner_client(theirs)
    assert client.get(f"/api/v1/orders/{order.pk}").status_code == 404
    assert client.get("/api/v1/orders").json()["data"] == []
