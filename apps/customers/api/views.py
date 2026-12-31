from __future__ import annotations

from uuid import UUID

from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, BaseThrottle

from apps.core.throttles import FailFastThrottleMixin
from apps.customers import selectors
from apps.customers.services import customers as service
from apps.customers.services.phone import try_normalize_phone
from apps.stores.api.views import PublicView
from apps.stores.models import Store

from .serializers import (
    AddressInputSerializer,
    AddressSerializer,
    CustomerCreateInputSerializer,
    CustomerLookupInputSerializer,
    CustomerSerializer,
    CustomerUpdateInputSerializer,
)
from .throttles import CustomerLookupIpThrottle, CustomerLookupPhoneThrottle, CustomerWriteThrottle


def _store(store_id: UUID) -> Store:
    return get_object_or_404(Store.objects.only("pk"), pk=store_id)


class CustomerLookupView(FailFastThrottleMixin, PublicView):
    throttle_classes = [CustomerLookupIpThrottle, CustomerLookupPhoneThrottle]

    @extend_schema(
        operation_id="public_customer_lookup",
        description=(
            "Procura o cliente da loja pelo telefone (POST para o número não ir em URL/logs). "
            "Telefone incompleto ou inválido não é erro: data null. Resposta mínima."
        ),
        request=CustomerLookupInputSerializer,
        responses=CustomerSerializer(allow_null=True),
    )
    def post(self, request: Request, store_id: UUID) -> Response:
        store = _store(store_id)
        serializer = CustomerLookupInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone = try_normalize_phone(serializer.validated_data["phone_number"])
        customer = None if phone is None else selectors.find_customer_by_phone(store.pk, phone)
        return Response(None if customer is None else CustomerSerializer(customer).data)


class CustomerCreateView(FailFastThrottleMixin, PublicView):
    # O telefone novo conta na mesma cota do lookup: 201/200 nao viram oraculo de enumeracao.
    throttle_classes = [CustomerWriteThrottle, CustomerLookupPhoneThrottle]

    @extend_schema(
        operation_id="public_customer_create",
        description=(
            "Cria o cliente da loja (cliente é por loja; UNIQUE loja + telefone). Se o telefone "
            "já existe na loja, devolve o cliente existente com 200 (find-or-create atômico; o "
            "nome existente não é alterado)."
        ),
        request=CustomerCreateInputSerializer,
        responses={
            201: CustomerSerializer,
            200: OpenApiResponse(CustomerSerializer, description="Cliente já existia."),
        },
    )
    def post(self, request: Request, store_id: UUID) -> Response:
        store = _store(store_id)
        serializer = CustomerCreateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        customer, created = service.get_or_create_customer(
            store, data["phone_number"], data["name"]
        )
        code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return Response(CustomerSerializer(customer).data, status=code)


class CustomerDetailView(FailFastThrottleMixin, PublicView):
    # Telefone novo (loja + telefone) na cota do lookup: 409 nao enumera telefones.
    throttle_classes = [CustomerWriteThrottle, CustomerLookupPhoneThrottle]

    @extend_schema(
        operation_id="public_customer_update",
        description=(
            "Atualiza nome e/ou telefone (nome em branco é ignorado). Cliente de outra loja: "
            "404. Telefone já usado por outro cliente da loja: 409 CUSTOMER_PHONE_IN_USE."
        ),
        request=CustomerUpdateInputSerializer,
        responses=CustomerSerializer,
    )
    def patch(self, request: Request, store_id: UUID, customer_id: UUID) -> Response:
        customer = selectors.get_store_customer(store_id, customer_id)
        serializer = CustomerUpdateInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        service.update_customer(customer, serializer.validated_data)
        return Response(CustomerSerializer(customer).data)


class AddressListCreateView(PublicView):
    def get_throttles(self) -> list[BaseThrottle]:
        # Leitura: cota anonima geral; escrita: customer_write.
        if self.request.method == "POST":
            return [CustomerWriteThrottle()]
        return [AnonRateThrottle()]

    @extend_schema(
        operation_id="public_address_list",
        description="Endereços do cliente (da loja da URL), do mais antigo ao mais novo.",
        responses=AddressSerializer(many=True),
    )
    def get(self, request: Request, store_id: UUID, customer_id: UUID) -> Response:
        customer = selectors.get_store_customer(store_id, customer_id)
        return Response(AddressSerializer(selectors.customer_addresses(customer), many=True).data)

    @extend_schema(
        operation_id="public_address_create",
        description=(
            "Cria o endereço do cliente. street, number, district e city são obrigatórios; "
            "campos fora da lista são ignorados."
        ),
        request=AddressInputSerializer,
        responses={201: AddressSerializer},
    )
    def post(self, request: Request, store_id: UUID, customer_id: UUID) -> Response:
        customer = selectors.get_store_customer(store_id, customer_id)
        serializer = AddressInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        address = service.create_address(customer, serializer.validated_data)
        return Response(AddressSerializer(address).data, status=status.HTTP_201_CREATED)


class AddressDetailView(PublicView):
    throttle_classes = [CustomerWriteThrottle]

    @extend_schema(
        operation_id="public_address_update",
        description=(
            "Atualiza o endereço (só os campos enviados; opcional em branco limpa). Endereço de "
            "outro cliente: 404. Corpo sem campo válido: 400."
        ),
        request=AddressInputSerializer,
        responses=AddressSerializer,
    )
    def patch(
        self, request: Request, store_id: UUID, customer_id: UUID, address_id: UUID
    ) -> Response:
        customer = selectors.get_store_customer(store_id, customer_id)
        address = selectors.get_customer_address(customer, address_id)
        serializer = AddressInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        service.update_address(address, serializer.validated_data)
        return Response(AddressSerializer(address).data)

    @extend_schema(
        operation_id="public_address_delete",
        description="Remove o endereço do cliente (pedidos antigos mantêm o snapshot); true.",
        responses={200: OpenApiTypes.BOOL},
    )
    def delete(
        self, request: Request, store_id: UUID, customer_id: UUID, address_id: UUID
    ) -> Response:
        customer = selectors.get_store_customer(store_id, customer_id)
        service.delete_address(selectors.get_customer_address(customer, address_id))
        return Response(True)
