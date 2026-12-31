"""Grupo 10 do order.test.js: disponibilidade da categoria do item."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine

from apps.stores.models import OpeningHour
from tests.orders.world import base_order, pizza_item, sid

SP = ZoneInfo("America/Sao_Paulo")
# Quinta-feira 31/12/2026 12:00 (SP): dia-chave "thursday".
NOON = dt.datetime(2026, 12, 31, 12, 0, tzinfo=SP)


@pytest.fixture(autouse=True)
def frozen_noon():
    with time_machine.travel(NOON, tick=False):
        yield


def days(enabled=True, *ranges, day="thursday"):
    return [
        {"day": day, "enabled": enabled, "timeRanges": [{"start": s, "end": e} for s, e in ranges]}
    ]


def set_category(category, **fields):
    for key, value in fields.items():
        setattr(category, key, value)
    category.save()


def unavailable(body, world, name="Bebidas"):
    assert body["code"] == "CATEGORY_UNAVAILABLE"
    assert body["productId"] == sid(world.prod_a)
    assert body["categoryId"] == sid(world.cat1)
    assert body["error"] == f'A categoria "{name}" não está disponível no momento.'


def test_available_false_400_com_ids_e_nome_na_mensagem(api, world):
    set_category(world.cat1, available=False)
    unavailable(api.rejected(base_order(world), 400, "CATEGORY_UNAVAILABLE"), world)


def test_categoria_de_outra_loja_400_generico(api, world):
    # produto apontando (dado corrompido) para categoria de outra loja
    type(world.prod_a).objects.filter(pk=world.prod_a.pk).update(category=world.cat_x)
    body = api.rejected(base_order(world), 400, "CATEGORY_UNAVAILABLE")
    assert body["error"] == "Item indisponível no momento."
    assert body["categoryId"] == sid(world.cat_x)


def test_available_days_dia_desabilitado_ou_ausente_400(api, world):
    set_category(world.cat1, available_days=days(False))
    unavailable(api.rejected(base_order(world), 400, "CATEGORY_UNAVAILABLE"), world)
    set_category(world.cat1, available_days=days(True, day="friday"))
    api.rejected(base_order(world), 400, "CATEGORY_UNAVAILABLE")


@pytest.mark.parametrize(
    "available_days",
    [
        days(True, ("00:00", "23:59"), ("23:00", "00:00")),
        days(True, ("", "")),
        days(True),
        [],
        None,
        days(True, ("11:00", "13:00")),
        days(True, ("12:00", "13:00")),  # inicio inclusivo
        [{"day": "thursday", "enabled": True, "time_ranges": [{"start": "11:00", "end": "13:00"}]}],
    ],
)
def test_available_days_que_cobre_agora_aceita(api, world, available_days):
    set_category(world.cat1, available_days=available_days)
    api.ok(base_order(world))


@pytest.mark.parametrize(
    "available_days",
    [
        days(True, ("13:00", "14:00")),
        days(True, ("11:00", "12:00")),
        days(True, ("08:00", "10:00")),
    ],
)
def test_available_days_fora_da_faixa_400(api, world, available_days):
    set_category(world.cat1, available_days=available_days)
    api.rejected(base_order(world), 400, "CATEGORY_UNAVAILABLE")


def test_faixa_start_maior_que_end_vale_no_mesmo_dia(api, world):
    set_category(world.cat1, available_days=days(True, ("18:00", "02:00")))
    api.rejected(base_order(world), 400, "CATEGORY_UNAVAILABLE")  # 12:00 nao esta em 18-02
    with time_machine.travel(dt.datetime(2026, 12, 31, 23, 30, tzinfo=SP), tick=False):
        api.ok(base_order(world))
    with time_machine.travel(dt.datetime(2026, 12, 31, 1, 0, tzinfo=SP), tick=False):
        api.ok(base_order(world))  # quinta 01:00 (mesmo dia-chave, < end)


def test_so_o_produto_da_categoria_desligada_e_afetado(api, world):
    set_category(world.cat1, available=False)
    molho = {"id": sid(world.cmp_req), "options": [{"name": "Molho A", "quantity": 2}]}
    item = {"productId": sid(world.prod_b), "quantity": 1, "complements": [molho]}
    api.ok(base_order(world, items=[item]))


def test_pizza_nao_depende_de_categoria(api, world):
    set_category(world.cat1, available=False)
    set_category(world.cat2, available=False)
    api.ok(base_order(world, items=[pizza_item(world.sz1, 1, [world.f1])]))


def test_precedencia_loja_fechada_vence_categoria_e_categoria_vence_total_errado(api, world):
    set_category(world.cat1, available=False)
    OpeningHour.objects.filter(store=world.store).delete()
    api.rejected(base_order(world), 400, "STORE_CLOSED")
    from tests.orders.world import open_always

    open_always(world.store)
    api.rejected(base_order(world, total=1), 400, "CATEGORY_UNAVAILABLE")


def test_pagamento_vence_categoria(api, world):
    set_category(world.cat1, available=False)
    api.rejected(base_order(world, paymentMethod="bitcoin"), 400, "ORDER_INVALID")


def test_categoria_valida_mas_produto_indisponivel_e_order_invalid(api, world):
    api.rejected(
        base_order(world, items=[{"productId": sid(world.prod_off), "quantity": 1}]),
        400,
        "ORDER_INVALID",
    )
