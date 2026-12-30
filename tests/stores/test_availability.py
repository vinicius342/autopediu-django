"""Disponibilidade: casos portados de test/order.test.js (grupos 5, 10 e 12) e bordas extras."""

import datetime as dt
from datetime import date, time

import pytest

from apps.stores.services.availability import (
    OpeningRange,
    PauseRange,
    is_accepting_orders,
    is_category_available_now,
    is_paused,
    is_store_open,
    local_day_and_minutes,
    to_minutes,
)


def at(iso: str) -> dt.datetime:
    return dt.datetime.fromisoformat(iso)


FRI_NIGHT = [OpeningRange(5, "22:00", "02:00")]  # sexta 22:00 -> sabado 02:00


class TestToMinutes:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("00:00", 0),
            ("10:30", 630),
            ("23:59", 1439),
            (" 9:05 ", 545),
            ("10:00:30", 600),
            (time(7, 5), 425),
            ("", -1),
            ("abc", -1),
            ("ab:cd", -1),
            ("10", -1),
            ("24:00", -1),
            ("10:60", -1),
            ("-1:30", -1),
            (None, -1),
            (900, -1),
        ],
    )
    def test_valores(self, value, expected):
        assert to_minutes(value) == expected


class TestFusoLocal:
    def test_utc_para_sao_paulo(self):
        # 02:00Z de sabado = sexta 23:00 em SP
        assert local_day_and_minutes(at("2026-01-03T02:00:00+00:00")) == (5, 23 * 60)

    def test_domingo_e_zero(self):
        assert local_day_and_minutes(at("2026-01-04T10:00:00-03:00"))[0] == 0

    def test_naive_e_rejeitado(self):
        with pytest.raises(ValueError, match="aware"):
            local_day_and_minutes(dt.datetime(2026, 1, 1, 10, 0))


class TestIsStoreOpen:
    @pytest.mark.parametrize(
        ("iso", "esperado"),
        [
            ("2026-01-02T22:00:00-03:00", True),  # sexta 22:00 (start inclusivo)
            ("2026-01-02T23:59:00-03:00", True),
            ("2026-01-03T00:30:00-03:00", True),  # sabado 00:30
            ("2026-01-03T01:59:00-03:00", True),
            ("2026-01-03T02:00:00-03:00", False),  # end exclusivo
            ("2026-01-02T21:59:00-03:00", False),
            ("2026-01-02T01:00:00-03:00", False),  # sexta 01:00 (a faixa e da quinta)
            ("2026-01-03T22:30:00-03:00", False),  # sabado 22:30
            ("2026-01-03T02:00:00+00:00", True),  # fuso: 02:00Z = sexta 23:00 SP
        ],
    )
    def test_faixa_que_atravessa_a_meia_noite(self, iso, esperado):
        assert is_store_open(FRI_NIGHT, at(iso)) is esperado

    def test_virada_de_semana_sabado_para_domingo(self):
        hours = [OpeningRange(6, "23:00", "01:00")]
        assert is_store_open(hours, at("2026-01-04T00:30:00-03:00")) is True
        assert is_store_open(hours, at("2026-01-04T01:00:00-03:00")) is False
        assert is_store_open(hours, at("2026-01-03T23:00:00-03:00")) is True

    def test_faixa_normal_start_inclusivo_end_exclusivo(self):
        hours = [OpeningRange(5, "10:00", "12:00")]
        assert is_store_open(hours, at("2026-01-02T10:00:00-03:00")) is True
        assert is_store_open(hours, at("2026-01-02T11:59:00-03:00")) is True
        assert is_store_open(hours, at("2026-01-02T12:00:00-03:00")) is False
        assert is_store_open(hours, at("2026-01-02T09:59:00-03:00")) is False
        assert is_store_open(hours, at("2026-01-09T10:00:00-03:00")) is True  # proxima sexta
        assert is_store_open(hours, at("2026-01-03T10:00:00-03:00")) is False  # outro dia

    def test_start_igual_a_end_nunca_abre(self):
        assert not is_store_open(
            [OpeningRange(5, "10:00", "10:00")], at("2026-01-02T10:00:00-03:00")
        )

    @pytest.mark.parametrize(
        "rng",
        [
            OpeningRange(5, "abc", "10:00"),
            OpeningRange(5, "", ""),
            OpeningRange(5, None, "10:00"),
            OpeningRange(5, "09:00", None),
            OpeningRange(7, "00:00", "23:59"),
            OpeningRange(-1, "00:00", "23:59"),
        ],
    )
    def test_faixas_invalidas_nao_abrem(self, rng):
        assert is_store_open([rng], at("2026-01-02T09:30:00-03:00")) is False

    def test_sem_horarios_fechada(self):
        assert is_store_open([], at("2026-01-02T12:00:00-03:00")) is False

    def test_faixas_com_time_do_banco(self):
        hours = [OpeningRange(5, time(8, 0), time(18, 0))]
        assert is_store_open(hours, at("2026-01-02T08:00:00-03:00")) is True

    def test_uma_faixa_invalida_nao_atrapalha_as_outras(self):
        hours = [OpeningRange(5, "abc", "x"), OpeningRange(5, "09:00", "11:00")]
        assert is_store_open(hours, at("2026-01-02T10:00:00-03:00")) is True

    def test_varias_faixas_no_mesmo_dia(self):
        hours = [OpeningRange(5, "11:00", "14:00"), OpeningRange(5, "18:00", "23:00")]
        assert is_store_open(hours, at("2026-01-02T12:00:00-03:00")) is True
        assert is_store_open(hours, at("2026-01-02T15:00:00-03:00")) is False
        assert is_store_open(hours, at("2026-01-02T19:00:00-03:00")) is True

    def test_fechada_manualmente_ate_o_futuro(self):
        now = at("2026-01-02T22:30:00-03:00")
        assert is_store_open(FRI_NIGHT, now, now + dt.timedelta(hours=1)) is False

    def test_fechamento_manual_no_passado_ou_igual_a_now_nao_vale(self):
        now = at("2026-01-02T22:30:00-03:00")
        assert is_store_open(FRI_NIGHT, now, now) is True  # resumeAt == now: ja reabriu
        assert is_store_open(FRI_NIGHT, now, now - dt.timedelta(hours=1)) is True
        assert is_store_open(FRI_NIGHT, now, None) is True

    def test_fechamento_manual_vence_horario_aberto_e_sem_horarios_fecha_mesmo_assim(self):
        now = at("2026-01-02T12:00:00-03:00")
        assert is_store_open([], now, now - dt.timedelta(hours=1)) is False


def _pause(sd="2026-12-24", st="22:00", ed="2026-12-24", et="23:30"):
    return PauseRange(date.fromisoformat(sd), st, date.fromisoformat(ed), et)


class TestIsPaused:
    # 24/12 em SP, 22:00-23:30 = 25/12 01:00Z-02:30Z
    def test_limites(self):
        pause = [_pause()]
        assert is_paused(pause, at("2026-12-25T01:00:00+00:00")) is True  # now == start
        assert is_paused(pause, at("2026-12-25T00:59:59+00:00")) is False
        assert is_paused(pause, at("2026-12-25T02:29:59+00:00")) is True
        assert is_paused(pause, at("2026-12-25T02:30:00+00:00")) is False  # now == end

    def test_pausa_de_varios_dias(self):
        pause = [_pause("2026-12-24", "00:00", "2026-12-26", "23:59")]
        assert is_paused(pause, at("2026-12-25T12:00:00-03:00")) is True
        assert is_paused(pause, at("2026-12-23T23:59:00-03:00")) is False
        assert is_paused(pause, at("2026-12-27T00:00:00-03:00")) is False

    def test_data_de_calendario_vale_no_fuso_da_loja(self):
        # 24/12 23:30 em SP ja e 25/12 02:30Z: o dia que vale e o do calendario da loja
        pause = [_pause("2026-12-24", "23:00", "2026-12-24", "23:59")]
        assert is_paused(pause, at("2026-12-25T02:30:00+00:00")) is True

    @pytest.mark.parametrize(
        "pause",
        [
            PauseRange(date(2026, 12, 24), "", date(2026, 12, 24), "23:30"),
            PauseRange(date(2026, 12, 24), "22:00", date(2026, 12, 24), "ab"),
            PauseRange(None, "22:00", date(2026, 12, 24), "23:30"),
            PauseRange(date(2026, 12, 24), "22:00", None, "23:30"),
            PauseRange(date(2026, 12, 24), None, date(2026, 12, 24), "23:30"),
        ],
    )
    def test_pausa_invalida_e_ignorada(self, pause):
        assert is_paused([pause], at("2026-12-25T01:30:00+00:00")) is False

    def test_inicio_depois_do_fim_nunca_ativa(self):
        pause = [_pause("2026-12-24", "23:30", "2026-12-24", "22:00")]
        for h in ("22:30", "23:00", "23:45"):
            assert is_paused(pause, at(f"2026-12-24T{h}:00-03:00")) is False

    def test_sem_pausas(self):
        assert is_paused([], at("2026-12-25T01:30:00+00:00")) is False

    def test_uma_invalida_nao_atrapalha_a_valida(self):
        pauses = [PauseRange(None, None, None, None), _pause()]
        assert is_paused(pauses, at("2026-12-25T01:30:00+00:00")) is True


class TestIsAcceptingOrders:
    ALWAYS = [OpeningRange(d, "00:00", "23:59") for d in range(7)]

    def test_aberta_sem_pausa(self):
        assert is_accepting_orders(self.ALWAYS, [], at("2026-12-25T03:00:00+00:00")) is True

    def test_pausa_ativa_fecha(self):
        assert (
            is_accepting_orders(self.ALWAYS, [_pause()], at("2026-12-25T01:30:00+00:00")) is False
        )

    def test_pausa_encerrada_reabre(self):
        assert is_accepting_orders(self.ALWAYS, [_pause()], at("2026-12-25T03:00:00+00:00")) is True

    def test_fechada_pelos_horarios_com_pausa_inativa(self):
        assert is_accepting_orders(FRI_NIGHT, [_pause()], at("2026-01-03T12:00:00-03:00")) is False

    def test_fechamento_manual(self):
        now = at("2026-12-25T03:00:00+00:00")
        assert is_accepting_orders(self.ALWAYS, [], now, now + dt.timedelta(hours=1)) is False


def thu(enabled, *ranges):
    return [
        {
            "day": "thursday",
            "enabled": enabled,
            "timeRanges": [{"start": s, "end": e} for s, e in ranges],
        }
    ]


NOW_THU = at("2026-12-25T02:30:00+00:00")  # quinta 23:30 em SP


class TestIsCategoryAvailableNow:
    def test_faixa_cobre_o_horario(self):
        assert is_category_available_now(thu(True, ("00:00", "23:59")), NOW_THU) is True

    def test_dia_desabilitado(self):
        assert is_category_available_now(thu(False), NOW_THU) is False

    def test_dia_ausente(self):
        days = [{"day": "friday", "enabled": True, "timeRanges": []}]
        assert is_category_available_now(days, NOW_THU) is False

    @pytest.mark.parametrize("days", [None, [], "x", 5, {}, ()])
    def test_sem_available_days_disponivel(self, days):
        assert is_category_available_now(days, NOW_THU) is True

    def test_sem_faixas_ou_faixas_invalidas_disponivel(self):
        assert is_category_available_now(thu(True), NOW_THU) is True
        assert is_category_available_now(thu(True, ("", "")), NOW_THU) is True

    def test_enabled_precisa_ser_true_estrito(self):
        for value in ("true", 1, None):
            days = [{"day": "thursday", "enabled": value}]
            assert is_category_available_now(days, NOW_THU) is False

    def test_faixa_start_maior_que_end_mesmo_dia(self):
        assert is_category_available_now(thu(True, ("18:00", "02:00")), NOW_THU) is True  # 23:30
        # quinta 01:00 (mesmo dia-chave, < end)
        assert is_category_available_now(
            thu(True, ("18:00", "02:00")), at("2026-12-24T04:00:00+00:00")
        )
        # quinta 09:00
        assert not is_category_available_now(
            thu(True, ("18:00", "02:00")), at("2026-12-25T12:00:00+00:00")
        )

    def test_peculiaridade_sexta_01h_nao_herda_da_quinta(self):
        days = thu(True, ("18:00", "02:00"))
        assert is_category_available_now(days, at("2026-12-25T01:00:00-03:00")) is False

    def test_start_inclusivo_end_exclusivo(self):
        days = [
            {
                "day": "thursday",
                "enabled": True,
                "timeRanges": [{"start": "10:00", "end": "12:00"}],
            }
        ]
        assert is_category_available_now(days, at("2026-12-24T10:00:00-03:00")) is True
        assert is_category_available_now(days, at("2026-12-24T11:59:00-03:00")) is True
        assert is_category_available_now(days, at("2026-12-24T12:00:00-03:00")) is False
        assert is_category_available_now(days, at("2026-12-24T09:59:00-03:00")) is False

    def test_chave_snake_case_e_aceita(self):
        days = [
            {
                "day": "thursday",
                "enabled": True,
                "time_ranges": [{"start": "10:00", "end": "11:00"}],
            }
        ]
        assert is_category_available_now(days, at("2026-12-24T10:30:00-03:00")) is True
        assert is_category_available_now(days, at("2026-12-24T12:00:00-03:00")) is False

    def test_entradas_malformadas_nao_quebram(self):
        days = [
            None,
            3,
            {"day": "thursday", "enabled": True, "timeRanges": [None, "x", {"start": "a"}]},
        ]
        assert is_category_available_now(days, NOW_THU) is True
        days = [{"day": "thursday", "enabled": True, "timeRanges": "x"}]
        assert is_category_available_now(days, NOW_THU) is True

    def test_varias_faixas(self):
        days = thu(True, ("08:00", "09:00"), ("23:00", "23:59"))
        assert is_category_available_now(days, NOW_THU) is True
        assert is_category_available_now(days, at("2026-12-24T12:00:00-03:00")) is False
