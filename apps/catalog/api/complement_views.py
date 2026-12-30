from __future__ import annotations

import uuid
from typing import Any

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from apps.catalog import complement_selectors
from apps.catalog.models import Complement
from apps.catalog.services import complements as service
from apps.core.mixins import StoreScopedMixin
from apps.stores.api.views import PublicView
from apps.stores.models import Store

from .complement_serializers import (
    ComplementInputSerializer,
    ComplementSerializer,
    ComplementWriteDocSerializer,
    PublicComplementSerializer,
)

FILTER_PARAMS = [
    OpenApiParameter("productId", uuid.UUID, description="Complementos vinculados ao produto."),
    OpenApiParameter("categoryId", uuid.UUID, description="Complementos vinculados à categoria."),
    OpenApiParameter("pizzaId", uuid.UUID, description="Complementos vinculados à pizza."),
]
_QUERY_KEYS = {"product_id": "productId", "category_id": "categoryId", "pizza_id": "pizzaId"}


class _FilterSerializer(serializers.Serializer[Any]):
    product_id = serializers.UUIDField(required=False)
    category_id = serializers.UUIDField(required=False)
    pizza_id = serializers.UUIDField(required=False)


def parse_filters(request: Request) -> dict[str, uuid.UUID]:
    """Query params `productId`/`categoryId`/`pizzaId`; UUID malformado vira 400."""
    raw = {
        field: request.query_params.get(param)
        for field, param in _QUERY_KEYS.items()
        if request.query_params.get(param) is not None
    }
    serializer = _FilterSerializer(data=raw)
    if not serializer.is_valid():
        # Nomes de campo do cliente (camelCase) nas mensagens.
        raise serializers.ValidationError({_QUERY_KEYS[k]: v for k, v in serializer.errors.items()})
    return dict(serializer.validated_data)


class ComplementBaseView(StoreScopedMixin, GenericAPIView[Complement]):
    serializer_class = ComplementSerializer
    pagination_class = None
    filter_backends: list[Any] = []

    def get_queryset(self) -> QuerySet[Complement]:
        if getattr(self, "swagger_fake_view", False):
            return Complement.objects.none()
        return complement_selectors.complement_queryset().filter(store=self.store)

    def respond(self, complement: Complement, code: int = status.HTTP_200_OK) -> Response:
        # Recarrega com prefetch para refletir opcoes/vinculos recem-gravados.
        fresh = get_object_or_404(self.get_queryset(), pk=complement.pk)
        return Response(ComplementSerializer(fresh).data, status=code)


class ComplementListCreateView(ComplementBaseView):
    @extend_schema(
        operation_id="complement_list",
        description="Complementos da loja; filtros opcionais productId, categoryId, pizzaId (AND).",
        parameters=FILTER_PARAMS,
        responses=ComplementSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        filters = parse_filters(request)
        queryset = complement_selectors.store_complements(self.store.pk, **filters)
        return Response(ComplementSerializer(queryset, many=True).data)

    @extend_schema(
        operation_id="complement_create",
        description=(
            "Cria o complemento. options[].price em centavos; nomes de opção duplicados "
            "(NFC+strip+lower) retornam 400 COMPLEMENT_INVALID."
        ),
        request=ComplementWriteDocSerializer,
        responses={201: ComplementSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = ComplementInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        complement = service.create_complement(self.store, serializer.validated_data)
        return self.respond(complement, status.HTTP_201_CREATED)


class ComplementDetailView(ComplementBaseView):
    @extend_schema(
        operation_id="complement_retrieve",
        description="Complemento da loja com opções e vínculos; de outra loja, 404.",
        responses=ComplementSerializer,
    )
    def get(self, request: Request, pk: uuid.UUID) -> Response:
        return Response(ComplementSerializer(self.get_object()).data)

    @extend_schema(
        operation_id="complement_update",
        description=(
            "Atualização parcial. `options` enviado substitui as opções (ids que já são do "
            "complemento são preservados); linked*Ids enviados substituem os vínculos. "
            "Corpo sem nenhum campo válido: 400."
        ),
        request=ComplementWriteDocSerializer,
        responses=ComplementSerializer,
    )
    def patch(self, request: Request, pk: uuid.UUID) -> Response:
        complement = self.get_object()
        serializer = ComplementInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        service.update_complement(complement, serializer.validated_data)
        return self.respond(complement)

    @extend_schema(
        operation_id="complement_delete",
        description="Exclui o complemento e suas opções; responde true.",
        responses={200: OpenApiTypes.BOOL},
    )
    def delete(self, request: Request, pk: uuid.UUID) -> Response:
        service.delete_complement(self.get_object())
        return Response(True)


class ComplementUnlinkCategoryView(ComplementBaseView):
    @extend_schema(
        operation_id="complement_unlink_category",
        description="Remove o vínculo com a categoria (idempotente); responde true.",
        responses={200: OpenApiTypes.BOOL},
    )
    def delete(self, request: Request, pk: uuid.UUID, category_id: uuid.UUID) -> Response:
        service.unlink_category(self.get_object(), category_id)
        return Response(True)


class ComplementUnlinkPizzaView(ComplementBaseView):
    @extend_schema(
        operation_id="complement_unlink_pizza",
        description="Remove o vínculo com a pizza (idempotente); responde true.",
        responses={200: OpenApiTypes.BOOL},
    )
    def delete(self, request: Request, pk: uuid.UUID, pizza_id: uuid.UUID) -> Response:
        service.unlink_pizza(self.get_object(), pizza_id)
        return Response(True)


class PublicComplementListView(PublicView):
    @extend_schema(
        operation_id="public_store_complements",
        description=(
            "Complementos da loja vinculados a exatamente um de productId, categoryId ou "
            "pizzaId (sem filtro ou com mais de um: 400). Inclui opções e vínculos."
        ),
        parameters=FILTER_PARAMS,
        responses=PublicComplementSerializer(many=True),
    )
    def get(self, request: Request, store_id: uuid.UUID) -> Response:
        store = get_object_or_404(Store, pk=store_id)
        filters = parse_filters(request)
        if len(filters) != 1:
            raise serializers.ValidationError(
                "Informe exatamente um filtro: productId, categoryId ou pizzaId."
            )
        queryset = complement_selectors.store_complements(store.pk, **filters)
        return Response(PublicComplementSerializer(queryset, many=True).data)
