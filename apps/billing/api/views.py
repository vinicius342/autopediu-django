from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db.models import QuerySet
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing import selectors
from apps.billing.exceptions import SubscriptionNotFoundError
from apps.billing.models import Invoice
from apps.billing.services.invoices import generate_invoice_now
from apps.core.mixins import StoreScopedMixin

from .serializers import (
    GenerateInvoiceResultSerializer,
    InvoiceListQuerySerializer,
    InvoiceSerializer,
    SubscriptionSerializer,
)

CREATED_MESSAGE = "Fatura criada com sucesso."
EXISTING_MESSAGE = "Já existe uma fatura (pendente, paga ou com Pix expirado) para o mês atual."


class SubscriptionView(StoreScopedMixin, APIView):
    @extend_schema(
        operation_id="billing_subscription_retrieve",
        description=(
            "Assinatura da loja (preço em centavos). Só leitura: plano, preço, status, trial e "
            "ciclo são definidos pelo servidor. Sem assinatura: 404."
        ),
        responses=SubscriptionSerializer,
    )
    def get(self, request: Request) -> Response:
        subscription = selectors.get_subscription(self.store)
        if subscription is None:
            raise SubscriptionNotFoundError("Billing ainda não foi criado para este restaurante.")
        return Response(SubscriptionSerializer(subscription).data)


class InvoiceBaseView(StoreScopedMixin, GenericAPIView[Invoice]):
    serializer_class = InvoiceSerializer
    pagination_class = None
    filter_backends: list[Any] = []

    def get_queryset(self) -> QuerySet[Invoice]:
        if getattr(self, "swagger_fake_view", False):
            return Invoice.objects.none()
        return selectors.store_invoices(self.store)


class InvoiceListView(InvoiceBaseView):
    @extend_schema(
        operation_id="billing_invoice_list",
        description="Faturas da loja, mais recentes primeiro. Filtro opcional por `status`.",
        parameters=[InvoiceListQuerySerializer],
        responses=InvoiceSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        query = InvoiceListQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        invoices = selectors.list_invoices(self.store, query.validated_data.get("status"))
        return Response(InvoiceSerializer(invoices, many=True).data)


def _etag(invoice: Invoice) -> str:
    return f'W/"{invoice.pk}-{int(invoice.updated_at.timestamp() * 1000)}"'


def _etag_matches(header: str, etag: str) -> bool:
    def opaque(tag: str) -> str:
        return tag.strip().removeprefix("W/")

    candidates = [opaque(tag) for tag in header.split(",") if tag.strip()]
    return "*" in candidates or opaque(etag) in candidates


class InvoiceDetailView(InvoiceBaseView):
    @extend_schema(
        operation_id="billing_invoice_retrieve",
        description=(
            "Fatura da loja (de outra loja: 404). Responde com `ETag`; com `If-None-Match` "
            "igual devolve 304 sem corpo (polling barato da tela do Pix)."
        ),
        parameters=[
            OpenApiParameter(
                "If-None-Match",
                OpenApiTypes.STR,
                OpenApiParameter.HEADER,
                description="ETag recebido na resposta anterior.",
            )
        ],
        responses={200: InvoiceSerializer, 304: OpenApiResponse(description="Não modificada.")},
    )
    def get(self, request: Request, pk: UUID) -> Response:
        invoice = self.get_object()
        etag = _etag(invoice)
        headers = {"ETag": etag, "Cache-Control": "no-cache, private"}
        if _etag_matches(request.headers.get("If-None-Match", ""), etag):
            return Response(status=status.HTTP_304_NOT_MODIFIED, headers=headers)
        return Response(InvoiceSerializer(invoice).data, headers=headers)


class GenerateInvoiceView(StoreScopedMixin, APIView):
    @extend_schema(
        operation_id="billing_invoice_generate",
        description=(
            "Gera a fatura do mês atual. 201 `created: true`; se já existe fatura do mês "
            "(qualquer status), 200 `created: false` com o id dela. Erros: 404 sem assinatura; "
            "409 SUBSCRIPTION_INACTIVE, TRIAL_ACTIVE ou INVALID_PRICE. Sem corpo."
        ),
        request=None,
        responses={
            200: GenerateInvoiceResultSerializer,
            201: GenerateInvoiceResultSerializer,
            409: OpenApiResponse(description="Assinatura inativa, em trial ou preço inválido."),
        },
    )
    def post(self, request: Request) -> Response:
        result = generate_invoice_now(self.store)
        body = {
            "created": result.created,
            "invoice_id": result.invoice.pk,
            "message": CREATED_MESSAGE if result.created else EXISTING_MESSAGE,
        }
        return Response(
            GenerateInvoiceResultSerializer(body).data,
            status=status.HTTP_201_CREATED if result.created else status.HTTP_200_OK,
        )
