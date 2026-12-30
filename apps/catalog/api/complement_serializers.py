from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.catalog.models import Complement, ComplementOption

MAX_LINKS = 200


class ComplementOptionSerializer(serializers.ModelSerializer[ComplementOption]):
    price = serializers.IntegerField(source="price_cents", help_text="Preço em centavos.")

    class Meta:
        model = ComplementOption
        fields = ["id", "name", "price", "available"]
        read_only_fields = fields


def _ids(related: Any) -> list[str]:
    # `.all()` usa o prefetch (sem query extra).
    return sorted(str(obj.pk) for obj in related.all())


class ComplementSerializer(serializers.ModelSerializer[Complement]):
    options = ComplementOptionSerializer(many=True, read_only=True)
    linked_category_ids = serializers.SerializerMethodField()
    linked_product_ids = serializers.SerializerMethodField()
    linked_pizza_ids = serializers.SerializerMethodField()

    class Meta:
        model = Complement
        fields = [
            "id",
            "name",
            "description",
            "required",
            "available",
            "min_quantity",
            "max_quantity",
            "options",
            "is_global",
            "linked_category_ids",
            "linked_product_ids",
            "linked_pizza_ids",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.ListField(child=serializers.UUIDField()))
    def get_linked_category_ids(self, obj: Complement) -> list[str]:
        return _ids(obj.categories)

    @extend_schema_field(serializers.ListField(child=serializers.UUIDField()))
    def get_linked_product_ids(self, obj: Complement) -> list[str]:
        return _ids(obj.products)

    @extend_schema_field(serializers.ListField(child=serializers.UUIDField()))
    def get_linked_pizza_ids(self, obj: Complement) -> list[str]:
        return _ids(obj.pizzas)


class ComplementOptionInputSerializer(serializers.Serializer[Any]):
    """So documentacao do OpenAPI; a validacao real de `options` e do service."""

    id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=120, allow_blank=True)
    price = serializers.IntegerField(required=False, min_value=0, help_text="Centavos.")
    available = serializers.BooleanField(required=False)


def _link_field() -> serializers.ListField:
    return serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=MAX_LINKS
    )


class StrictCharField(serializers.CharField):
    """CharField que nao aceita numero/bool (o DRF converte 5 em "5" por padrao)."""

    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class ComplementInputSerializer(serializers.Serializer[Any]):
    """Whitelist de escrita; campos desconhecidos sao ignorados."""

    name = StrictCharField(max_length=120)
    description = StrictCharField(max_length=2000, allow_blank=True, required=False)
    required = serializers.BooleanField(required=False)  # type: ignore[assignment]
    available = serializers.BooleanField(required=False)
    min_quantity = serializers.IntegerField(
        min_value=0, max_value=999, allow_null=True, required=False
    )
    max_quantity = serializers.IntegerField(
        min_value=0, max_value=999, allow_null=True, required=False
    )
    options = serializers.JSONField(required=False, allow_null=True)
    is_global = serializers.BooleanField(required=False)
    linked_category_ids = _link_field()
    linked_product_ids = _link_field()
    linked_pizza_ids = _link_field()


class ComplementWriteDocSerializer(ComplementInputSerializer):
    """Mesmo contrato, com `options` tipado, so para o schema."""

    options = ComplementOptionInputSerializer(many=True, required=False)  # type: ignore[assignment]
