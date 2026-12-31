"""Correcoes da revisao das frentes B/C: concorrencia, texto invalido, contrato de DELETE,
parser camelCase, interface publica de complement_rules e OpenAPI."""

import io
import json
import math
import threading
import uuid
from typing import Any

import pytest
from django.db import IntegrityError, connection
from django.http import Http404
from drf_spectacular.generators import SchemaGenerator
from rest_framework.exceptions import NotFound

from apps.catalog.api import complement_views
from apps.catalog.models import Complement, Pizza
from apps.catalog.services import complements as complement_service
from apps.catalog.services import pizza as pizza_service
from apps.catalog.services import product as product_service
from apps.catalog.services.complement_rules import (
    ComplementSelectionError,
    js_number,
    precheck_complements,
)
from apps.catalog.services.complement_validation import ComplementInvalidError
from apps.core.parsers import SafeCamelCaseJSONParser
from tests.factories import (
    ComplementFactory,
    PizzaFactory,
    PizzaSizeFactory,
    ProductFactory,
)

URL = "/api/v1/complements"


def run_threads(*targets):
    """Roda cada alvo numa thread (com conexao propria) e devolve [resultado | excecao]."""
    results: list[Any] = [None] * len(targets)
    barrier = threading.Barrier(len(targets))

    def wrap(index, target):
        try:
            barrier.wait()
            results[index] = target()
        except Exception as exc:
            results[index] = exc
        finally:
            connection.close()

    threads = [threading.Thread(target=wrap, args=(i, t)) for i, t in enumerate(targets)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


# --- 1. Lost update / complemento apagado ----------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_patch_concorrente_nao_perde_campos(store):
    comp = ComplementFactory(store=store, name="Antigo", description="", min_quantity=1)
    stale_a = Complement.objects.get(pk=comp.pk)  # ambas as copias leem ANTES de qualquer escrita
    stale_b = Complement.objects.get(pk=comp.pk)
    results = run_threads(
        lambda: complement_service.update_complement(stale_a, {"name": "Novo"}),
        lambda: complement_service.update_complement(stale_b, {"description": "Desc"}),
    )
    assert not any(isinstance(r, Exception) for r in results), results
    comp.refresh_from_db()
    assert (comp.name, comp.description) == ("Novo", "Desc")


@pytest.mark.django_db(transaction=True)
def test_patch_concorrente_valida_min_max_contra_valores_travados(store):
    comp = ComplementFactory(store=store, min_quantity=1, max_quantity=5)
    stale_a = Complement.objects.get(pk=comp.pk)
    stale_b = Complement.objects.get(pk=comp.pk)
    results = run_threads(
        lambda: complement_service.update_complement(stale_a, {"max_quantity": 2}),
        lambda: complement_service.update_complement(stale_b, {"min_quantity": 4}),
    )
    failures = [r for r in results if isinstance(r, Exception)]
    assert len(failures) == 1 and isinstance(failures[0], ComplementInvalidError), results
    comp.refresh_from_db()
    assert comp.min_quantity <= comp.max_quantity
    assert (comp.min_quantity, comp.max_quantity) in {(1, 2), (4, 5)}


@pytest.mark.django_db(transaction=True)
def test_patch_http_concorrente_nunca_500(store, auth_client):
    comp = ComplementFactory(store=store, min_quantity=1, max_quantity=5)

    def patch(body):
        return lambda: auth_client.patch(f"{URL}/{comp.id}", body, format="json").status_code

    codes = run_threads(patch({"maxQuantity": 2}), patch({"minQuantity": 4}))
    assert sorted(codes) == [200, 400]


@pytest.mark.django_db
def test_complemento_apagado_entre_get_object_e_lock_da_404(store, auth_client, monkeypatch):
    comp = ComplementFactory(store=store)
    original = complement_views.service.update_complement

    def delete_then_update(instance, data):
        Complement.objects.filter(pk=instance.pk).delete()  # corrida: some apos o get_object
        return original(instance, data)

    monkeypatch.setattr(complement_views.service, "update_complement", delete_then_update)
    r = auth_client.patch(f"{URL}/{comp.id}", {"name": "X"}, format="json")
    assert r.status_code == 404
    assert r.json()["ok"] is False


@pytest.mark.django_db
def test_service_levanta_not_found_se_apagado(store):
    comp = ComplementFactory(store=store)
    stale = Complement.objects.get(pk=comp.pk)
    comp.delete()
    with pytest.raises(NotFound):
        complement_service.update_complement(stale, {"name": "X"})


# --- 2. NUL e surrogate -----------------------------------------------------------------------


def send(client, method, url, body):
    """JSON cru com escapes `\\ud800` (o encoder do test client nao serializa surrogates)."""
    return getattr(client, method)(url, json.dumps(body), content_type="application/json")


@pytest.mark.parametrize("name", ["a\x00b", "\ud800", "ok\udfff"])
def test_nome_de_opcao_com_nul_ou_surrogate_400(auth_client, store, name):
    r = send(auth_client, "post", URL, {"name": "X", "options": [{"name": name}]})
    assert r.status_code == 400, r.content[:200]
    assert r.json()["code"] == "COMPLEMENT_INVALID"
    assert Complement.objects.count() == 0
    comp = ComplementFactory(store=store)
    r = send(auth_client, "patch", f"{URL}/{comp.id}", {"options": [{"name": name}]})
    assert (r.status_code, r.json()["code"]) == (400, "COMPLEMENT_INVALID")


@pytest.mark.parametrize("field", ["name", "description"])
@pytest.mark.parametrize("value", ["a\x00b", "\ud800"])
def test_texto_do_complemento_com_nul_ou_surrogate_400(auth_client, field, value):
    r = send(auth_client, "post", URL, {"name": "X", field: value})
    assert r.status_code == 400, r.content[:200]


# --- 3. Contrato de DELETE/unlink + OpenAPI ----------------------------------------------------


def test_openapi_delete_e_unlink_respondem_200_booleano():
    paths = SchemaGenerator().get_schema(request=None, public=True)["paths"]
    for path, method in [
        ("/api/v1/complements/{id}", "delete"),
        ("/api/v1/complements/{id}/categories/{categoryId}", "delete"),
        ("/api/v1/complements/{id}/pizzas/{pizzaId}", "delete"),
        ("/api/v1/categories/{id}", "delete"),
        ("/api/v1/pizzas/{id}", "delete"),
    ]:
        responses = paths[path][method]["responses"]
        assert "204" not in responses, path
        data = responses["200"]["content"]["application/json"]["schema"]["properties"]["data"]
        assert data == {"type": "boolean"}, path


def test_openapi_parametros_de_rota_em_camel_case():
    paths = SchemaGenerator().get_schema(request=None, public=True)["paths"]
    assert not [p for p in paths if "_" in p.split("?")[0] and "{" in p and "}" in p and "_" in p]
    for path in paths:
        assert "{store_id}" not in path and "{pizza_id}" not in path, path
    pizzas = paths["/api/v1/public/stores/{storeId}/pizzas/{pizzaId}/flavors"]["get"]
    assert {p["name"] for p in pizzas["parameters"] if p["in"] == "path"} == {"storeId", "pizzaId"}


def test_openapi_documenta_400_do_filtro_malformado():
    paths = SchemaGenerator().get_schema(request=None, public=True)["paths"]
    for path in ("/api/v1/complements", "/api/v1/public/stores/{storeId}/complements"):
        assert "400" in paths[path]["get"]["responses"], path


# --- 4. Parser camelCase ----------------------------------------------------------------------


def parse(payload):
    return SafeCamelCaseJSONParser().parse(io.BytesIO(json.dumps(payload).encode()))


def test_parser_nao_insere_underscore_antes_de_numero():
    size_id = "2f4ed37d-1a2b-4c3d-8e9f-0123456789ab"
    assert parse({"address1": "Rua", "pricesBySizeId": {size_id: 1}}) == {
        "address1": "Rua",
        "prices_by_size_id": {size_id: 1},
    }
    assert parse({"restaurantName": "x"}) == {"restaurant_name": "x"}


def test_flavor_com_uuids_minusculos_e_maiusculos(auth_client, store):
    pizza = PizzaFactory(store=store)
    size = PizzaSizeFactory(pizza=pizza)
    for key in (str(size.id), str(size.id).upper()):
        r = auth_client.post(
            f"/api/v1/pizzas/{pizza.id}/flavors",
            {"name": f"S{key[:4]}", "pricesBySizeId": {key: 1500}},
            format="json",
        )
        assert r.status_code == 201, (key, r.content[:200])
        assert r.json()["data"]["pricesBySizeId"] == {str(size.id): 1500}


def test_prices_by_size_id_com_mesma_uuid_com_e_sem_hifen_400(auth_client, store):
    pizza = PizzaFactory(store=store)
    size = PizzaSizeFactory(pizza=pizza)
    r = auth_client.post(
        f"/api/v1/pizzas/{pizza.id}/flavors",
        {"name": "X", "pricesBySizeId": {str(size.id): 100, size.id.hex: 200}},
        format="json",
    )
    assert r.status_code == 400
    assert r.json()["code"] == "VALIDATION_ERROR"


# --- 5. Menores -------------------------------------------------------------------------------


@pytest.mark.django_db
def test_delete_pizza_ja_apagada_e_noop_e_apaga_filhos(store):
    pizza = PizzaFactory(store=store)
    PizzaSizeFactory(pizza=pizza)
    stale = Pizza.objects.get(pk=pizza.pk)
    pizza_service.delete_pizza(pizza)
    pizza_service.delete_pizza(stale)  # corrida: ja apagada
    assert not Pizza.objects.filter(pk=pizza.pk).exists()


@pytest.mark.django_db
def test_update_de_linha_apagada_da_404_e_nao_500(store):
    product = ProductFactory(store=store)
    stale = type(product).objects.get(pk=product.pk)
    product.delete()
    with pytest.raises(Http404):
        product_service.update_product(stale, {"name": "Novo"})


@pytest.mark.django_db
def test_patch_http_de_pizza_apagada_entre_get_e_save_da_404(auth_client, store, monkeypatch):
    pizza = PizzaFactory(store=store)
    original = pizza_service.update_pizza

    def delete_then_update(instance, data):
        Pizza.objects.filter(pk=instance.pk).delete()
        return original(instance, data)

    monkeypatch.setattr(pizza_service, "update_pizza", delete_then_update)
    r = auth_client.patch(f"/api/v1/pizzas/{pizza.id}", {"name": "X"}, format="json")
    assert r.status_code == 404


def test_patch_vazio_de_complemento_400(auth_client, store):
    comp = ComplementFactory(store=store)
    for body in ({}, {"desconhecido": 1}):
        r = auth_client.patch(f"{URL}/{comp.id}", body, format="json")
        assert r.status_code == 400, body
        assert r.json()["message"] == "Nenhum campo válido para atualizar."


@pytest.mark.parametrize(
    "body",
    [
        {"required": "true"},
        {"required": 1},
        {"available": "false"},
        {"isGlobal": 0},
        {"minQuantity": "1"},
        {"maxQuantity": True},
        {"minQuantity": 1.5},
    ],
)
def test_complemento_nao_coage_tipos(auth_client, store, body):
    r = auth_client.post(URL, {"name": "X", **body}, format="json")
    assert r.status_code == 400, (body, r.content[:200])
    assert Complement.objects.count() == 0


def test_integrity_error_nunca_devolve_nome_vazio():
    exc = IntegrityError('violates unique constraint "uq_complement_option_name"')
    error = complement_service._integrity_to_domain(exc, None)
    assert isinstance(error, ComplementInvalidError)
    assert error.message == complement_service.DUPLICATE_FALLBACK
    assert '""' not in error.message


# --- 6. Interface para a F3 (precheck_complements) ----------------------------------------------


def test_precheck_complements_nao_acessa_o_banco(django_assert_num_queries):
    entry = {"id": str(uuid.uuid4()), "options": [{"name": "A", "quantity": 1}]}
    with django_assert_num_queries(0):
        assert precheck_complements(None) == []
        assert precheck_complements([entry]) == [entry]
        assert precheck_complements([{"id": str(uuid.uuid4())}])  # options ausente: ok


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("x", "Complementos inválidos."),
        ([{"id": str(uuid.uuid4())}] * 21, "Complementos inválidos."),
        ([{"id": "x"}], "Complemento inválido."),
        (
            [{"id": str(uuid.UUID(int=1))}, {"id": str(uuid.UUID(int=1))}],
            "Complemento duplicado no item.",
        ),
        ([{"id": str(uuid.uuid4()), "options": None}], "Opções de complemento inválidas."),
        ([{"id": str(uuid.uuid4()), "options": {}}], "Opções de complemento inválidas."),
    ],
)
def test_precheck_complements_rejeita_como_o_ts(raw, message):
    with pytest.raises(ComplementSelectionError, match=message.replace(".", r"\.")):
        precheck_complements(raw)


@pytest.mark.parametrize(
    "value", ["inf", "-inf", "nan", "NaN", "0x10", "0b1", "\u0663", "1_0", "\u0661"]
)
def test_quantidade_string_nao_numerica_vira_nan(value):
    assert math.isnan(js_number(value))


def test_quantidade_string_como_number_do_js():
    assert js_number(" 2 ") == 2
    assert js_number("1e1") == 10
    assert js_number("") == 0
    assert js_number("Infinity") == math.inf
    assert js_number("-Infinity") == -math.inf
    assert js_number("1e999") == math.inf


# --- Revisao 2: corrida de vinculo, espacos JS, campos estritos da loja ---------------------------


def _delete_in_other_connection(pizza, started):
    def run():
        try:
            pizza_service.delete_pizza(pizza)
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    started.append(thread)
    thread.start()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("op", ["create", "update"])
def test_alvo_de_vinculo_apagado_em_paralelo_nunca_500(store, auth_client, monkeypatch, op):
    import time

    pizza = PizzaFactory(store=store)
    comp = ComplementFactory(store=store)
    threads: list[threading.Thread] = []
    original = complement_service._resolve_links

    def resolve_then_race(store_id, data):
        links = original(store_id, data)
        _delete_in_other_connection(pizza, threads)  # bloqueia no lock do alvo
        time.sleep(0.3)
        return links

    monkeypatch.setattr(complement_service, "_resolve_links", resolve_then_race)
    body = {"name": "X", "linkedPizzaIds": [str(pizza.id)]}
    if op == "create":
        r = auth_client.post(URL, body, format="json")
        assert r.status_code == 201, r.content[:200]
    else:
        r = auth_client.patch(f"{URL}/{comp.id}", body, format="json")
        assert r.status_code == 200, r.content[:200]
    for thread in threads:
        thread.join()
    # o delete concluiu apos o commit e levou o vinculo junto
    assert not Pizza.objects.filter(pk=pizza.pk).exists()
    assert not Complement.objects.get(name="X").pizzas.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("op", ["create", "update"])
def test_fk_violada_no_commit_vira_400(store, auth_client, monkeypatch, op):
    """Rede de seguranca: se o alvo sumir apos a leitura, a violacao de FK vira 400."""
    pizza = PizzaFactory(store=store)
    comp = ComplementFactory(store=store)
    original = complement_service._persist

    def persist_after_delete(complement, data, options, links):
        original(complement, data, options, links)
        Pizza.objects.filter(pk=pizza.pk)._raw_delete(
            using="default"
        )  # sem cascata (simula corrida)

    monkeypatch.setattr(complement_service, "_persist", persist_after_delete)
    body = {"name": "X", "linkedPizzaIds": [str(pizza.id)]}
    if op == "create":
        r = auth_client.post(URL, body, format="json")
    else:
        r = auth_client.patch(f"{URL}/{comp.id}", body, format="json")
    assert (r.status_code, r.json()["code"]) == (400, "COMPLEMENT_INVALID")


def test_js_whitespace_completo_na_quantidade():
    for space in ("\u1680", "\u2000", "\u200a", "\u202f", "\u205f", "\u3000", "\u00a0", "\ufeff"):
        assert js_number(f"{space}3{space}") == 3, repr(space)
    assert math.isnan(js_number("3\u200b"))  # zero-width space NAO e espaco para o JS
    for text in ("0x10", "0b1", "0o7"):  # diverge do JS de proposito
        assert math.isnan(js_number(text))


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/store", {"restaurantName": 5}),
        ("/api/v1/store", {"restaurantName": "x", "phone": 11999}),
        ("/api/v1/store/settings", {"printerCopies": "5"}),
        ("/api/v1/store/settings", {"printerCopies": 5.0}),
        ("/api/v1/store/settings", {"printerCopies": True}),
        ("/api/v1/store/settings", {"ordersSoundEnabled": "true"}),
        ("/api/v1/store/settings", {"paymentMethods": {"pix": {"enabled": 1}}}),
        ("/api/v1/store/settings", {"paymentMethods": {"card": {"adjustment": {"value": "5"}}}}),
        (
            "/api/v1/store/delivery-area",
            {
                "deliveryCities": [
                    {
                        "city": "C",
                        "neighborhoods": [
                            {"name": "B", "deliveryTimeInMinutes": "30", "deliveryFee": 100}
                        ],
                    }
                ]
            },
        ),
        (
            "/api/v1/store/delivery-area",
            {
                "deliveryCities": [
                    {
                        "city": "C",
                        "neighborhoods": [
                            {"name": "B", "deliveryTimeInMinutes": 30, "deliveryFee": 5.0}
                        ],
                    }
                ]
            },
        ),
        (
            "/api/v1/store/delivery-area",
            {"deliveryCities": [{"city": 7, "neighborhoods": []}]},
        ),
        (
            "/api/v1/store/opening-hours",
            {"openingHours": [{"dayOfWeek": "1", "startTime": "10:00", "endTime": "11:00"}]},
        ),
    ],
)
def test_loja_nao_coage_tipos(auth_client, path, body):
    r = auth_client.put(path, body, format="json")
    assert r.status_code == 400, (body, r.content[:200])
    assert r.json()["code"] == "VALIDATION_ERROR"


def test_loja_aceita_tipos_corretos(auth_client):
    r = auth_client.put("/api/v1/store/settings", {"printerCopies": 3}, format="json")
    assert r.status_code == 200
    r = auth_client.put(
        "/api/v1/store/settings",
        {"paymentMethods": {"card": {"adjustment": {"value": 2.5}}}},
        format="json",
    )
    assert r.status_code == 200
