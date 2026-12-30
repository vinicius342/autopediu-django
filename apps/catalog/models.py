from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import (
    NameKeyModel,
    TimestampedModel,
    UUIDPrimaryKeyModel,
    name_key_not_blank_constraint,
)
from apps.stores.models import Store

# Integridade loja x pai (categoria, pizza, ...) e garantida por clean()/services; a FK composta
# `(parent_id, store_id)` foi deliberadamente omitida (opcional na spec).
_STORE_MISMATCH = "O registro pertence a outra loja."


def default_flavor_quantities() -> list[int]:
    return [1]


class Category(UUIDPrimaryKeyModel, TimestampedModel):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    sort_order = models.IntegerField(default=0)
    available = models.BooleanField(default=True)
    # [{day, enabled, timeRanges: [{start, end}]}]; null = sempre disponivel (serializer valida).
    available_days = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "catalog_category"
        verbose_name_plural = "categories"
        indexes = [models.Index(fields=["store", "sort_order"], name="ix_category_store_sort")]

    def __str__(self) -> str:
        return self.name


class Product(UUIDPrimaryKeyModel, TimestampedModel):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="products")
    # D8: bloqueia apagar categoria com produtos (RestrictedError). RESTRICT, e nao PROTECT, para
    # que apagar a Store (que cascateia categorias e produtos) funcione.
    category = models.ForeignKey(Category, on_delete=models.RESTRICT, related_name="products")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    price_cents = models.IntegerField()
    available = models.BooleanField(default=True)
    image_url = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "catalog_product"
        indexes = [
            models.Index(fields=["store"], name="ix_product_store"),
            models.Index(fields=["category"], name="ix_product_category"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price_cents__gte=0), name="ck_product_price_gte_0"
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.category_id and self.store_id and self.category.store_id != self.store_id:
            raise ValidationError({"category": _STORE_MISMATCH})


class Pizza(UUIDPrimaryKeyModel, TimestampedModel):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="pizzas")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    sort_order = models.IntegerField(default=0)
    available = models.BooleanField(default=True)
    image_url = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "catalog_pizza"
        indexes = [models.Index(fields=["store", "sort_order"], name="ix_pizza_store_sort")]

    def __str__(self) -> str:
        return self.name


class PizzaSize(UUIDPrimaryKeyModel, TimestampedModel):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="pizza_sizes")
    pizza = models.ForeignKey(Pizza, on_delete=models.CASCADE, related_name="sizes")
    name = models.CharField(max_length=60)
    slices = models.PositiveSmallIntegerField(null=True, blank=True)
    available_flavor_quantities = ArrayField(
        models.PositiveSmallIntegerField(), default=default_flavor_quantities, blank=False
    )
    price_cents = models.IntegerField()
    available = models.BooleanField(default=True)

    class Meta:
        db_table = "catalog_pizza_size"
        indexes = [models.Index(fields=["pizza"], name="ix_pizza_size_pizza")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price_cents__gte=0), name="ck_pizza_size_price_gte_0"
            ),
            # Array nao vazio e todos os elementos em 1..10 (`<@` = contido em).
            models.CheckConstraint(
                condition=models.Q(available_flavor_quantities__len__gte=1)
                & models.Q(available_flavor_quantities__contained_by=list(range(1, 11))),
                name="ck_pizza_size_flavor_qty_1_10",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.pizza_id and self.store_id and self.pizza.store_id != self.store_id:
            raise ValidationError({"pizza": _STORE_MISMATCH})


class PizzaFlavor(UUIDPrimaryKeyModel, TimestampedModel):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="pizza_flavors")
    pizza = models.ForeignKey(Pizza, on_delete=models.CASCADE, related_name="flavors")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    available = models.BooleanField(default=True)
    image_url = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "catalog_pizza_flavor"
        indexes = [models.Index(fields=["pizza"], name="ix_pizza_flavor_pizza")]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.pizza_id and self.store_id and self.pizza.store_id != self.store_id:
            raise ValidationError({"pizza": _STORE_MISMATCH})


class PizzaFlavorPrice(models.Model):
    """Preco do sabor por tamanho (substitui `pricesBySizeId`)."""

    flavor = models.ForeignKey(PizzaFlavor, on_delete=models.CASCADE, related_name="prices")
    size = models.ForeignKey(PizzaSize, on_delete=models.CASCADE, related_name="flavor_prices")
    price_cents = models.IntegerField()

    class Meta:
        db_table = "catalog_pizza_flavor_price"
        constraints = [
            models.UniqueConstraint(fields=["flavor", "size"], name="uq_flavor_price_flavor_size"),
            models.CheckConstraint(
                condition=models.Q(price_cents__gte=0), name="ck_flavor_price_gte_0"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.flavor_id}/{self.size_id}={self.price_cents}"

    def clean(self) -> None:
        super().clean()
        if self.flavor_id and self.size_id and self.flavor.pizza_id != self.size.pizza_id:
            raise ValidationError("Sabor e tamanho devem pertencer a mesma pizza.")


class Complement(UUIDPrimaryKeyModel, TimestampedModel):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="complements")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    required = models.BooleanField(default=False)
    available = models.BooleanField(default=True)
    min_quantity = models.PositiveSmallIntegerField(null=True, blank=True)
    max_quantity = models.PositiveSmallIntegerField(null=True, blank=True)
    is_global = models.BooleanField(default=False)
    # Vinculos N:N: as tabelas de juncao automaticas ja tem UNIQUE do par e indice nos dois lados.
    # Mesma loja entre complemento e alvo e validada nos services (M2M nao passa por clean()).
    products = models.ManyToManyField(
        Product,
        blank=True,
        related_name="complements",
        db_table="catalog_complement_products",
    )
    categories = models.ManyToManyField(
        Category,
        blank=True,
        related_name="complements",
        db_table="catalog_complement_categories",
    )
    pizzas = models.ManyToManyField(
        Pizza,
        blank=True,
        related_name="complements",
        db_table="catalog_complement_pizzas",
    )

    class Meta:
        db_table = "catalog_complement"
        indexes = [models.Index(fields=["store"], name="ix_complement_store")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(min_quantity__isnull=True) | models.Q(min_quantity__gte=0),
                name="ck_complement_min_gte_0",
            ),
            models.CheckConstraint(
                condition=models.Q(max_quantity__isnull=True) | models.Q(max_quantity__gte=0),
                name="ck_complement_max_gte_0",
            ),
            models.CheckConstraint(
                condition=models.Q(min_quantity__isnull=True)
                | models.Q(max_quantity__isnull=True)
                | models.Q(min_quantity__lte=models.F("max_quantity")),
                name="ck_complement_min_lte_max",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class ComplementOption(UUIDPrimaryKeyModel, NameKeyModel):
    complement = models.ForeignKey(Complement, on_delete=models.CASCADE, related_name="options")
    price_cents = models.IntegerField(default=0)
    available = models.BooleanField(default=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "catalog_complement_option"
        constraints = [
            # Nome vazio (name_key == "") pode repetir; o service rejeita onde fizer sentido.
            models.UniqueConstraint(
                fields=["complement", "name_key"],
                condition=~models.Q(name_key=""),
                name="uq_complement_option_name",
            ),
            name_key_not_blank_constraint("ck_complement_option_name_key"),
            models.CheckConstraint(
                condition=models.Q(price_cents__gte=0), name="ck_complement_option_price_gte_0"
            ),
        ]

    def __str__(self) -> str:
        return self.name
