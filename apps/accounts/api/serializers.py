from __future__ import annotations

import re
from typing import Any

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.core.fields import StrictCharField, StrictEmailField
from apps.stores.api.serializers import StoreProfileSerializer

PASSWORD_MAX_LENGTH = 128  # limita o custo do hash (Argon2) em entrada hostil
MIN_PHONE_DIGITS = 10
PHONE_RE = re.compile(r"[0-9 ()+\-.]{10,30}")


def _password_field() -> StrictCharField:
    return StrictCharField(max_length=PASSWORD_MAX_LENGTH, trim_whitespace=False, write_only=True)


def _check_password_strength(password: str, *, email: str | None = None) -> None:
    user = get_user_model()(email=email or "")
    try:
        validate_password(password, user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages)) from exc


class RegisterInputSerializer(serializers.Serializer[Any]):
    email = StrictEmailField(max_length=254)
    password = _password_field()
    restaurant_name = StrictCharField(max_length=120)
    phone = StrictCharField(max_length=30)

    def validate_phone(self, value: str) -> str:
        if not PHONE_RE.fullmatch(value) or sum(c.isdigit() for c in value) < MIN_PHONE_DIGITS:
            raise serializers.ValidationError("Informe um telefone válido com DDD.")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        try:
            _check_password_strength(attrs["password"], email=attrs["email"])
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"password": exc.detail}) from exc
        return attrs


class LoginInputSerializer(serializers.Serializer[Any]):
    email = StrictEmailField(max_length=254)
    password = _password_field()


class RefreshInputSerializer(serializers.Serializer[Any]):
    refresh = StrictCharField(max_length=2048, write_only=True)


class PasswordResetRequestSerializer(serializers.Serializer[Any]):
    email = StrictEmailField(max_length=254)


class PasswordResetConfirmSerializer(serializers.Serializer[Any]):
    uid = StrictCharField(max_length=100)
    token = StrictCharField(max_length=100)
    new_password = _password_field()


class PasswordChangeSerializer(serializers.Serializer[Any]):
    current_password = _password_field()
    new_password = _password_field()

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        user = self.context["request"].user
        if attrs["new_password"] == attrs["current_password"]:
            raise serializers.ValidationError(
                {"new_password": ["A nova senha deve ser diferente da atual."]}
            )
        try:
            _check_password_strength(attrs["new_password"], email=user.email)
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"new_password": exc.detail}) from exc
        return attrs


# --- Saida -----------------------------------------------------------------------------------


class UserSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField(read_only=True)
    email = serializers.EmailField(read_only=True)


class TokenPairSerializer(serializers.Serializer[Any]):
    access = serializers.CharField(read_only=True)
    refresh = serializers.CharField(read_only=True)


class RegisterResponseSerializer(TokenPairSerializer):
    user = UserSerializer(read_only=True)
    store = StoreProfileSerializer(read_only=True)


class MeSerializer(serializers.Serializer[Any]):
    user = UserSerializer(read_only=True)
    store = StoreProfileSerializer(read_only=True, allow_null=True)
