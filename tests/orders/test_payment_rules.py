"""Grupo 11 do order.test.js: forma de pagamento aceita pela loja (via POST do pedido)."""

import pytest

from apps.stores.models import StoreSettings
from tests.orders.world import base_order

ALL = ["credit_card", "debit_card", "pix", "cash"]


def configure(world, payment_methods):
    StoreSettings.objects.update_or_create(
        store=world.store, defaults={"payment_methods": payment_methods}
    )


def pm(**overrides):
    base = {k: {"enabled": True} for k in ("cash", "card", "credit", "debit", "pix")}
    base.update(overrides)
    return base


OFF = {"enabled": False}


@pytest.mark.parametrize("method", ALL)
def test_sem_settings_aceita_as_quatro_formas(api, world, method):
    api.ok(base_order(world, paymentMethod=method))


def test_pix_desligado_400_com_aceitas_na_ordem_fixa(api, world):
    configure(world, pm(pix=OFF))
    body = api.rejected(base_order(world, paymentMethod="pix"), 400, "PAYMENT_METHOD_UNAVAILABLE")
    assert body["paymentMethod"] == "pix"
    assert body["error"] == "Forma de pagamento não aceita por esta loja."
    assert body["acceptedPaymentMethods"] == ["credit_card", "debit_card", "cash"]
    api.ok(base_order(world, paymentMethod="cash"))


def test_credit_desligado_bloqueia_so_credito_e_card_desligado_bloqueia_os_dois(api, world):
    configure(world, pm(credit=OFF))
    api.rejected(base_order(world, paymentMethod="credit_card"), 400, "PAYMENT_METHOD_UNAVAILABLE")
    api.ok(base_order(world, paymentMethod="debit_card"))
    configure(world, pm(card=OFF))
    api.rejected(base_order(world, paymentMethod="credit_card"), 400, "PAYMENT_METHOD_UNAVAILABLE")
    api.rejected(base_order(world, paymentMethod="debit_card"), 400, "PAYMENT_METHOD_UNAVAILABLE")
    api.ok(base_order(world, paymentMethod="pix"))
    api.ok(base_order(world, paymentMethod="cash"))


def test_tudo_desligado_lista_vazia(api, world):
    configure(world, pm(cash=OFF, card=OFF, credit=OFF, debit=OFF, pix=OFF))
    body = api.rejected(base_order(world, paymentMethod="cash"), 400, "PAYMENT_METHOD_UNAVAILABLE")
    assert body["acceptedPaymentMethods"] == []


def test_settings_parcial_ou_sem_payment_methods_usa_padroes(api, world):
    configure(world, {})
    for method in ALL:
        api.ok(base_order(world, paymentMethod=method))
    configure(world, {"pix": {"enabled": False}})
    api.ok(base_order(world, paymentMethod="credit_card"))
    api.rejected(base_order(world, paymentMethod="pix"), 400, "PAYMENT_METHOD_UNAVAILABLE")


def test_forma_invalida_e_order_invalid(api, world):
    body = api.rejected(base_order(world, paymentMethod="bitcoin"), 400, "ORDER_INVALID")
    assert body["error"] == "Forma de pagamento inválida."
    for bad in ({"a": 1}, ["pix"], 5, None, "", "PIX", ...):
        api.rejected(base_order(world, paymentMethod=bad), 400, "ORDER_INVALID")


def test_precedencia_pagamento_vence_total_errado_e_categoria_desligada(api, world):
    configure(world, pm(pix=OFF))
    api.rejected(base_order(world, total=1), 400, "PAYMENT_METHOD_UNAVAILABLE")
    world.cat1.available = False
    world.cat1.save()
    api.rejected(base_order(world), 400, "PAYMENT_METHOD_UNAVAILABLE")


def test_ajuste_de_pagamento_nao_altera_o_total(api, world):
    adjustment = {"enabled": True, "type": "surcharge", "valueType": "percentage", "value": 10}
    configure(world, pm(credit={"enabled": True, "adjustment": adjustment}))
    api.ok(base_order(world, paymentMethod="credit_card"), 2500)


def test_settings_de_outra_loja_nao_vale(api, world):
    StoreSettings.objects.update_or_create(
        store=world.other, defaults={"payment_methods": pm(pix=OFF)}
    )
    api.ok(base_order(world, paymentMethod="pix"))
