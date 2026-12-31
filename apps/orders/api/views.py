from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from apps.core.mixins import StoreScopedMixin
from apps.core.throttles import FailFastThrottleMixin
from apps.customers import selectors as customer_selectors
from apps.orders import selectors
from apps.orders.exceptions import OrderInvalidError
from apps.orders.models import Order
from apps.orders.services import panel
from apps.orders.services.create_order import create_order
from apps.stores import selectors as store_selectors
from apps.stores.api.views import PublicView

from .serializers import (
    OrderChangesQuerySerializer,
    OrderChangesSerializer,
    OrderCreateDocSerializer,
    OrderErrorSerializer,
    OrderListQuerySerializer,
    OrderSerializer,
    OrderUpdateInputSerializer,
)
from .throttles import OrderCreateIpThrottle, OrderCreatePhoneThrottle, OrdersPollThrottle

# --- Rotas publicas (autoatendimento) -----------------------------------------------------------


class PublicOrderCreateView(FailFastThrottleMixin, PublicView):
    throttle_classes = [OrderCreateIpThrottle, OrderCreatePhoneThrottle]

    @extend_schema(
        operation_id="public_order_create",
        description=(
            "Cria o pedido. Itens, endereço, frete e total são recalculados no servidor; preços "
            "enviados são ignorados. `clientRequestId` torna o reenvio idempotente (devolve o "
            "mesmo pedido com 201; outro cliente ou outro conteúdo: 409 ORDER_INVALID; pedido já "
            "removido: 409 ORDER_ALREADY_DELETED). Erros: "
            "400 ORDER_INVALID, STORE_CLOSED, PAYMENT_METHOD_UNAVAILABLE, CATEGORY_UNAVAILABLE; "
            "403 STORE_BLOCKED; 409 PRICE_CHANGED (com o `total` do servidor). Mensagem de erro no "
            "campo `error`."
        ),
        request=OrderCreateDocSerializer,
        responses={
            201: OrderSerializer,
            400: OrderErrorSerializer,
            403: OrderErrorSerializer,
            409: OrderErrorSerializer,
        },
    )
    def post(self, request: Request, store_id: UUID) -> Response:
        store = get_object_or_404(store_selectors.store_profile_queryset(), pk=store_id)
        if not isinstance(request.data, dict):
            raise OrderInvalidError("Pedido inválido.")
        order = create_order(store, request.data)
        return Response(
            OrderSerializer(selectors.get_order(order.pk)).data, status.HTTP_201_CREATED
        )


class CustomerOrderListView(PublicView):
    throttle_classes = [AnonRateThrottle]

    @extend_schema(
        operation_id="public_customer_orders",
        description=(
            "Pedidos do cliente NESTA loja (até 100, do mais recente ao mais antigo). Cliente "
            "de outra loja: 404."
        ),
        responses=OrderSerializer(many=True),
    )
    def get(self, request: Request, store_id: UUID, customer_id: UUID) -> Response:
        customer = customer_selectors.get_store_customer(store_id, customer_id)
        orders = selectors.customer_orders(store_id, customer.pk)
        return Response(OrderSerializer(orders, many=True).data)


# --- Painel do lojista --------------------------------------------------------------------------


class OrderBaseView(StoreScopedMixin, GenericAPIView[Order]):
    serializer_class = OrderSerializer
    pagination_class = None
    filter_backends: list[Any] = []

    def get_queryset(self) -> QuerySet[Order]:
        if getattr(self, "swagger_fake_view", False):
            return Order.objects.none()
        return selectors.order_queryset().filter(store=self.store)


class OrderListView(OrderBaseView):
    @extend_schema(
        operation_id="order_list",
        description=(
            "Pedidos da loja criados no período (`from`/`to`, YYYY-MM-DD, inclusive, fuso da "
            "loja). Padrão: hoje. Janela máxima de 366 dias. Removidos não aparecem."
        ),
        parameters=[
            OpenApiParameter("from", OpenApiTypes.DATE, description="Primeiro dia (padrão: hoje)."),
            OpenApiParameter("to", OpenApiTypes.DATE, description="Último dia (padrão: hoje)."),
        ],
        responses=OrderSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        query = OrderListQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        orders = panel.list_orders(
            self.store, query.validated_data.get("from"), query.validated_data.get("to")
        )
        return Response(OrderSerializer(orders, many=True).data)


class OrderChangesView(OrderBaseView):
    throttle_classes = [OrdersPollThrottle]

    @extend_schema(
        operation_id="order_changes",
        description=(
            "Feed de polling do painel (substitui o onSnapshot). Sem `since`: pedidos de hoje. "
            "Com `since` (o `cursor` da resposta anterior): pedidos criados/alterados desde então "
            "(com 5 s de sobreposição; deduplique por `id` + `updatedAt`) e `deletedIds`. "
            "Limite de 120 consultas/min por usuário (várias abas do painel)."
        ),
        parameters=[
            OpenApiParameter(
                "since",
                OpenApiTypes.DATETIME,
                description="Cursor ISO 8601 com fuso (use o `cursor`).",
            )
        ],
        responses=OrderChangesSerializer,
    )
    def get(self, request: Request) -> Response:
        query = OrderChangesQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        changes = panel.order_changes(self.store, query.validated_data.get("since"))
        return Response(
            OrderChangesSerializer(
                {
                    "orders": changes.orders,
                    "deleted_ids": changes.deleted_ids,
                    "cursor": changes.cursor,
                }
            ).data
        )


class OrderDetailView(OrderBaseView):
    @extend_schema(
        operation_id="order_retrieve",
        description="Pedido da loja; de outra loja ou removido, 404.",
        responses=OrderSerializer,
    )
    def get(self, request: Request, pk: UUID) -> Response:
        return Response(OrderSerializer(self.get_object()).data)

    @extend_schema(
        operation_id="order_update",
        description=(
            "Atualiza só `status`, `production` e `delivery` (transições de status livres, D9). "
            "Outros campos são ignorados; corpo sem campo válido: 400."
        ),
        request=OrderUpdateInputSerializer,
        responses=OrderSerializer,
    )
    def patch(self, request: Request, pk: UUID) -> Response:
        serializer = OrderUpdateInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        order = panel.update_order(self.store, pk, serializer.validated_data)
        return Response(OrderSerializer(order).data)

    @extend_schema(
        operation_id="order_delete",
        description="Remove o pedido (soft delete); ele passa a constar em `deletedIds` do feed.",
        responses={200: OpenApiTypes.BOOL},
    )
    def delete(self, request: Request, pk: UUID) -> Response:
        panel.delete_order(self.store, pk)
        return Response(True)
