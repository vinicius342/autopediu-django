from __future__ import annotations

from typing import Any

from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.billing.selectors import is_store_blocked
from apps.core.fields import (
    StrictBooleanField,
    StrictCharField,
    StrictFloatField,
    StrictIntegerField,
)
from apps.core.text import normalize_key
from apps.media.services import image_url_error
from apps.stores.models import (
    DeliveryCity,
    DeliveryNeighborhood,
    OpeningHour,
    ScheduledPause,
    Store,
    StoreSettings,
)

TIME_FORMAT = "%H:%M"
MAX_OPENING_RANGES = 100
MAX_PAUSES = 200
MAX_CITIES = 200
MAX_NEIGHBORHOODS = 500
MAX_DELIVERY_MINUTES = 10_000
MAX_DELIVERY_FEE_CENTS = 10_000_000


def _hhmm(**kwargs: Any) -> serializers.TimeField:
    return serializers.TimeField(format=TIME_FORMAT, input_formats=[TIME_FORMAT], **kwargs)


# --- Perfil ----------------------------------------------------------------------------------


class OpeningHourSerializer(serializers.ModelSerializer[OpeningHour]):
    day_of_week = StrictIntegerField(min_value=0, max_value=6)
    start_time = _hhmm()
    end_time = _hhmm()

    class Meta:
        model = OpeningHour
        fields = ["day_of_week", "start_time", "end_time"]


class ScheduledPauseSerializer(serializers.ModelSerializer[ScheduledPause]):
    start_time = _hhmm()
    end_time = _hhmm()

    class Meta:
        model = ScheduledPause
        fields = ["start_date", "start_time", "end_date", "end_time"]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        # D20: inicio > fim e 400 no upsert (a leitura continua ignorando pausas invalidas).
        start = (attrs["start_date"], attrs["start_time"])
        end = (attrs["end_date"], attrs["end_time"])
        if start > end:
            raise serializers.ValidationError("O início da pausa deve ser anterior ao fim.")
        return attrs


def _limit(value: list[Any], maximum: int) -> None:
    if len(value) > maximum:
        raise serializers.ValidationError(f"Envie no máximo {maximum} itens.")


class OpeningHoursInputSerializer(serializers.Serializer[Any]):
    opening_hours = OpeningHourSerializer(many=True, allow_empty=True)

    def validate_opening_hours(self, value: list[Any]) -> list[Any]:
        _limit(value, MAX_OPENING_RANGES)
        return value


class ScheduledPausesInputSerializer(serializers.Serializer[Any]):
    scheduled_pauses = ScheduledPauseSerializer(many=True, allow_empty=True)

    def validate_scheduled_pauses(self, value: list[Any]) -> list[Any]:
        _limit(value, MAX_PAUSES)
        return value


class ClosedForTodaySerializer(serializers.Serializer[Any]):
    resume_at = serializers.DateTimeField()


class StoreProfileInputSerializer(serializers.Serializer[Any]):
    """Whitelist do PUT /store: `public_slug`, `billing_blocked`, datas etc. sao ignorados."""

    restaurant_name = StrictCharField(max_length=120)
    logo_url = serializers.URLField(max_length=500, required=False, allow_blank=True)
    description = StrictCharField(max_length=2000, required=False, allow_blank=True)
    phone = StrictCharField(max_length=30, required=False, allow_blank=True)
    address = StrictCharField(max_length=255, required=False, allow_blank=True)
    # ausente = mantem; null = limpa; {resumeAt} = fecha ate la (D11)
    closed_for_today = ClosedForTodaySerializer(required=False, allow_null=True)

    def validate_logo_url(self, value: str) -> str:
        # https e prefixo da loja; o logo atual (mesmo legado) pode ser reenviado sem mudar.
        store = self.context.get("store")
        if store is not None and value:
            error = image_url_error(store, value, store.logo_url)
            if error:
                raise serializers.ValidationError(error)
        return value


class StoreProfileSerializer(serializers.ModelSerializer[Store]):
    """Perfil completo (dono). `billing_blocked` e calculado na leitura (D6)."""

    opening_hours = OpeningHourSerializer(many=True, read_only=True)
    scheduled_pauses = ScheduledPauseSerializer(many=True, read_only=True)
    closed_for_today = serializers.SerializerMethodField()
    billing_blocked = serializers.SerializerMethodField()

    class Meta:
        model = Store
        fields = [
            "id",
            "public_slug",
            "restaurant_name",
            "logo_url",
            "description",
            "phone",
            "address",
            "opening_hours",
            "scheduled_pauses",
            "closed_for_today",
            "billing_blocked",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    @extend_schema_field(ClosedForTodaySerializer(allow_null=True))
    def get_closed_for_today(self, obj: Store) -> dict[str, Any] | None:
        if obj.closed_for_today_until is None:
            return None
        return {"resume_at": obj.closed_for_today_until}

    @extend_schema_field(serializers.BooleanField())
    def get_billing_blocked(self, obj: Store) -> bool:
        return is_store_blocked(obj, timezone.now())


class PublicStoreSerializer(StoreProfileSerializer):
    """Perfil publico: sem dono/e-mail e sem datas de controle."""

    class Meta(StoreProfileSerializer.Meta):
        fields = [
            f for f in StoreProfileSerializer.Meta.fields if f not in ("created_at", "updated_at")
        ]
        read_only_fields = fields


# --- Settings --------------------------------------------------------------------------------


class PaymentAdjustmentSerializer(serializers.Serializer[Any]):
    enabled = StrictBooleanField(required=False)
    type = serializers.ChoiceField(choices=["surcharge", "discount"], required=False)
    value_type = serializers.ChoiceField(choices=["percentage", "fixed"], required=False)
    value = StrictFloatField(required=False, min_value=0, max_value=1_000_000_000)


class SimpleMethodSerializer(serializers.Serializer[Any]):
    enabled = StrictBooleanField(required=False)


class CardMethodSerializer(SimpleMethodSerializer):
    adjustment = PaymentAdjustmentSerializer(required=False)


class PixDataSerializer(serializers.Serializer[Any]):
    name = StrictCharField(max_length=120, required=False, allow_blank=True)
    key_type = serializers.ChoiceField(
        choices=["cpf", "cnpj", "phone", "email", "random"], required=False
    )
    key = StrictCharField(max_length=140, required=False, allow_blank=True)


class PixMethodSerializer(SimpleMethodSerializer):
    pix_data = PixDataSerializer(required=False)


class PaymentMethodsSerializer(serializers.Serializer[Any]):
    cash = SimpleMethodSerializer(required=False)
    card = CardMethodSerializer(required=False)
    credit = CardMethodSerializer(required=False)
    debit = CardMethodSerializer(required=False)
    pix = PixMethodSerializer(required=False)


class StoreSettingsInputSerializer(serializers.Serializer[Any]):
    orders_sound_enabled = StrictBooleanField(required=False)
    orders_sound_id = serializers.ChoiceField(choices=StoreSettings.SoundId.choices, required=False)
    printer_paper_width = serializers.ChoiceField(
        choices=StoreSettings.PaperWidth.choices, required=False
    )
    printer_font_size = serializers.ChoiceField(
        choices=StoreSettings.FontSize.choices, required=False
    )
    printer_copies = StrictIntegerField(min_value=1, max_value=10, required=False)
    payment_methods = PaymentMethodsSerializer(required=False)


class StoreSettingsSerializer(serializers.ModelSerializer[StoreSettings]):
    payment_methods = PaymentMethodsSerializer(read_only=True)

    class Meta:
        model = StoreSettings
        fields = [
            "orders_sound_enabled",
            "orders_sound_id",
            "printer_paper_width",
            "printer_font_size",
            "printer_copies",
            "payment_methods",
        ]
        read_only_fields = fields


class PublicStoreSettingsSerializer(serializers.ModelSerializer[StoreSettings]):
    """SO `payment_methods` (com `pix_data`, que o cliente precisa). Nada de impressora/som."""

    payment_methods = PaymentMethodsSerializer(read_only=True)

    class Meta:
        model = StoreSettings
        fields = ["payment_methods"]
        read_only_fields = fields


# --- Area de entrega -------------------------------------------------------------------------


class DeliveryNeighborhoodSerializer(serializers.ModelSerializer[DeliveryNeighborhood]):
    name = StrictCharField(max_length=100)
    delivery_time_in_minutes = StrictIntegerField(
        source="delivery_time_minutes", min_value=0, max_value=MAX_DELIVERY_MINUTES
    )
    delivery_fee = StrictIntegerField(
        source="delivery_fee_cents", min_value=0, max_value=MAX_DELIVERY_FEE_CENTS
    )

    class Meta:
        model = DeliveryNeighborhood
        fields = ["name", "delivery_time_in_minutes", "delivery_fee"]


NAME_KEY_MAX = 100  # tamanho da coluna name_key (cidade e bairro)


def _reject_duplicate_names(names: list[str], what: str) -> None:
    """Compara pela MESMA chave que sera gravada (normalize_key truncado na coluna)."""
    seen: set[str] = set()
    for name in names:
        key = normalize_key(name, NAME_KEY_MAX)
        if key in seen:
            raise serializers.ValidationError(f'{what} repetido: "{name}".')
        seen.add(key)


class DeliveryCitySerializer(serializers.ModelSerializer[DeliveryCity]):
    city = StrictCharField(source="name", max_length=100)
    neighborhoods = DeliveryNeighborhoodSerializer(many=True, allow_empty=True)

    class Meta:
        model = DeliveryCity
        fields = ["city", "neighborhoods"]

    def validate_neighborhoods(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        _limit(value, MAX_NEIGHBORHOODS)
        _reject_duplicate_names([n["name"] for n in value], "Bairro")
        return value


class DeliveryAreaInputSerializer(serializers.Serializer[Any]):
    delivery_cities = DeliveryCitySerializer(
        many=True,
        allow_empty=True,
        error_messages={"not_a_list": "deliveryCities deve ser uma lista."},
    )

    def validate_delivery_cities(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        _limit(value, MAX_CITIES)
        _reject_duplicate_names([c["name"] for c in value], "Cidade")
        return value


class DeliveryAreaSerializer(serializers.Serializer[Any]):
    delivery_cities = DeliveryCitySerializer(many=True, read_only=True)
