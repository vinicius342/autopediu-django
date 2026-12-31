from __future__ import annotations

from typing import Any
from uuid import UUID

from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from apps.core.mixins import StoreScopedMixin
from apps.stores import selectors
from apps.stores.models import Store
from apps.stores.services import delivery_area, profile
from apps.stores.services import settings as settings_service

from .serializers import (
    DeliveryAreaInputSerializer,
    DeliveryAreaSerializer,
    OpeningHoursInputSerializer,
    PublicStoreSerializer,
    PublicStoreSettingsSerializer,
    ScheduledPausesInputSerializer,
    StoreProfileInputSerializer,
    StoreProfileSerializer,
    StoreSettingsInputSerializer,
    StoreSettingsSerializer,
)

# --- Rotas autenticadas (dono da loja) -------------------------------------------------------


class StoreProfileView(StoreScopedMixin, APIView):
    @extend_schema(
        operation_id="store_profile_retrieve",
        description="Perfil da loja do usuário autenticado (billingBlocked é calculado).",
        responses=StoreProfileSerializer,
    )
    def get(self, request: Request) -> Response:
        return Response(StoreProfileSerializer(selectors.get_store_profile(self.store)).data)

    @extend_schema(
        operation_id="store_profile_update",
        description=(
            "Atualiza o perfil. publicSlug, billingBlocked e datas nunca vêm do cliente; "
            "closedForToday ausente mantém, null limpa."
        ),
        request=StoreProfileInputSerializer,
        responses=StoreProfileSerializer,
    )
    def put(self, request: Request) -> Response:
        serializer = StoreProfileInputSerializer(data=request.data, context={"store": self.store})
        serializer.is_valid(raise_exception=True)
        profile.update_store_profile(self.store, serializer.validated_data)
        return Response(StoreProfileSerializer(selectors.get_store_profile(self.store)).data)


class OpeningHoursView(StoreScopedMixin, APIView):
    @extend_schema(
        operation_id="store_opening_hours_replace",
        description="Substituição total dos horários de funcionamento (dayOfWeek 0-6, HH:MM).",
        request=OpeningHoursInputSerializer,
        responses=StoreProfileSerializer,
    )
    def put(self, request: Request) -> Response:
        serializer = OpeningHoursInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile.replace_opening_hours(self.store, serializer.validated_data["opening_hours"])
        return Response(StoreProfileSerializer(selectors.get_store_profile(self.store)).data)


class ScheduledPausesView(StoreScopedMixin, APIView):
    @extend_schema(
        operation_id="store_scheduled_pauses_replace",
        description="Substituição total das pausas agendadas; início depois do fim retorna 400.",
        request=ScheduledPausesInputSerializer,
        responses=StoreProfileSerializer,
    )
    def put(self, request: Request) -> Response:
        serializer = ScheduledPausesInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile.replace_scheduled_pauses(self.store, serializer.validated_data["scheduled_pauses"])
        return Response(StoreProfileSerializer(selectors.get_store_profile(self.store)).data)


class StoreSettingsView(StoreScopedMixin, APIView):
    @extend_schema(
        operation_id="store_settings_retrieve",
        description=(
            "Configurações da loja (som, impressora e formas de pagamento); "
            "sem registro, devolve os padrões."
        ),
        responses=StoreSettingsSerializer,
    )
    def get(self, request: Request) -> Response:
        return Response(StoreSettingsSerializer(selectors.get_store_settings(self.store)).data)

    @extend_schema(
        operation_id="store_settings_update",
        description="Substitui as configurações; campos ausentes recebem o padrão.",
        request=StoreSettingsInputSerializer,
        responses=StoreSettingsSerializer,
    )
    def put(self, request: Request) -> Response:
        serializer = StoreSettingsInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        saved = settings_service.upsert_store_settings(self.store, serializer.validated_data)
        return Response(StoreSettingsSerializer(saved).data)


class DeliveryAreaView(StoreScopedMixin, APIView):
    @extend_schema(
        operation_id="store_delivery_area_retrieve",
        description="Área de entrega da loja (cidades e bairros).",
        responses=DeliveryAreaSerializer,
    )
    def get(self, request: Request) -> Response:
        cities = selectors.delivery_cities(self.store)
        return Response(DeliveryAreaSerializer({"delivery_cities": cities}).data)

    @extend_schema(
        operation_id="store_delivery_area_update",
        description="Substituição total da área de entrega, em transação.",
        request=DeliveryAreaInputSerializer,
        responses=DeliveryAreaSerializer,
    )
    def put(self, request: Request) -> Response:
        serializer = DeliveryAreaInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        delivery_area.replace_delivery_area(
            self.store, serializer.validated_data["delivery_cities"]
        )
        cities = selectors.delivery_cities(self.store)
        return Response(DeliveryAreaSerializer({"delivery_cities": cities}).data)


# --- Rotas publicas (a loja vem da URL; token, se vier, e ignorado) --------------------------


class PublicView(APIView):
    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    throttle_classes: list[Any] = [AnonRateThrottle]


class PublicStoreBySlugView(PublicView):
    @extend_schema(
        operation_id="public_store_by_slug",
        description="Perfil público da loja pelo slug (sem dados do dono).",
        responses=PublicStoreSerializer,
    )
    def get(self, request: Request, slug: str) -> Response:
        store = get_object_or_404(selectors.store_profile_queryset(), public_slug=slug)
        return Response(PublicStoreSerializer(store).data)


class PublicStoreSettingsView(PublicView):
    @extend_schema(
        operation_id="public_store_settings",
        description="Formas de pagamento da loja (somente paymentMethods).",
        responses=PublicStoreSettingsSerializer,
    )
    def get(self, request: Request, store_id: UUID) -> Response:
        store = get_object_or_404(Store, pk=store_id)
        return Response(PublicStoreSettingsSerializer(selectors.get_store_settings(store)).data)


class PublicDeliveryAreaView(PublicView):
    @extend_schema(
        operation_id="public_store_delivery_area",
        description="Área de entrega pública da loja.",
        responses=DeliveryAreaSerializer,
    )
    def get(self, request: Request, store_id: UUID) -> Response:
        store = get_object_or_404(Store, pk=store_id)
        cities = selectors.delivery_cities(store)
        return Response(DeliveryAreaSerializer({"delivery_cities": cities}).data)
