"""Rotas da API v1. Cada app registra aqui suas rotas a medida que forem criadas."""

from django.urls import URLPattern, URLResolver

urlpatterns: list[URLPattern | URLResolver] = []
