"""Criacao do pedido publico (autoatendimento). Porte de `createOrder`/`buildSafeOrderFields`.

Ordem de avaliacao (a precedencia de erros e testada):
1. `clientRequestId` (formato) e idempotencia: reenvio devolve o pedido existente (201) mesmo que a
   loja tenha fechado ou o preco mudado; outro cliente -> 409; outro conteudo -> 409;
   pedido ja removido pela loja -> 409 ORDER_ALREADY_DELETED;
2. loja bloqueada (403 STORE_BLOCKED, vence fechada) e fechada/pausada (400 STORE_CLOSED);
3. forma de pagamento valida e aceita pela loja;
4. cliente da loja;
5. itens, endereco/frete e total (400 ORDER_INVALID, CATEGORY_UNAVAILABLE, 409 PRICE_CHANGED);
6. troco, telefone e gravacao.

Concorrencia: a `UNIQUE (loja, client_request_id)` decide a corrida; o perdedor le o vencedor e
aplica a mesma regra do reenvio (mesmo conteudo -> o mesmo pedido; outro -> 409).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.billing.selectors import is_store_blocked
from apps.customers.models import Address, Customer
from apps.orders import selectors
from apps.orders.exceptions import (
    OrderAlreadyDeletedError,
    OrderConflictError,
    OrderFingerprintConflictError,
    OrderInvalidError,
    PaymentMethodUnavailableError,
    StoreBlockedError,
    StoreClosedError,
)
from apps.orders.models import Order, OrderItem
from apps.stores import selectors as store_selectors
from apps.stores.models import Store
from apps.stores.services.payment_rules import ORDER_PAYMENT_METHODS, get_accepted_payment_methods
from apps.stores.services.status import is_store_open_now

from .fingerprint import compute_request_fingerprint
from .parsing import CHANGE_VALUE, CLIENT_REQUEST_ID, limited_string, parse_uuid, require_uuid
from .pricing import PricedOrder, price_order

logger = logging.getLogger(__name__)

MAX_CLIENT_NAME = 120
MAX_PHONE = 30


def read_client_request_id(raw: Mapping[str, Any]) -> str | None:
    """`clientRequestId` opcional; presente e fora de `[A-Za-z0-9_-]{8,64}` -> 400."""
    value = raw.get("client_request_id")
    if value is None:
        return None
    if not isinstance(value, str) or not CLIENT_REQUEST_ID.fullmatch(value):
        raise OrderInvalidError("clientRequestId inválido.")
    return value


def _existing_or_reject(existing: Order, raw: Mapping[str, Any], fingerprint: str) -> Order:
    """Reenvio do mesmo `clientRequestId`: o mesmo pedido se for do mesmo cliente e conteudo."""
    requested = parse_uuid(raw.get("customer_id"))
    if requested is None or existing.customer_id != requested:
        raise OrderConflictError()
    # Pedido sem fingerprint (nao ha, mas e opcional no model) e aceito como igual.
    if existing.request_fingerprint is not None and existing.request_fingerprint != fingerprint:
        raise OrderFingerprintConflictError()
    if existing.deleted_at is not None:
        raise OrderAlreadyDeletedError()
    return existing


def _assert_store_accepting_orders(store: Store, now: Any) -> None:
    if is_store_blocked(store, now):
        raise StoreBlockedError()
    if not is_store_open_now(store, now):
        raise StoreClosedError()


def _validated_payment_method(store: Store, raw: Mapping[str, Any]) -> str:
    method = raw.get("payment_method")
    if not isinstance(method, str) or method not in ORDER_PAYMENT_METHODS:
        raise OrderInvalidError("Forma de pagamento inválida.")
    settings = store_selectors.get_store_settings(store)
    accepted = get_accepted_payment_methods(settings.payment_methods)
    if method not in accepted:
        raise PaymentMethodUnavailableError(method, accepted)
    return method


def _customer_of(store: Store, raw: Mapping[str, Any]) -> Customer:
    customer_id = require_uuid(raw.get("customer_id"), "customerId")
    customer = selectors.find_store_customer(store.pk, customer_id)
    if customer is None:
        raise OrderInvalidError("Cliente inexistente.")
    return customer


def _address_snapshot(address: Address) -> dict[str, str]:
    """Snapshot (whitelist) do endereco DO BANCO no momento do pedido."""
    return {
        "id": str(address.pk),
        "customer_id": str(address.customer_id),
        "street": address.street,
        "number": address.number,
        "complement": address.complement,
        "district": address.district,
        "reference_point": address.reference_point,
        "city": address.city,
        "postal_code": address.postal_code,
    }


def _insert(
    store: Store,
    customer: Customer,
    raw: Mapping[str, Any],
    priced: PricedOrder,
    payment_method: str,
    client_request_id: str | None,
    fingerprint: str,
) -> Order:
    change_value = raw.get("change_value")
    change = change_value.strip() if isinstance(change_value, str) else ""
    if change and not CHANGE_VALUE.fullmatch(change):
        raise OrderInvalidError("Valor de troco inválido.")
    phone_number = limited_string(raw.get("phone_number"), MAX_PHONE)
    if not phone_number:
        raise OrderInvalidError("Telefone é obrigatório.")

    with transaction.atomic():
        order = Order.objects.create(
            store=store,
            customer=customer,
            client_request_id=client_request_id,
            request_fingerprint=fingerprint if client_request_id else None,
            restaurant_name=store.restaurant_name[:120],
            client_name=limited_string(raw.get("client_name"), MAX_CLIENT_NAME),
            phone_number=phone_number,
            delivery_type=raw["delivery_type"],
            address=priced.address,
            address_snapshot=_address_snapshot(priced.address) if priced.address else None,
            payment_method=payment_method,
            change_value=change if payment_method == "cash" else "",
            items_total_cents=priced.items_total_cents,
            delivery_fee_cents=priced.delivery_fee_cents,
            total_cents=priced.total_cents,
            # Publico: o cliente nao escolhe status nem flags (status/production/delivery padrao).
        )
        OrderItem.objects.bulk_create(
            OrderItem(
                order=order,
                position=position,
                product_ref=item.product_ref,
                product=item.product,
                pizza_size=item.pizza_size,
                name=item.name,
                unit_price_cents=item.unit_price_cents,
                quantity=item.quantity,
                observations=item.observations,
                flavor_qty=item.flavor_qty,
                flavors=item.flavors,
                complements=item.complements,
                total_cents=item.total_cents,
            )
            for position, item in enumerate(priced.items)
        )
    return order


def create_order(store: Store, raw: Any) -> Order:
    """Cria o pedido (ou devolve o existente da idempotencia). Levanta erros de `orders.exceptions`.

    `raw` e o corpo JSON ja com chaves em snake_case (parser camelCase); `store` vem da URL.
    """
    if not isinstance(raw, Mapping):
        raise OrderInvalidError("Pedido inválido.")

    client_request_id = read_client_request_id(raw)
    fingerprint = compute_request_fingerprint(raw)
    if client_request_id:
        existing = selectors.find_order_by_request_id(store.pk, client_request_id)
        if existing is not None:
            return _existing_or_reject(existing, raw, fingerprint)

    now = timezone.now()
    _assert_store_accepting_orders(store, now)
    payment_method = _validated_payment_method(store, raw)
    customer = _customer_of(store, raw)
    priced = price_order(store, customer, raw, now)

    try:
        order = _insert(
            store, customer, raw, priced, payment_method, client_request_id, fingerprint
        )
    except IntegrityError:
        winner = (
            selectors.find_order_by_request_id(store.pk, client_request_id)
            if client_request_id
            else None
        )
        if winner is None:
            # Violacao sem vencedor identificavel (ex.: cliente removido durante o pedido).
            raise OrderConflictError("Conflito ao gravar o pedido. Tente novamente.") from None
        return _existing_or_reject(winner, raw, fingerprint)

    logger.info(
        "order_created",
        extra={
            "store_id": str(store.pk),
            "order_id": str(order.pk),
            "total_cents": order.total_cents,
        },
    )
    return order
