"""Matriz de permissao GERADA do resolver: toda rota de /api/v1/ fora da allowlist publica
precisa responder 401 sem token. Uma rota nova entra na matriz automaticamente."""

import re
import uuid
from typing import Any

import pytest
from django.core.cache import cache
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.permissions import IsAuthenticated

from apps.core.permissions import StoreOwnerPermission

# Allowlist EXPLICITA das rotas publicas (rota relativa a /api/v1/). Adicionar aqui e decisao
# consciente: qualquer outra rota exige autenticacao.
PUBLIC_ROUTES = {
    "public/stores/by-slug/<slug:slug>",
    "public/stores/<uuid:store_id>/settings",
    "public/stores/<uuid:store_id>/delivery-area",
    "public/stores/<uuid:store_id>/categories",
    "public/stores/<uuid:store_id>/products",
    "public/stores/<uuid:store_id>/pizzas",
    "public/stores/<uuid:store_id>/pizzas/<uuid:pizza_id>/sizes",
    "public/stores/<uuid:store_id>/pizzas/<uuid:pizza_id>/flavors",
    "public/stores/<uuid:store_id>/complements",
    "public/stores/<uuid:store_id>/menu",
    # Webhook do Mercado Pago: sem token, autenticado pela assinatura x-signature, com throttle
    # proprio (ver WEBHOOK_LIMITS e tests/payments/test_webhook.py).
    "webhooks/mercadopago",
}
WEBHOOK_LIMITS = {"webhooks/mercadopago": 120}
WEBHOOK_ROUTES = set(WEBHOOK_LIMITS)

# Rotas publicas do cliente final (autoatendimento, sem login): aceitam escrita, entao cada metodo
# tem throttle proprio. Valor = {metodo: requisicoes aceitas antes do 429}; o throttle roda antes
# da validacao, entao corpo vazio basta. Ver tests/customers e tests/orders para o comportamento.
CUSTOMERS = "public/stores/<uuid:store_id>/customers"
PUBLIC_CLIENT_LIMITS = {
    f"{CUSTOMERS}/lookup": {"post": 20},
    CUSTOMERS: {"post": 10},
    f"{CUSTOMERS}/<uuid:customer_id>": {"patch": 10},
    f"{CUSTOMERS}/<uuid:customer_id>/addresses": {"get": 120, "post": 10},
    f"{CUSTOMERS}/<uuid:customer_id>/addresses/<uuid:address_id>": {"patch": 10, "delete": 10},
    f"{CUSTOMERS}/<uuid:customer_id>/orders": {"get": 120},
    "public/stores/<uuid:store_id>/orders": {"post": 10},
}
PUBLIC_CLIENT_ROUTES = set(PUBLIC_CLIENT_LIMITS)

# Rotas de autenticacao SEM credencial (POST). Tem throttle proprio e validam o corpo; ver
# tests/accounts. Cada uma responde 400 a um corpo vazio, nunca 401/500.
PUBLIC_AUTH_ROUTES = {
    "auth/register",
    "auth/login",
    "auth/refresh",
    "auth/logout",
    "auth/password/reset",
    "auth/password/reset/confirm",
}

# Exigem so usuario autenticado (nao dependem de loja: ex.: conta de staff sem loja).
AUTHENTICATED_ROUTES = {
    "auth/me",
    "auth/password/change",
}

SAMPLES = {"uuid": str(uuid.uuid4()), "slug": "qualquer", "int": "1", "str": "x"}
MESSAGE = "Sessão inválida ou expirada. Faça login novamente."
READ_METHODS = {"get", "head", "options"}


def _walk(patterns: list[Any], prefix: str = "") -> list[tuple[str, Any]]:
    routes: list[tuple[str, Any]] = []
    for p in patterns:
        route = prefix + str(p.pattern)
        if isinstance(p, URLResolver):
            routes += _walk(p.url_patterns, route)
        elif isinstance(p, URLPattern):
            routes.append((route, p.callback))
    return routes


def api_routes() -> list[tuple[str, Any]]:
    prefix = "api/v1/"
    return [
        (route.removeprefix(prefix), callback)
        for route, callback in _walk(get_resolver().url_patterns)
        if route.startswith(prefix)
    ]


def concrete(route: str) -> str:
    url = re.sub(r"<(\w+):\w+>", lambda m: SAMPLES[m.group(1)], route)
    return "/api/v1/" + url


def methods_of(callback: Any) -> list[str]:
    view_class = callback.cls
    return [m for m in view_class.http_method_names if m != "options" and hasattr(view_class, m)]


ROUTES = api_routes()
NOT_STORE_ROUTES = PUBLIC_ROUTES | PUBLIC_CLIENT_ROUTES | PUBLIC_AUTH_ROUTES | AUTHENTICATED_ROUTES
PRIVATE = [(r, cb) for r, cb in ROUTES if r not in NOT_STORE_ROUTES]
PUBLIC = [(r, cb) for r, cb in ROUTES if r in PUBLIC_ROUTES - WEBHOOK_ROUTES]
WEBHOOK = [(r, cb) for r, cb in ROUTES if r in WEBHOOK_ROUTES]
PUBLIC_CLIENT = [(r, cb) for r, cb in ROUTES if r in PUBLIC_CLIENT_ROUTES]
PUBLIC_AUTH = [(r, cb) for r, cb in ROUTES if r in PUBLIC_AUTH_ROUTES]
AUTHENTICATED = [(r, cb) for r, cb in ROUTES if r in AUTHENTICATED_ROUTES]


def test_o_resolver_encontrou_rotas():
    assert len(ROUTES) >= 8
    assert PRIVATE


def test_toda_rota_publica_da_allowlist_existe():
    found = {r for r, _ in ROUTES}
    assert found >= NOT_STORE_ROUTES, f"allowlist com rota inexistente: {NOT_STORE_ROUTES - found}"


@pytest.mark.parametrize(("route", "callback"), PRIVATE, ids=[r for r, _ in PRIVATE])
def test_rota_privada_sem_token_da_401(api_client, route, callback):
    methods = methods_of(callback)
    assert methods, f"{route} sem handlers"
    for method in methods:
        response = getattr(api_client, method)(concrete(route), {}, format="json")
        assert response.status_code == 401, f"{method.upper()} {route}"
        assert response.json() == {"ok": False, "message": MESSAGE}


@pytest.mark.parametrize(("route", "callback"), PRIVATE, ids=[r for r, _ in PRIVATE])
def test_rota_privada_exige_permissao_de_dono_de_loja(route, callback):
    permissions = callback.cls.permission_classes
    assert StoreOwnerPermission in permissions, f"{route} sem StoreOwnerPermission"


@pytest.mark.parametrize(("route", "callback"), PUBLIC, ids=[r for r, _ in PUBLIC])
def test_rota_publica_nao_exige_token(api_client, route, callback):
    for method in methods_of(callback):
        assert method in READ_METHODS, f"{route}: rota publica com {method}"
        response = getattr(api_client, method)(concrete(route))
        assert response.status_code in (200, 404), f"{method.upper()} {route}"


@pytest.mark.parametrize(("route", "callback"), PUBLIC_CLIENT, ids=[r for r, _ in PUBLIC_CLIENT])
def test_rota_publica_do_cliente_nao_exige_token_e_declara_todos_os_metodos(
    api_client, route, callback
):
    assert callback.cls.authentication_classes == [], route
    assert set(methods_of(callback)) == set(PUBLIC_CLIENT_LIMITS[route]), route
    for method in methods_of(callback):
        response = getattr(api_client, method)(concrete(route), {}, format="json")
        # Sem token nunca e 401/403; recurso inexistente (ids aleatorios) = 404 e corpo vazio = 400.
        assert response.status_code in (400, 404), f"{method.upper()} {route}"
        assert response.json()["ok"] is False


@pytest.mark.parametrize(("route", "callback"), PUBLIC_CLIENT, ids=[r for r, _ in PUBLIC_CLIENT])
def test_rota_publica_do_cliente_e_realmente_limitada(api_client, route, callback):
    for method, limit in PUBLIC_CLIENT_LIMITS[route].items():
        cache.clear()
        for i in range(limit):
            response = getattr(api_client, method)(concrete(route), {}, format="json")
            assert response.status_code != 429, (method, route, i)
        response = getattr(api_client, method)(concrete(route), {}, format="json")
        assert response.status_code == 429, f"{method.upper()} {route}"
        assert response.json()["code"] == "RATE_LIMITED"


@pytest.mark.parametrize(("route", "callback"), PUBLIC_AUTH, ids=[r for r, _ in PUBLIC_AUTH])
def test_rota_publica_de_auth_so_aceita_post_e_valida_o_corpo(api_client, route, callback):
    assert methods_of(callback) == ["post"], route
    response = api_client.post(concrete(route), {}, format="json")
    assert response.status_code == 400, route
    assert response.json()["code"] == "VALIDATION_ERROR"


# Requisicoes aceitas antes do 429, por rota publica de auth (limite efetivo do throttle mais
# restritivo; corpo vazio basta: o throttle roda antes da validacao).
PUBLIC_AUTH_LIMITS = {
    "auth/register": 5,
    "auth/login": 5,
    "auth/refresh": 120,
    "auth/logout": 120,
    "auth/password/reset": 3,
    "auth/password/reset/confirm": 120,
}


def test_todas_as_rotas_publicas_de_auth_tem_limite_declarado():
    assert set(PUBLIC_AUTH_LIMITS) == PUBLIC_AUTH_ROUTES


@pytest.mark.parametrize(("route", "callback"), PUBLIC_AUTH, ids=[r for r, _ in PUBLIC_AUTH])
def test_rota_publica_de_auth_e_realmente_limitada(api_client, route, callback):
    assert callback.cls.authentication_classes == [], route
    limit = PUBLIC_AUTH_LIMITS[route]
    for i in range(limit):
        assert api_client.post(concrete(route), {}, format="json").status_code == 400, (route, i)
    response = api_client.post(concrete(route), {}, format="json")
    assert response.status_code == 429, route
    assert response.json()["code"] == "RATE_LIMITED"
    assert int(response["Retry-After"]) >= 1


@pytest.mark.parametrize(("route", "callback"), AUTHENTICATED, ids=[r for r, _ in AUTHENTICATED])
def test_rota_autenticada_sem_token_da_401(api_client, route, callback):
    for method in methods_of(callback):
        response = getattr(api_client, method)(concrete(route), {}, format="json")
        assert response.status_code == 401, f"{method.upper()} {route}"
        assert response.json() == {"ok": False, "message": MESSAGE}


@pytest.mark.parametrize(("route", "callback"), AUTHENTICATED, ids=[r for r, _ in AUTHENTICATED])
def test_rota_autenticada_exige_is_authenticated(route, callback):
    assert IsAuthenticated in callback.cls.permission_classes, route


@pytest.mark.parametrize(("route", "callback"), WEBHOOK, ids=[r for r, _ in WEBHOOK])
def test_webhook_e_publico_so_aceita_post_e_exige_assinatura(api_client, route, callback):
    assert route in PUBLIC_ROUTES
    assert callback.cls.authentication_classes == [], route
    assert methods_of(callback) == ["post"], route
    response = api_client.post(concrete(route), {}, format="json")
    # Sem token nunca e 401; sem assinatura valida e 403.
    assert response.status_code == 403, route
    assert response.json()["code"] == "INVALID_SIGNATURE"


@pytest.mark.parametrize(("route", "callback"), WEBHOOK, ids=[r for r, _ in WEBHOOK])
def test_webhook_tem_throttle_proprio(api_client, route, callback):
    limit = WEBHOOK_LIMITS[route]
    for i in range(limit):
        assert api_client.post(concrete(route), {}, format="json").status_code == 403, (route, i)
    response = api_client.post(concrete(route), {}, format="json")
    assert response.status_code == 429, route
    assert response.json()["code"] == "RATE_LIMITED"
