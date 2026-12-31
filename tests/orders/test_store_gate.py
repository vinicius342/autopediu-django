"""Grupos 5 e 12 do order.test.js: loja fechada, pausada ou bloqueada (e precedencias).

O relogio e fixado com time-machine; a loja do mundo abre 24h por padrao e cada teste restringe.
"""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine

from apps.billing.models import Subscription
from apps.orders.models import Order
from apps.stores.models import OpeningHour, ScheduledPause
from tests.factories import InvoiceFactory, SubscriptionFactory
from tests.orders.world import base_order, open_always, sid

SP = ZoneInfo("America/Sao_Paulo")
# Quinta-feira, 31/12/2026 12:00 em Sao Paulo.
NOON = dt.datetime(2026, 12, 31, 12, 0, tzinfo=SP)
CLOSED = {"code": "STORE_CLOSED", "error": "A loja está fechada no momento."}


@pytest.fixture(autouse=True)
def frozen_noon():
    with time_machine.travel(NOON, tick=False):
        yield


def rejects_closed(api, world, **extra):
    body = api.rejected(base_order(world, **extra), 400, "STORE_CLOSED")
    assert body["error"] == CLOSED["error"]


def set_hours(world, *ranges):
    OpeningHour.objects.filter(store=world.store).delete()
    for day, start, end in ranges:
        OpeningHour.objects.create(
            store=world.store, day_of_week=day, start_time=start, end_time=end
        )


def test_aberta_pelos_horarios_aceita(api, world):
    set_hours(world, (4, dt.time(10, 0), dt.time(22, 0)))  # quinta = 4
    api.ok(base_order(world))


def test_fora_do_horario_do_dia_400_store_closed(api, world):
    set_hours(world, (4, dt.time(13, 0), dt.time(22, 0)))
    rejects_closed(api, world)
    set_hours(world, (2, dt.time(0, 0), dt.time(23, 59)))  # so terca
    rejects_closed(api, world)


def test_sem_horarios_cadastrados_fechada(api, world):
    OpeningHour.objects.filter(store=world.store).delete()
    rejects_closed(api, world)


def test_fim_do_intervalo_e_exclusivo_e_inicio_inclusivo(api, world):
    set_hours(world, (4, dt.time(12, 0), dt.time(13, 0)))
    api.ok(base_order(world))
    set_hours(world, (4, dt.time(11, 0), dt.time(12, 0)))
    rejects_closed(api, world)


def test_faixa_que_atravessa_a_meia_noite(api, world):
    set_hours(world, (3, dt.time(22, 0), dt.time(2, 0)))  # quarta 22:00 -> quinta 02:00
    with time_machine.travel(dt.datetime(2026, 12, 31, 1, 30, tzinfo=SP), tick=False):
        api.ok(base_order(world))
    with time_machine.travel(dt.datetime(2026, 12, 31, 2, 0, tzinfo=SP), tick=False):
        rejects_closed(api, world)
    with time_machine.travel(dt.datetime(2026, 12, 30, 23, 0, tzinfo=SP), tick=False):
        api.ok(base_order(world))


def test_fuso_da_loja_e_sao_paulo_e_nao_utc(api, world):
    set_hours(world, (4, dt.time(10, 0), dt.time(14, 0)))
    # 12:00 SP = 15:00 UTC: dentro da faixa em SP, fora se fosse UTC.
    with time_machine.travel(dt.datetime(2026, 12, 31, 15, 0, tzinfo=dt.UTC), tick=False):
        api.ok(base_order(world))


def test_fechada_manualmente_ate_o_futuro_400_e_passado_aceita(api, world):
    world.store.closed_for_today_until = NOON + dt.timedelta(hours=1)
    world.store.save()
    rejects_closed(api, world)
    world.store.closed_for_today_until = NOON - dt.timedelta(hours=1)
    world.store.save()
    api.ok(base_order(world))
    world.store.closed_for_today_until = NOON
    world.store.save()
    api.ok(base_order(world))  # `now < resumeAt` e falso quando e igual


def test_pausa_ativa_passada_e_futura(api, world):
    def pause(start_days, end_days):
        ScheduledPause.objects.all().delete()
        day = NOON.date()
        ScheduledPause.objects.create(
            store=world.store,
            start_date=day + dt.timedelta(days=start_days), start_time=dt.time(0, 0),
            end_date=day + dt.timedelta(days=end_days), end_time=dt.time(23, 59),
        )  # fmt: skip

    pause(-1, 1)
    rejects_closed(api, world)
    pause(-5, -3)
    api.ok(base_order(world))
    pause(3, 5)
    api.ok(base_order(world))


def test_pausa_limites_inicio_inclusivo_fim_exclusivo(api, world):
    def pause(start, end):
        ScheduledPause.objects.all().delete()
        ScheduledPause.objects.create(
            store=world.store, start_date=NOON.date(), start_time=start,
            end_date=NOON.date(), end_time=end,
        )  # fmt: skip

    pause(dt.time(12, 0), dt.time(13, 0))  # now == start: pausada
    rejects_closed(api, world)
    pause(dt.time(11, 0), dt.time(12, 0))  # now == end: livre
    api.ok(base_order(world))


def test_pausa_de_outra_loja_nao_afeta(api, world):
    ScheduledPause.objects.create(
        store=world.other, start_date=NOON.date(), start_time=dt.time(0, 0),
        end_date=NOON.date(), end_time=dt.time(23, 59),
    )  # fmt: skip
    api.ok(base_order(world))


# --- Bloqueio por cobranca (calculado na leitura, D6) --------------------------------------------


def overdue(world, days, status="pending", month="2026-10"):
    subscription = Subscription.objects.filter(store=world.store).first()
    subscription = subscription or SubscriptionFactory(store=world.store)
    return InvoiceFactory(
        subscription=subscription, store=world.store, status=status, reference_month=month,
        due_date=NOON - dt.timedelta(days=days),
    )  # fmt: skip


def test_loja_bloqueada_403_store_blocked(api, world):
    overdue(world, 16)
    body = api.rejected(base_order(world), 403, "STORE_BLOCKED")
    assert body["error"] == "Loja indisponível no momento."


def test_bloqueada_vence_fechada(api, world):
    overdue(world, 16, status="rejected")
    OpeningHour.objects.filter(store=world.store).delete()
    api.rejected(base_order(world), 403, "STORE_BLOCKED")


def test_bloqueada_vence_pausada(api, world):
    overdue(world, 20)
    ScheduledPause.objects.create(
        store=world.store, start_date=NOON.date(), start_time=dt.time(0, 0),
        end_date=NOON.date(), end_time=dt.time(23, 59),
    )  # fmt: skip
    api.rejected(base_order(world), 403, "STORE_BLOCKED")


def test_limite_de_15_dias_nao_bloqueia_e_fatura_paga_nao_bloqueia(api, world):
    overdue(world, 15)  # exatamente 15 dias: ainda nao bloqueia
    api.ok(base_order(world))
    InvoiceFactory(
        subscription=SubscriptionFactory(store=world.other), store=world.other,
        status="pending", due_date=NOON - dt.timedelta(days=40), reference_month="2026-10",
    )  # fmt: skip
    api.ok(base_order(world))  # fatura vencida de OUTRA loja nao afeta
    approved = overdue(world, 40, status="approved", month="2026-09")
    assert approved.status == "approved"
    api.ok(base_order(world))


def test_pagar_a_fatura_desbloqueia(api, world):
    invoice = overdue(world, 30)
    api.rejected(base_order(world), 403, "STORE_BLOCKED")
    invoice.status = "approved"
    invoice.save()
    api.ok(base_order(world))


def test_loja_fechada_e_verificada_antes_do_preco_e_do_pagamento(api, world):
    OpeningHour.objects.filter(store=world.store).delete()
    rejects_closed(api, world, total=1, paymentMethod="bitcoin", items=[])


def test_clock_passa_a_valer_na_proxima_requisicao(api, world):
    OpeningHour.objects.filter(store=world.store).delete()
    rejects_closed(api, world)
    open_always(world.store)
    api.ok(base_order(world))
    assert Order.objects.count() == 1


def test_perfil_da_loja_sem_prefetch_tambem_funciona(world):
    from apps.stores.services.status import is_store_open_now

    assert is_store_open_now(type(world.store).objects.get(pk=world.store.pk), NOON)
    assert sid(world.store)
