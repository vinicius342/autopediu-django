from __future__ import annotations

from typing import Any

from rest_framework import serializers

from apps.core.fields import RejectEmptyPatchMixin, StrictCharField
from apps.customers.models import Address, Customer
from apps.customers.services.phone import PHONE_ERROR, normalize_phone


class PhoneField(StrictCharField):
    """Telefone com mascara aceita; vira so digitos (10 a 13)."""

    def to_internal_value(self, data: Any) -> str:
        value = super().to_internal_value(data)
        try:
            return normalize_phone(value)
        except ValueError:
            raise serializers.ValidationError(PHONE_ERROR) from None


class CustomerLookupInputSerializer(serializers.Serializer[Any]):
    # Sem validar o formato aqui: telefone incompleto = "nao encontrado" (data null), nao erro.
    phone_number = StrictCharField(trim_whitespace=False)


class CustomerCreateInputSerializer(serializers.Serializer[Any]):
    name = StrictCharField(max_length=120, required=False, allow_blank=True, allow_null=True)
    phone_number = PhoneField()

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs["name"] = attrs.get("name") or None
        return attrs


class CustomerUpdateInputSerializer(RejectEmptyPatchMixin, serializers.Serializer[Any]):
    """PATCH: nome em branco/null e ignorado (como o legado); so troca o que veio valido."""

    name = StrictCharField(max_length=120, required=False, allow_blank=True, allow_null=True)
    phone_number = PhoneField(required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if "name" in attrs and not attrs["name"]:
            del attrs["name"]
        return super().validate(attrs)


class CustomerSerializer(serializers.ModelSerializer[Customer]):
    """Resposta minima (id, nome, telefone): o lookup e publico (risco aceito, ver README)."""

    class Meta:
        model = Customer
        fields = ["id", "name", "phone_number"]


class AddressInputSerializer(RejectEmptyPatchMixin, serializers.Serializer[Any]):
    """Criacao: street/number/district/city obrigatorios e nao vazios; opcionais podem ficar
    em branco. PATCH: so os campos enviados (opcional em branco limpa o valor)."""

    street = StrictCharField(max_length=150)
    number = StrictCharField(max_length=20)
    district = StrictCharField(max_length=100)
    city = StrictCharField(max_length=100)
    postal_code = StrictCharField(max_length=20, required=False, allow_blank=True)
    complement = StrictCharField(max_length=100, required=False, allow_blank=True)
    reference_point = StrictCharField(max_length=150, required=False, allow_blank=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)
        if not self.partial:
            for key in ("postal_code", "complement", "reference_point"):
                attrs.setdefault(key, "")
        return attrs


class AddressSerializer(serializers.ModelSerializer[Address]):
    class Meta:
        model = Address
        fields = [
            "id",
            "customer_id",
            "street",
            "number",
            "complement",
            "district",
            "reference_point",
            "city",
            "postal_code",
        ]
