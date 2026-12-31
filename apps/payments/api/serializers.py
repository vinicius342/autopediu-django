from __future__ import annotations

from typing import Any

from rest_framework import serializers


class CreatePixInputSerializer(serializers.Serializer[Any]):
    """`payerEmail` opcional (padrão: e-mail do usuário logado, D12). `notificationUrl` enviado
    pelo cliente é ignorado: a URL vem do servidor (D16)."""

    payer_email = serializers.EmailField(required=False, max_length=254)


class PixResultSerializer(serializers.Serializer[Any]):
    created = serializers.BooleanField()
    invoice_id = serializers.UUIDField()
    paymentIdMP = serializers.CharField()  # contrato do front
    pix_code = serializers.CharField()
    qr_code = serializers.CharField(help_text="Imagem do QR Code em base64.")
    pix_expires_at = serializers.DateTimeField()


class WebhookResultSerializer(serializers.Serializer[Any]):
    processed = serializers.BooleanField()
    invoice_id = serializers.UUIDField(required=False)
    payment_id = serializers.CharField(required=False)
    message = serializers.CharField(required=False)
