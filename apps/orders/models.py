import re
from typing import Any

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.catalog.models import PizzaSize, Product
from apps.core.models import TimestampedModel, UUIDPrimaryKeyModel
from apps.customers.models import Address, Customer
from apps.stores.models import Store

CLIENT_REQUEST_ID_REGEX = r"^[A-Za-z0-9_-]{8,64}$"


class OrderStatus(models.TextChoices):
    PENDING = "pending", "Pendente"
    CONFIRMED = "confirmed", "Confirmado"
    PREPARING = "preparing", "Em preparo"
    READY = "ready", "Pronto"
    DELIVERED = "delivered", "Entregue"
    CANCELLED = "cancelled", "Cancelado"


class OrderDeliveryType(models.TextChoices):
    PICKUP = "pickup", "Retirada"
    DELIVERY = "delivery", "Entrega"


class OrderPaymentMethod(models.TextChoices):
    CREDIT_CARD = "credit_card", "Cartao de credito"
    DEBIT_CARD = "debit_card", "Cartao de debito"
    PIX = "pix", "Pix"
    CASH = "cash", "Dinheiro"


class OrderQuerySet(models.QuerySet["Order"]):
    def touch_update(self, **fields: Any) -> int:
        """`update()` que tambem renova `updated_at` (o `update()` comum nao o faz).

        Use no lugar de `update()` em PATCH em massa e soft delete, para o feed de polling
        (`store, updated_at`) enxergar a mudanca.
        """
        return self.update(updated_at=timezone.now(), **fields)


class Order(UUIDPrimaryKeyModel, TimestampedModel):
    objects = OrderQuerySet.as_manager()

    Status = OrderStatus
    DeliveryType = OrderDeliveryType
    PaymentMethod = OrderPaymentMethod

    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="orders")
    customer = models.ForeignKey(
        Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders"
    )
    client_request_id = models.CharField(max_length=64, null=True, blank=True)  # noqa: DJ001
    # sha256 hex; nunca serializado.
    request_fingerprint = models.CharField(max_length=64, null=True, blank=True)  # noqa: DJ001
    restaurant_name = models.CharField(max_length=120)  # snapshot do perfil
    client_name = models.CharField(max_length=120, blank=True, default="")
    phone_number = models.CharField(max_length=30)
    delivery_type = models.CharField(max_length=8, choices=OrderDeliveryType.choices)
    address = models.ForeignKey(
        Address, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders"
    )
    address_snapshot = models.JSONField(null=True, blank=True)
    payment_method = models.CharField(max_length=12, choices=OrderPaymentMethod.choices)
    change_value = models.CharField(max_length=9, blank=True, default="")  # digitos, so cash
    items_total_cents = models.IntegerField()
    delivery_fee_cents = models.IntegerField(default=0)
    total_cents = models.IntegerField()
    status = models.CharField(
        max_length=10, choices=OrderStatus.choices, default=OrderStatus.PENDING
    )
    production = models.BooleanField(default=False)
    delivery = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)  # soft delete (feed de polling)

    class Meta:
        db_table = "orders_order"
        indexes = [
            models.Index(fields=["store", "-created_at"], name="ix_order_store_created"),
            models.Index(fields=["store", "updated_at"], name="ix_order_store_updated"),
            models.Index(fields=["customer", "-created_at"], name="ix_order_customer_created"),
            models.Index(
                fields=["store", "deleted_at"],
                condition=models.Q(deleted_at__isnull=False),
                name="ix_order_store_deleted",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["store", "client_request_id"],
                condition=models.Q(client_request_id__isnull=False),
                name="uq_order_store_client_request",
            ),
            models.CheckConstraint(
                condition=models.Q(client_request_id__isnull=True)
                | models.Q(client_request_id__regex=CLIENT_REQUEST_ID_REGEX),
                name="ck_order_client_request_id_format",
            ),
            models.CheckConstraint(
                condition=models.Q(items_total_cents__gte=0), name="ck_order_items_total_gte_0"
            ),
            models.CheckConstraint(
                condition=models.Q(delivery_fee_cents__gte=0), name="ck_order_fee_gte_0"
            ),
            models.CheckConstraint(
                condition=models.Q(total_cents__gte=0), name="ck_order_total_gte_0"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    total_cents=models.F("items_total_cents") + models.F("delivery_fee_cents")
                ),
                name="ck_order_total_is_sum",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=OrderStatus.values), name="ck_order_status_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(delivery_type__in=OrderDeliveryType.values),
                name="ck_order_delivery_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(payment_method__in=OrderPaymentMethod.values),
                name="ck_order_payment_method_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.pk} ({self.status})"

    def clean(self) -> None:
        super().clean()
        if self.client_request_id and not re.fullmatch(
            CLIENT_REQUEST_ID_REGEX, self.client_request_id
        ):
            raise ValidationError({"client_request_id": "Formato invalido."})
        # Integridade loja x cliente/endereco (a FK composta e opcional na spec).
        customer = self.customer
        if customer is not None and self.store_id and customer.store_id != self.store_id:
            raise ValidationError({"customer": "O cliente pertence a outra loja."})
        address = self.address
        if address is not None and customer is not None and address.customer_id != customer.pk:
            raise ValidationError({"address": "O endereco pertence a outro cliente."})


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveSmallIntegerField(default=0)
    # id enviado pelo cliente, inclusive o sintetico de pizza (pizza-size-<id>-flavors-<n>).
    product_ref = models.CharField(max_length=160)
    product = models.ForeignKey(
        Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="order_items"
    )
    pizza_size = models.ForeignKey(
        PizzaSize, on_delete=models.SET_NULL, null=True, blank=True, related_name="order_items"
    )
    name = models.CharField(max_length=200)
    unit_price_cents = models.IntegerField()
    quantity = models.PositiveSmallIntegerField()
    observations = models.CharField(max_length=500, blank=True, default="")
    flavor_qty = models.PositiveSmallIntegerField(null=True, blank=True)
    flavors = models.JSONField(default=list, blank=True)  # [{id, name}]
    # [{id, name, options: [{name, priceCents, quantity}]}]
    complements = models.JSONField(default=list, blank=True)
    total_cents = models.IntegerField()

    class Meta:
        db_table = "orders_order_item"
        indexes = [models.Index(fields=["order", "position"], name="ix_order_item_order_pos")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(unit_price_cents__gte=0), name="ck_order_item_unit_price_gte_0"
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1, quantity__lte=99),
                name="ck_order_item_quantity_1_99",
            ),
            models.CheckConstraint(
                condition=models.Q(total_cents__gte=0), name="ck_order_item_total_gte_0"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.quantity}x {self.name}"
