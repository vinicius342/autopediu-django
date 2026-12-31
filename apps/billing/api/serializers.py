from __future__ import annotations

from typing import Any

from rest_framework import serializers

from apps.billing.models import Invoice, InvoiceStatus, Subscription


class SubscriptionSerializer(serializers.ModelSerializer[Subscription]):
    """Assinatura da loja. `price` em centavos."""

    price = serializers.IntegerField(source="price_cents")

    class Meta:
        model = Subscription
        fields = [
            "id",
            "store_id",
            "plan",
            "price",
            "status",
            "is_trial",
            "trial_ends_at",
            "current_period_start",
            "current_period_end",
            "next_billing_date",
            "created_at",
            "updated_at",
        ]


class InvoiceSerializer(serializers.ModelSerializer[Invoice]):
    """Fatura. `amount` em centavos; `qrCode` = imagem do QR em base64."""

    amount = serializers.IntegerField(source="amount_cents")
    qr_code = serializers.CharField(source="qr_code_base64")
    # Nome mantido do contrato do front (o camelCase automatico daria `paymentIdMp`).
    paymentIdMP = serializers.CharField(source="payment_id_mp", allow_null=True)

    class Meta:
        model = Invoice
        fields = [
            "id",
            "store_id",
            "subscription_id",
            "amount",
            "method",
            "status",
            "reference_month",
            "due_date",
            "paymentIdMP",
            "pix_code",
            "qr_code",
            "pix_expires_at",
            "mp_status",
            "mp_status_detail",
            "paid_at",
            "created_at",
            "updated_at",
        ]


class InvoiceListQuerySerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=InvoiceStatus.choices, required=False)


class GenerateInvoiceResultSerializer(serializers.Serializer[Any]):
    created = serializers.BooleanField()
    invoice_id = serializers.UUIDField()
    message = serializers.CharField()
