from __future__ import annotations

from typing import Any
from uuid import UUID

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.core.mixins import StoreScopedMixin
from apps.payments.services.pix import create_pix_for_invoice
from apps.payments.services.webhook import WebhookRequest, handle_webhook

from .serializers import CreatePixInputSerializer, PixResultSerializer, WebhookResultSerializer
from .throttles import MercadoPagoWebhookThrottle, PixCreateThrottle


class CreatePixView(StoreScopedMixin, APIView):
    throttle_classes = [UserRateThrottle, PixCreateThrottle]

    @extend_schema(
        operation_id="billing_invoice_pix_create",
        description=(
            "Pix da fatura. Se ela já tem um Pix pendente que ainda vale por alguns minutos, "
            "devolve esse (200, `created: false`); senão cria outro no Mercado Pago (201, "
            "`created: true`; validade padrão de 30 min). `payerEmail` é opcional (padrão: "
            "e-mail da conta). Erros: 404 fatura inexistente/de outra loja; 409 "
            "INVOICE_ALREADY_PAID ou INVOICE_INVALID_AMOUNT; 502 MP_UNAVAILABLE, MP_REJECTED ou "
            "MP_INVALID_RESPONSE; 503 sem configuração. Limite de 10/min por usuário."
        ),
        request=CreatePixInputSerializer,
        responses={
            200: PixResultSerializer,
            201: PixResultSerializer,
            409: OpenApiResponse(description="Fatura já paga ou com valor inválido."),
            502: OpenApiResponse(description="Falha ou resposta incompleta do Mercado Pago."),
            503: OpenApiResponse(description="Mercado Pago não configurado."),
        },
    )
    def post(self, request: Request, pk: UUID) -> Response:
        serializer = CreatePixInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payer_email = serializer.validated_data.get("payer_email") or self.store.owner.email
        result = create_pix_for_invoice(self.store, pk, payer_email=payer_email)
        invoice = result.invoice
        body = {
            "created": result.created,
            "invoice_id": invoice.pk,
            "paymentIdMP": invoice.payment_id_mp,
            "pix_code": invoice.pix_code,
            "qr_code": invoice.qr_code_base64,
            "pix_expires_at": invoice.pix_expires_at,
        }
        return Response(
            PixResultSerializer(body).data,
            status=status.HTTP_201_CREATED if result.created else status.HTTP_200_OK,
        )


class MercadoPagoWebhookView(APIView):
    """Webhook do Mercado Pago: publico, autenticado pela assinatura `x-signature`."""

    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    throttle_classes = [MercadoPagoWebhookThrottle]
    parser_classes: list[Any] = []  # corpo cru: lido como bytes pelo service

    @extend_schema(
        operation_id="mercadopago_webhook",
        description=(
            "Notificação de pagamento do Mercado Pago. Exige `x-signature` (`ts=...,v1=...`, "
            "HMAC-SHA256 com o signing secret, `ts` com tolerância de 5 min) e `x-request-id`. "
            "O pagamento é sempre consultado na API do MP e conferido com a fatura (loja, valor "
            "e moeda); o corpo nunca aprova nada. A mesma notificação assinada é processada uma "
            "vez. Respostas: 200 (processada ou ignorada, ver `processed`), 403 assinatura "
            "inválida, 500 falha ao consultar o MP (o MP reenvia), 503 sem segredo configurado."
        ),
        parameters=[
            OpenApiParameter("data.id", OpenApiTypes.STR, description="Id do pagamento."),
            OpenApiParameter("type", OpenApiTypes.STR, description="Tipo (`payment`)."),
            OpenApiParameter(
                "x-signature", OpenApiTypes.STR, OpenApiParameter.HEADER, required=True
            ),
            OpenApiParameter(
                "x-request-id", OpenApiTypes.STR, OpenApiParameter.HEADER, required=True
            ),
        ],
        request=None,
        responses={
            200: WebhookResultSerializer,
            403: OpenApiResponse(description="Assinatura inválida."),
            500: OpenApiResponse(description="Falha ao processar (o MP reenvia)."),
            503: OpenApiResponse(description="Segredo do webhook não configurado."),
        },
    )
    def post(self, request: Request) -> Response:
        outcome = handle_webhook(
            WebhookRequest(
                query=request.query_params,
                body=request.body,
                signature_header=request.headers.get("x-signature", ""),
                request_id=request.headers.get("x-request-id", ""),
            )
        )
        body: dict[str, Any] = {"processed": outcome.processed}
        if outcome.invoice_id is not None:
            body["invoice_id"] = outcome.invoice_id
        if outcome.payment_id is not None:
            body["payment_id"] = outcome.payment_id
        if outcome.message:
            body["message"] = outcome.message
        return Response(WebhookResultSerializer(body).data)
