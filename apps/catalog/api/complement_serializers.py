from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.catalog.models import Complement, ComplementOption
from apps.core.fields import (
    RejectEmptyPatchMixin,
    StrictBooleanField,
    StrictCharField,
    StrictIntegerField,
)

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


class PublicComplementSerializer(ComplementSerializer):
    """Complemento no cardapio publico: sem datas de controle."""

    class Meta(ComplementSerializer.Meta):
        fields = [
            f for f in ComplementSerializer.Meta.fields if f not in ("created_at", "updated_at")
        ]
        read_only_fields = fields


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


class ComplementInputSerializer(RejectEmptyPatchMixin, serializers.Serializer[Any]):
    """Whitelist de escrita; campos desconhecidos sao ignorados."""

    name = StrictCharField(max_length=120)
    description = StrictCharField(max_length=2000, allow_blank=True, required=False)
    required = StrictBooleanField(required=False)  # type: ignore[assignment]
    available = StrictBooleanField(required=False)
    min_quantity = StrictIntegerField(min_value=0, max_value=999, allow_null=True, required=False)
    max_quantity = StrictIntegerField(min_value=0, max_value=999, allow_null=True, required=False)
    options = serializers.JSONField(required=False, allow_null=True)
    is_global = StrictBooleanField(required=False)
    linked_category_ids = _link_field()
    linked_product_ids = _link_field()
    linked_pizza_ids = _link_field()


class ComplementWriteDocSerializer(ComplementInputSerializer):
    """Mesmo contrato, com `options` tipado, so para o schema."""

    options = ComplementOptionInputSerializer(many=True, required=False)  # type: ignore[assignment]
