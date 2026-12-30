from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from django.core.validators import URLValidator
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.catalog.models import Category, Pizza, PizzaFlavor, PizzaSize, Product

MAX_PRICE_CENTS = 100_000_000  # R$ 1.000.000,00: folga enorme e longe do limite do int4
MAX_SORT_ORDER = 1_000_000
MAX_PRICES_PER_FLAVOR = 100
MAX_TIME_RANGES = 24
DAYS = ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# So http/https: nada de javascript:, data:, file:, ftp:. Upload de imagem e etapa posterior.
_URL = URLValidator(schemes=["http", "https"])


# --- Campos estritos (sem coercao: "10", 10.0 e true NAO viram numero) -------------------------


class StrictIntegerField(serializers.IntegerField):
    def to_internal_value(self, data: Any) -> int:
        if isinstance(data, bool) or not isinstance(data, int):
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictCharField(serializers.CharField):
    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictBooleanField(serializers.BooleanField):
    def to_internal_value(self, data: Any) -> bool:
        if not isinstance(data, bool):
            self.fail("invalid")
        return data


class PriceField(StrictIntegerField):
    default_error_messages = {"invalid": "Informe o valor em centavos (número inteiro)."}

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(min_value=0, max_value=MAX_PRICE_CENTS, **kwargs)


class OrderField(StrictIntegerField):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(min_value=0, max_value=MAX_SORT_ORDER, **kwargs)


class ImageUrlField(StrictCharField):
    default_error_messages = {"invalid_url": "Informe uma URL http(s) válida."}

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(max_length=500, allow_blank=True, **kwargs)

    def to_internal_value(self, data: Any) -> str:
        value = super().to_internal_value(data)
        if value:
            try:
                _URL(value)
            except Exception:
                self.fail("invalid_url")
        return value


def _name(max_length: int = 120) -> serializers.CharField:
    return StrictCharField(max_length=max_length)


def _description() -> serializers.CharField:
    return StrictCharField(max_length=2000, required=False, allow_blank=True)


def _reject_empty(attrs: dict[str, Any]) -> dict[str, Any]:
    if not attrs:
        raise serializers.ValidationError("Nenhum campo válido para atualizar.")
    return attrs


class _PatchMixin:
    """PATCH: so os campos presentes; corpo sem nenhum campo valido -> 400."""

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if self.partial:  # type: ignore[attr-defined]
            _reject_empty(attrs)
        return attrs


# --- Categoria -------------------------------------------------------------------------------


class TimeRangeSerializer(serializers.Serializer[Any]):
    start = serializers.RegexField(HHMM, error_messages={"invalid": "Use o formato HH:MM."})
    end = serializers.RegexField(HHMM, error_messages={"invalid": "Use o formato HH:MM."})


class DayAvailabilitySerializer(serializers.Serializer[Any]):
    day = serializers.ChoiceField(choices=DAYS)
    enabled = StrictBooleanField()
    time_ranges = TimeRangeSerializer(  # type: ignore[call-arg]
        many=True, required=False, max_length=MAX_TIME_RANGES
    )


class CategoryInputSerializer(_PatchMixin, serializers.Serializer[Any]):
    name = _name()
    description = _description()
    order = OrderField(source="sort_order", required=False)
    available = StrictBooleanField(required=False)
    # ListField (e nao `many=True`): `allow_null` do many tambem vazaria para cada item.
    available_days = serializers.ListField(
        child=DayAvailabilitySerializer(),
        required=False,
        allow_null=True,
        allow_empty=True,
        max_length=len(DAYS),
    )

    def validate_available_days(self, value: list[Any] | None) -> list[dict[str, Any]] | None:
        if value is None:
            return None
        days = [d["day"] for d in value]
        if len(set(days)) != len(days):
            raise serializers.ValidationError("Dias repetidos.")
        # Formato persistido (e lido por stores.availability): [{day, enabled, timeRanges}]
        return [
            {
                "day": d["day"],
                "enabled": d["enabled"],
                "timeRanges": [
                    {"start": r["start"], "end": r["end"]} for r in d.get("time_ranges", [])
                ],
            }
            for d in value
        ]


class CategorySerializer(serializers.ModelSerializer[Category]):
    order = serializers.IntegerField(source="sort_order", read_only=True)
    available_days = serializers.JSONField(read_only=True)

    class Meta:
        model = Category
        fields = ["id", "name", "description", "order", "available", "available_days"]


class OwnerCategorySerializer(CategorySerializer):
    class Meta(CategorySerializer.Meta):
        fields = [*CategorySerializer.Meta.fields, "created_at", "updated_at"]


# --- Produto ---------------------------------------------------------------------------------


class ProductInputSerializer(_PatchMixin, serializers.Serializer[Any]):
    name = _name()
    description = _description()
    price = PriceField(source="price_cents")
    category_id = serializers.UUIDField()
    available = StrictBooleanField(required=False)
    image_url = ImageUrlField(required=False)


class ProductSerializer(serializers.ModelSerializer[Product]):
    price = serializers.IntegerField(source="price_cents", read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "description",
            "price",
            "available",
            "image_url",
            "category_id",
        ]


class OwnerProductSerializer(ProductSerializer):
    class Meta(ProductSerializer.Meta):
        fields = [*ProductSerializer.Meta.fields, "created_at", "updated_at"]


# --- Pizza -----------------------------------------------------------------------------------


class PizzaInputSerializer(_PatchMixin, serializers.Serializer[Any]):
    name = _name()
    description = _description()
    order = OrderField(source="sort_order", required=False)
    available = StrictBooleanField(required=False)
    image_url = ImageUrlField(required=False)


class PizzaSerializer(serializers.ModelSerializer[Pizza]):
    order = serializers.IntegerField(source="sort_order", read_only=True)

    class Meta:
        model = Pizza
        fields = ["id", "name", "description", "order", "available", "image_url"]


class OwnerPizzaSerializer(PizzaSerializer):
    class Meta(PizzaSerializer.Meta):
        fields = [*PizzaSerializer.Meta.fields, "created_at", "updated_at"]


# --- Tamanho ---------------------------------------------------------------------------------


class PizzaSizeInputSerializer(_PatchMixin, serializers.Serializer[Any]):
    name = _name(60)
    slices = StrictIntegerField(min_value=1, max_value=64, required=False, allow_null=True)
    available_flavor_quantities = serializers.ListField(
        child=StrictIntegerField(min_value=1, max_value=10),
        allow_empty=False,
        max_length=10,
        required=False,
    )
    price = PriceField(source="price_cents")
    available = StrictBooleanField(required=False)

    def validate_available_flavor_quantities(self, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Quantidades de sabores repetidas.")
        return sorted(value)


class PizzaSizeSerializer(serializers.ModelSerializer[PizzaSize]):
    price = serializers.IntegerField(source="price_cents", read_only=True)

    class Meta:
        model = PizzaSize
        fields = [
            "id",
            "pizza_id",
            "name",
            "slices",
            "available_flavor_quantities",
            "price",
            "available",
        ]


class OwnerPizzaSizeSerializer(PizzaSizeSerializer):
    class Meta(PizzaSizeSerializer.Meta):
        fields = [*PizzaSizeSerializer.Meta.fields, "created_at", "updated_at"]


# --- Sabor -----------------------------------------------------------------------------------


class PricesBySizeField(serializers.DictField):
    """`{sizeId: centavos}`; as chaves viram UUID (a posse do tamanho e checada no service)."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(child=PriceField(), allow_empty=True, **kwargs)

    def to_internal_value(self, data: Any) -> dict[UUID, int]:
        if not isinstance(data, dict):
            self.fail("not_a_dict", input_type=type(data).__name__)
        if len(data) > MAX_PRICES_PER_FLAVOR:
            raise serializers.ValidationError(f"Envie no máximo {MAX_PRICES_PER_FLAVOR} tamanhos.")
        parsed = super().to_internal_value(data)
        try:
            # O parser camelCase trata as CHAVES do dict como nomes de campo e insere "_" entre
            # letra e digito (`2f4ed37d-...` -> `2f4ed_37d-...`). UUID nunca tem "_": basta tirar.
            return {UUID(key.replace("_", "")): value for key, value in parsed.items()}
        except ValueError:
            raise serializers.ValidationError(
                "As chaves devem ser ids de tamanho válidos."
            ) from None


class PizzaFlavorInputSerializer(_PatchMixin, serializers.Serializer[Any]):
    name = _name()
    description = _description()
    available = StrictBooleanField(required=False)
    image_url = ImageUrlField(required=False)
    prices_by_size_id = PricesBySizeField(required=False)


class PizzaFlavorSerializer(serializers.ModelSerializer[PizzaFlavor]):
    prices_by_size_id = serializers.SerializerMethodField()

    class Meta:
        model = PizzaFlavor
        fields = [
            "id",
            "pizza_id",
            "name",
            "description",
            "available",
            "image_url",
            "prices_by_size_id",
        ]

    @extend_schema_field(serializers.DictField(child=serializers.IntegerField()))
    def get_prices_by_size_id(self, obj: PizzaFlavor) -> dict[str, int]:
        # `.all()` usa o prefetch de `pizza_flavor_queryset()`: sem query por sabor.
        return {str(p.size_id): p.price_cents for p in obj.prices.all()}


class OwnerPizzaFlavorSerializer(PizzaFlavorSerializer):
    class Meta(PizzaFlavorSerializer.Meta):
        fields = [*PizzaFlavorSerializer.Meta.fields, "created_at", "updated_at"]
