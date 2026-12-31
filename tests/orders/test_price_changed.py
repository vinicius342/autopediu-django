"""Grupo 4 do order.test.js: divergencia de total (409 PRICE_CHANGED)."""

import pytest

from tests.orders.world import base_order, sid


def test_total_divergente_409_com_o_total_do_servidor_e_nada_gravado(api, world):
    body = api.rejected(
        base_order(world, items=[{"productId": sid(world.prod_a), "quantity": 2}], total=4000),
        409,
        "PRICE_CHANGED",
    )
    assert body["total"] == 5000
    assert body["error"] == "Os preços foram atualizados. Revise o carrinho."
    assert set(body) == {"ok", "code", "error", "total"}


@pytest.mark.parametrize("total", [2500, ..., "1", None, True, [1], {"a": 1}])
def test_total_correto_ausente_ou_nao_numerico_e_aceito(api, world, total):
    api.ok(base_order(world, total=total), 2500)


def test_total_decimal_arredonda_como_math_round(api, world):
    api.ok(base_order(world, total=2500.4), 2500)
    api.ok(base_order(world, total=2499.5), 2500)  # meio para cima
    api.rejected(base_order(world, total=2500.6), 409, "PRICE_CHANGED")


def test_frete_entra_na_comparacao(api, world):
    api.rejected(
        base_order(world, deliveryType="delivery", addressId=sid(world.a1), total=2500),
        409,
        "PRICE_CHANGED",
    )
    api.ok(base_order(world, deliveryType="delivery", addressId=sid(world.a1), total=3000), 3000)


def test_preco_alterado_no_banco_409_e_reenviar_com_o_novo_total_201(api, world):
    world.prod_a.price_cents = 2700
    world.prod_a.save()
    body = api.rejected(base_order(world, total=2500), 409, "PRICE_CHANGED")
    assert body["total"] == 2700
    api.ok(base_order(world, total=body["total"]), 2700)


@pytest.mark.parametrize("total", [0, -2500, 10**12])
def test_total_zero_negativo_ou_enorme_diverge(api, world, total):
    api.rejected(base_order(world, total=total), 409, "PRICE_CHANGED")


def test_total_nan_ou_infinito_no_json_e_400_de_parse(api, world):
    for token in ("NaN", "Infinity", "-Infinity"):
        response = api.http.post(
            f"/api/v1/public/stores/{world.store.pk}/orders",
            f'{{"customerId": "{sid(world.u1)}", "total": {token}}}',
            content_type="application/json",
        )
        assert response.status_code == 400
        assert response.json()["ok"] is False


def test_preco_do_item_enviado_pelo_cliente_e_ignorado(api, world):
    body = api.rejected(
        base_order(
            world,
            items=[{"productId": sid(world.prod_a), "quantity": 1, "price": 1, "total": 1}],
            total=1,
        ),
        409,
        "PRICE_CHANGED",
    )
    assert body["total"] == 2500
    data = api.ok(
        base_order(
            world,
            items=[
                {
                    "productId": sid(world.prod_a),
                    "quantity": 1,
                    "price": 1,
                    "total": 1,
                    "name": "HACK",
                }
            ],
        ),
        2500,
    )
    assert data["items"][0]["name"] == "Refri"
