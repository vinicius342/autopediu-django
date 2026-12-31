from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.core.fields import RejectEmptyPatchMixin, StrictBooleanField
from apps.orders.models import Order, OrderDeliveryType, OrderItem, OrderPaymentMethod, OrderStatus

# --- Saida --------------------------------------------------------------------------------------


class OrderItemOptionSerializer(serializers.Serializer[Any]):
    name = serializers.CharField()
    price = serializers.IntegerField(help_text="Centavos, do banco no momento do pedido.")
    quantity = serializers.IntegerField()


class OrderItemComplementSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    name = serializers.CharField()
    options = OrderItemOptionSerializer(many=True)


class OrderItemSerializer(serializers.ModelSerializer[OrderItem]):
    product_id = serializers.CharField(
        source="product_ref",
        help_text="Id do produto ou o id sintético da pizza: pizza-size-{sizeId}-flavors-{n}.",
    )
    price = serializers.IntegerField(source="unit_price_cents", help_text="Centavos.")
    total = serializers.IntegerField(source="total_cents", help_text="Centavos.")
    complements = serializers.SerializerMethodField()
    flavor_ids = serializers.SerializerMethodField()
    flavor_names = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = [
            "product_id",
            "name",
            "price",
            "quantity",
            "observations",
            "total",
            "complements",
            "flavor_ids",
            "flavor_names",
            "flavor_qty",
        ]

    @extend_schema_field(OrderItemComplementSerializer(many=True))
    def get_complements(self, obj: OrderItem) -> list[dict[str, Any]]:
        return [
            {
                "id": complement["id"],
                "name": complement["name"],
                "options": [
                    {"name": o["name"], "price": o["price_cents"], "quantity": o["quantity"]}
                    for o in complement["options"]
                ],
            }
            for complement in obj.complements
        ]

    @extend_schema_field(serializers.ListField(child=serializers.UUIDField()))
    def get_flavor_ids(self, obj: OrderItem) -> list[str]:
        return [flavor["id"] for flavor in obj.flavors]

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_flavor_names(self, obj: OrderItem) -> list[str]:
        return [flavor["name"] for flavor in obj.flavors]


class OrderAddressSnapshotSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    customer_id = serializers.UUIDField()
    street = serializers.CharField()
    number = serializers.CharField()
    complement = serializers.CharField()
    district = serializers.CharField()
    reference_point = serializers.CharField()
    city = serializers.CharField()
    postal_code = serializers.CharField()


class OrderSerializer(serializers.ModelSerializer[Order]):
    """Pedido (painel e cliente). Dinheiro em centavos; `requestFingerprint` nunca sai."""

    address = OrderAddressSnapshotSerializer(
        source="address_snapshot", read_only=True, allow_null=True
    )
    items_total = serializers.IntegerField(source="items_total_cents")
    delivery_fee = serializers.IntegerField(source="delivery_fee_cents")
    total = serializers.IntegerField(source="total_cents")
    items = OrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "store_id",
            "customer_id",
            "client_request_id",
            "restaurant_name",
            "client_name",
            "phone_number",
            "delivery_type",
            "address_id",
            "address",
            "payment_method",
            "change_value",
            "items",
            "items_total",
            "delivery_fee",
            "total",
            "status",
            "production",
            "delivery",
            "created_at",
            "updated_at",
        ]


class OrderChangesSerializer(serializers.Serializer[Any]):
    orders = OrderSerializer(many=True)
    deleted_ids = serializers.ListField(child=serializers.UUIDField())
    cursor = serializers.CharField(
        help_text="Instante do servidor (ISO 8601, UTC) a enviar em `since` na proxima consulta."
    )


# --- Entrada ------------------------------------------------------------------------------------


class OrderUpdateInputSerializer(RejectEmptyPatchMixin, serializers.Serializer[Any]):
    """PATCH do painel: so status, production e delivery (D9: transicoes de status livres)."""

    status = serializers.ChoiceField(choices=OrderStatus.choices, required=False)
    production = StrictBooleanField(required=False)
    delivery = StrictBooleanField(required=False)


MAX_SINCE_DAYS = 31


class OrderChangesQuerySerializer(serializers.Serializer[Any]):
    since = serializers.CharField(required=False)

    def validate_since(self, value: str) -> datetime:
        try:
            parsed = parse_datetime(value)
        except ValueError:
            parsed = None
        if parsed is None or parsed.tzinfo is None:
            raise serializers.ValidationError(
                "Informe um instante ISO 8601 com fuso, ex.: 2026-12-31T15:00:00Z."
            )
        limit = timezone.now() - timedelta(days=MAX_SINCE_DAYS)
        if parsed < limit:
            raise serializers.ValidationError(
                f"`since` não pode ser anterior a {MAX_SINCE_DAYS} dias; recarregue a lista."
            )
        return parsed


class OrderListQuerySerializer(serializers.Serializer[Any]):
    def get_fields(self) -> dict[str, serializers.Field[Any, Any, Any, Any]]:
        # `from` e palavra reservada: os campos sao declarados aqui.
        return {
            "from": serializers.DateField(required=False),
            "to": serializers.DateField(required=False),
        }


class OrderErrorSerializer(serializers.Serializer[Any]):
    """Envelope de erro do pedido publico (a mensagem vem em `error`, contrato legado)."""

    ok = serializers.BooleanField(default=False)
    code = serializers.CharField(
        help_text=(
            "ORDER_INVALID, STORE_CLOSED, PAYMENT_METHOD_UNAVAILABLE, CATEGORY_UNAVAILABLE, "
            "STORE_BLOCKED, PRICE_CHANGED ou ORDER_ALREADY_DELETED."
        )
    )
    error = serializers.CharField()
    total = serializers.IntegerField(required=False, help_text="PRICE_CHANGED: total do servidor.")


# Somente documentacao (OpenAPI) do corpo de POST /public/stores/{storeId}/orders. O corpo real e
# validado no service, na ordem e com os codigos de erro do contrato legado.


class OrderCreateOptionDocSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(help_text="Nome exato da opção cadastrada.")
    quantity = serializers.IntegerField(help_text="1..99; 0 ou omitida = não escolhida.")


class OrderCreateComplementDocSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    options = OrderCreateOptionDocSerializer(many=True, required=False)


class OrderCreateItemDocSerializer(serializers.Serializer[Any]):
    product_id = serializers.CharField(
        help_text="UUID do produto ou pizza-size-{sizeId}-flavors-{n} (pizza)."
    )
    quantity = serializers.IntegerField(help_text="1..99.")
    observations = serializers.CharField(required=False, help_text="Truncada em 500.")
    flavor_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, help_text="Pizza: exatamente n sabores."
    )
    complements = OrderCreateComplementDocSerializer(many=True, required=False)


class OrderCreateDocSerializer(serializers.Serializer[Any]):
    customer_id = serializers.UUIDField(help_text="Cliente da loja (POST .../customers).")
    client_request_id = serializers.CharField(
        required=False, help_text="Idempotência: [A-Za-z0-9_-]{8,64}."
    )
    phone_number = serializers.CharField(help_text="Truncado em 30.")
    client_name = serializers.CharField(required=False, help_text="Truncado em 120.")
    delivery_type = serializers.ChoiceField(choices=OrderDeliveryType.choices)
    address_id = serializers.UUIDField(required=False, help_text="Obrigatório em delivery.")
    payment_method = serializers.ChoiceField(choices=OrderPaymentMethod.choices)
    change_value = serializers.CharField(required=False, help_text="Só cash; 1 a 9 dígitos.")
    total = serializers.IntegerField(
        required=False,
        help_text="Total que o cliente viu (centavos). Divergente do calculado: 409 PRICE_CHANGED.",
    )
    items = OrderCreateItemDocSerializer(many=True)
