from django.db import models

from apps.core.models import TimestampedModel, UUIDPrimaryKeyModel
from apps.stores.models import Store


class Customer(UUIDPrimaryKeyModel, TimestampedModel):
    """Cliente final, sem login, POR LOJA (D5): o mesmo telefone em duas lojas = dois registros."""

    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="customers")
    name = models.CharField(max_length=120, null=True, blank=True)  # noqa: DJ001 (spec: NULL)
    phone_number = models.CharField(max_length=13)  # so digitos, 10..13

    class Meta:
        db_table = "customers_customer"
        constraints = [
            models.UniqueConstraint(
                fields=["store", "phone_number"], name="uq_customer_store_phone"
            ),
            models.CheckConstraint(
                condition=models.Q(phone_number__regex=r"^\d{10,13}$"),
                name="ck_customer_phone_digits",
            ),
        ]

    def __str__(self) -> str:
        return self.name or self.phone_number


class Address(UUIDPrimaryKeyModel, TimestampedModel):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="addresses")
    street = models.CharField(max_length=150)
    number = models.CharField(max_length=20)
    complement = models.CharField(max_length=100, blank=True, default="")
    district = models.CharField(max_length=100)
    reference_point = models.CharField(max_length=150, blank=True, default="")
    city = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20, blank=True, default="")

    class Meta:
        db_table = "customers_address"
        verbose_name_plural = "addresses"
        indexes = [models.Index(fields=["customer"], name="ix_address_customer")]

    def __str__(self) -> str:
        return f"{self.street}, {self.number} - {self.district}"
