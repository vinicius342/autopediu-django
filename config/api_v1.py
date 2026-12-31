"""Rotas da API v1. Cada app registra aqui suas rotas a medida que forem criadas."""

from django.urls import URLPattern, URLResolver, include, path

urlpatterns: list[URLPattern | URLResolver] = [
    path("", include("apps.accounts.api.urls")),
    path("", include("apps.stores.api.urls")),
    path("", include("apps.catalog.api.catalog_urls")),
    path("", include("apps.catalog.api.complement_urls")),
    path("", include("apps.customers.api.urls")),
    path("", include("apps.orders.api.urls")),
    path("", include("apps.billing.api.urls")),
    path("", include("apps.payments.api.urls")),
    path("", include("apps.media.api.urls")),
]
