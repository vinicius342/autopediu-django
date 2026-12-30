"""Campos de serializer estritos: sem coercao de tipo (o DRF converte 5 em "5", "true" em True)."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from .text import has_unstorable_chars


class StrictIntegerField(serializers.IntegerField):
    """So inteiro JSON: "10", 10.0 e true sao rejeitados."""

    def to_internal_value(self, data: Any) -> int:
        if isinstance(data, bool) or not isinstance(data, int):
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictFloatField(serializers.FloatField):
    """So numero JSON (int ou float): "1.5" e true sao rejeitados."""

    def to_internal_value(self, data: Any) -> float:
        if isinstance(data, bool) or not isinstance(data, int | float):
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictCharField(serializers.CharField):
    """So string JSON: numero e bool sao rejeitados, assim como NUL e surrogate solto (que o
    Postgres nao grava)."""

    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str) or has_unstorable_chars(data):
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictEmailField(serializers.EmailField):
    """So string JSON (sem NUL/surrogate) e e-mail valido; aparado, sem alterar a caixa."""

    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str) or has_unstorable_chars(data):
            self.fail("invalid")
        return super().to_internal_value(data)


class StrictBooleanField(serializers.BooleanField):
    """So true/false JSON: "true", 1 e "yes" sao rejeitados."""

    def to_internal_value(self, data: Any) -> bool:
        if not isinstance(data, bool):
            self.fail("invalid")
        return data


class RejectEmptyPatchMixin:
    """PATCH: so os campos presentes; corpo sem nenhum campo valido -> 400."""

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if self.partial and not attrs:  # type: ignore[attr-defined]
            raise serializers.ValidationError("Nenhum campo válido para atualizar.")
        return attrs
