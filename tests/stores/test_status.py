import datetime as dt

import time_machine

from apps.stores.services.status import is_store_open_now
from tests.factories import OpeningHourFactory, ScheduledPauseFactory

SEXTA_23H = dt.datetime(2026, 1, 3, 2, 0, tzinfo=dt.UTC)  # sexta 23:00 em SP


def _sexta_noite(store):
    OpeningHourFactory(store=store, day_of_week=5, start_time=dt.time(22), end_time=dt.time(2))


def test_loja_sem_horarios_esta_fechada(store):
    assert is_store_open_now(store, SEXTA_23H) is False


def test_aberta_no_horario(store):
    _sexta_noite(store)
    assert is_store_open_now(store, SEXTA_23H) is True
    assert is_store_open_now(store, SEXTA_23H + dt.timedelta(hours=3)) is False  # sabado 02:00


def test_usa_o_relogio_quando_now_nao_e_informado(store):
    _sexta_noite(store)
    with time_machine.travel(SEXTA_23H, tick=False):
        assert is_store_open_now(store) is True
    with time_machine.travel(SEXTA_23H - dt.timedelta(days=1), tick=False):
        assert is_store_open_now(store) is False


def test_closed_for_today_until_no_futuro_fecha(store):
    _sexta_noite(store)
    store.closed_for_today_until = SEXTA_23H + dt.timedelta(minutes=30)
    store.save()
    assert is_store_open_now(store, SEXTA_23H) is False
    assert is_store_open_now(store, SEXTA_23H + dt.timedelta(minutes=30)) is True


def test_pausa_ativa_fecha(store):
    _sexta_noite(store)
    ScheduledPauseFactory(
        store=store,
        start_date=dt.date(2026, 1, 2),
        start_time=dt.time(22, 30),
        end_date=dt.date(2026, 1, 2),
        end_time=dt.time(23, 30),
    )
    assert is_store_open_now(store, SEXTA_23H) is False
    assert is_store_open_now(store, SEXTA_23H + dt.timedelta(hours=1)) is True  # 00:00 de sabado


def test_pausa_futura_e_passada_nao_fecham(store):
    _sexta_noite(store)
    ScheduledPauseFactory(
        store=store, start_date=dt.date(2026, 1, 10), end_date=dt.date(2026, 1, 11)
    )
    ScheduledPauseFactory(
        store=store, start_date=dt.date(2025, 12, 1), end_date=dt.date(2025, 12, 2)
    )
    assert is_store_open_now(store, SEXTA_23H) is True


def test_pausa_inconsistente_gravada_no_banco_e_ignorada(store):
    _sexta_noite(store)
    ScheduledPauseFactory(
        store=store,
        start_date=dt.date(2026, 1, 3),
        start_time=dt.time(0),
        end_date=dt.date(2026, 1, 1),
        end_time=dt.time(0),
    )
    assert is_store_open_now(store, SEXTA_23H) is True


def test_nao_considera_horarios_de_outra_loja(store, other_store):
    _sexta_noite(other_store)
    assert is_store_open_now(store, SEXTA_23H) is False
