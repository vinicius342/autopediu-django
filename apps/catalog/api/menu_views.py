from __future__ import annotations

from uuid import UUID

from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from apps.catalog import menu_selectors
from apps.stores.api.views import PublicView

from .menu_serializers import MenuSerializer


class PublicMenuView(PublicView):
    @extend_schema(
        operation_id="public_store_menu",
        description=(
            "Cardápio completo da loja numa resposta: perfil público, categorias, produtos, "
            "pizzas (com tamanhos e sabores aninhados), complementos (com opções e vínculos), "
            "settings públicos (somente paymentMethods) e área de entrega. Itens indisponíveis "
            "vêm com available=false; o cliente filtra. Loja inexistente: 404."
        ),
        responses=MenuSerializer,
    )
    def get(self, request: Request, store_id: UUID) -> Response:
        menu = menu_selectors.public_menu(store_id)
        if menu is None:
            raise Http404
        return Response(MenuSerializer(menu).data)
