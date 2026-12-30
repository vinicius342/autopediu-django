import pytest

from apps.stores.services.payment_rules import (
    default_payment_methods,
    get_accepted_payment_methods,
    normalize_payment_methods,
)

TODOS = ["credit_card", "debit_card", "pix", "cash"]


def pm(**overrides):
    base = default_payment_methods()
    for key, value in overrides.items():
        base[key] = {**base[key], **value}
    return base


class TestAccepted:
    @pytest.mark.parametrize("value", [None, {}, "x", [], 3])
    def test_ausente_ou_parcial_aceita_tudo(self, value):
        assert get_accepted_payment_methods(value) == TODOS

    def test_padroes_aceitam_tudo_na_ordem_fixa(self):
        assert get_accepted_payment_methods(default_payment_methods()) == TODOS

    def test_card_desligado_bloqueia_credito_e_debito(self):
        assert get_accepted_payment_methods(pm(card={"enabled": False})) == ["pix", "cash"]

    def test_so_credito_desligado(self):
        assert get_accepted_payment_methods(pm(credit={"enabled": False})) == [
            "debit_card",
            "pix",
            "cash",
        ]

    def test_so_debito_desligado(self):
        assert get_accepted_payment_methods(pm(debit={"enabled": False})) == [
            "credit_card",
            "pix",
            "cash",
        ]

    def test_pix_e_dinheiro_desligados(self):
        assert get_accepted_payment_methods(
            pm(pix={"enabled": False}, cash={"enabled": False})
        ) == ["credit_card", "debit_card"]

    def test_tudo_desligado(self):
        everything_off = {k: {"enabled": False} for k in ("cash", "card", "credit", "debit", "pix")}
        assert get_accepted_payment_methods(everything_off) == []

    def test_parcial_so_com_um_metodo_desligado(self):
        assert get_accepted_payment_methods({"pix": {"enabled": False}}) == [
            "credit_card",
            "debit_card",
            "cash",
        ]

    def test_adjustment_nao_altera_o_aceite(self):
        adj = {"enabled": True, "type": "discount", "value_type": "fixed", "value": 500}
        assert get_accepted_payment_methods(pm(card={"adjustment": adj})) == TODOS


class TestNormalize:
    def test_none_vira_padroes(self):
        assert normalize_payment_methods(None) == default_payment_methods()

    def test_preserva_valores_informados_e_completa_o_resto(self):
        raw = {
            "pix": {"enabled": False, "pix_data": {"key": "abc", "key_type": "email"}},
            "card": {"adjustment": {"enabled": True, "value": "12.5"}},
        }
        result = normalize_payment_methods(raw)
        assert result["pix"] == {
            "enabled": False,
            "pix_data": {"name": "", "key_type": "email", "key": "abc"},
        }
        assert result["card"]["enabled"] is True
        assert result["card"]["adjustment"] == {
            "enabled": True,
            "type": "surcharge",
            "value_type": "percentage",
            "value": 12.5,
        }
        assert result["cash"] == {"enabled": True}

    def test_valores_invalidos_caem_no_padrao(self):
        raw = {"card": {"adjustment": {"value": "abc"}}, "pix": {"pix_data": {"key_type": ""}}}
        result = normalize_payment_methods(raw)
        assert result["card"]["adjustment"]["value"] == 0.0
        assert result["pix"]["pix_data"]["key_type"] == "cpf"

    def test_nao_aceita_bool_como_numero(self):
        result = normalize_payment_methods({"card": {"adjustment": {"value": True}}})
        assert result["card"]["adjustment"]["value"] == 0.0

    def test_aceita_chaves_camel_case(self):
        raw = {
            "pix": {"enabled": False, "pixData": {"name": "N", "keyType": "email", "key": "k"}},
            "card": {"adjustment": {"enabled": True, "valueType": "fixed", "value": 3}},
        }
        result = normalize_payment_methods(raw)
        assert result["pix"] == {
            "enabled": False,
            "pix_data": {"name": "N", "key_type": "email", "key": "k"},
        }
        assert result["card"]["adjustment"]["value_type"] == "fixed"
        assert result["card"]["adjustment"]["value"] == 3.0

    def test_snake_case_vence_camel_case_quando_ambos_existem(self):
        raw = {"pix": {"pix_data": {"key_type": "cnpj", "keyType": "email"}}}
        assert normalize_payment_methods(raw)["pix"]["pix_data"]["key_type"] == "cnpj"

    def test_nao_compartilha_estado_com_os_padroes(self):
        a = default_payment_methods()
        a["cash"]["enabled"] = False
        assert default_payment_methods()["cash"]["enabled"] is True
        b = normalize_payment_methods(None)
        b["card"]["adjustment"]["enabled"] = True
        assert normalize_payment_methods(None)["card"]["adjustment"]["enabled"] is False

    def test_idempotente(self):
        once = normalize_payment_methods({"pix": {"enabled": False}})
        assert normalize_payment_methods(once) == once


class TestStoreAcceptedPaymentMethods:
    def test_sem_settings_aceita_tudo(self, store):
        from apps.stores.services.settings import get_store_accepted_payment_methods

        assert get_store_accepted_payment_methods(store) == TODOS

    def test_le_do_banco(self, store):
        from apps.stores.services.settings import get_store_accepted_payment_methods
        from tests.factories import StoreSettingsFactory

        StoreSettingsFactory(
            store=store, payment_methods={"card": {"enabled": False}, "cash": {"enabled": False}}
        )
        assert get_store_accepted_payment_methods(store) == ["pix"]
