"""Mundo dos testes de pedido (equivalente ao WORLD de `test/_helpers.js` do backend anterior).

Duas lojas; catalogo em centavos; clientes e enderecos; area de entrega. Os payloads de pedido
sao escritos em camelCase (como o front envia) e exercitam o stack completo (parser, view, service).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from apps.stores.models import OpeningHour
from tests.factories import (
    AddressFactory,
    CategoryFactory,
    ComplementFactory,
    ComplementOptionFactory,
    CustomerFactory,
    DeliveryCityFactory,
    DeliveryNeighborhoodFactory,
    PizzaFactory,
    PizzaFlavorFactory,
    PizzaFlavorPriceFactory,
    PizzaSizeFactory,
    ProductFactory,
    StoreFactory,
)


def open_always(store: Any) -> None:
    """Sempre aberta: 00:00-23:59 + faixa 23:00-00:00 (atravessa a meia-noite; cobre 23:59)."""
    OpeningHour.objects.filter(store=store).delete()
    OpeningHour.objects.bulk_create(
        OpeningHour(store=store, day_of_week=day, start_time=start, end_time=end)
        for day in range(7)
        for start, end in ((dt.time(0, 0), dt.time(23, 59)), (dt.time(23, 0), dt.time(0, 0)))
    )


@dataclass
class World:
    store: Any
    other: Any
    cat1: Any
    cat2: Any
    cat_x: Any
    prod_a: Any
    prod_b: Any
    prod_off: Any
    prod_other: Any
    cmp_req: Any
    cmp_bacon: Any
    cmp_only_a: Any
    cmp_pizza: Any
    cmp_other_store: Any
    pz1: Any
    pz2: Any
    sz1: Any
    sz2: Any
    sz_off: Any
    sz_other: Any
    f1: Any
    f2: Any
    f3: Any
    f_off: Any
    f4: Any
    city: Any
    centro: Any
    bairro_x: Any
    u1: Any
    u2: Any
    a1: Any
    a1x: Any
    a_far: Any
    a_city: Any
    a2: Any


def build_world() -> World:
    store, other = StoreFactory(restaurant_name="Loja Teste"), StoreFactory()
    open_always(store)
    open_always(other)

    cat1 = CategoryFactory(store=store, name="Bebidas")
    cat2 = CategoryFactory(store=store, name="Lanches")
    cat_x = CategoryFactory(store=other, name="Outra")
    prod_a = ProductFactory(store=store, category=cat1, name="Refri", price_cents=2500)
    prod_b = ProductFactory(store=store, category=cat2, name="Sanduiche", price_cents=2000)
    prod_off = ProductFactory(
        store=store, category=cat1, name="Indisponivel", price_cents=100, available=False
    )
    prod_other = ProductFactory(store=other, category=cat_x, name="Alheio", price_cents=100)

    def complement(owner, name, links, options, **fields):
        comp = ComplementFactory(store=owner, name=name, **fields)
        for option_name, price, *rest in options:
            ComplementOptionFactory(
                complement=comp, name=option_name, price_cents=price, available=not rest
            )
        for relation, target in links:
            getattr(comp, relation).add(target)
        return comp

    cmp_req = complement(
        store, "Molho", [("products", prod_b)], [("Molho A", 100), ("Molho B", 150)],
        required=True, min_quantity=2, max_quantity=3,
    )  # fmt: skip
    cmp_bacon = complement(
        store, "Extras", [("products", prod_b)], [("Bacon", 300), ("Off", 1, "off")],
        required=False, max_quantity=3,
    )  # fmt: skip
    cmp_only_a = complement(store, "Gelo", [("products", prod_a)], [("Gelo", 50)])
    cmp_other_store = complement(other, "Alheio", [("products", prod_b)], [("X", 1)])

    pz1 = PizzaFactory(store=store, name="Pizza 1")
    pz2 = PizzaFactory(store=store, name="Pizza 2")
    pz_x = PizzaFactory(store=other, name="Pizza X")
    sz1 = PizzaSizeFactory(
        pizza=pz1, name="Grande", price_cents=3000, available_flavor_quantities=[1, 2, 3]
    )
    sz2 = PizzaSizeFactory(
        pizza=pz2, name="Media", price_cents=2000, available_flavor_quantities=[1]
    )
    sz_off = PizzaSizeFactory(pizza=pz1, name="Off", price_cents=1000, available=False)
    sz_other = PizzaSizeFactory(
        pizza=pz_x, name="Alheio", price_cents=1000, available_flavor_quantities=[1, 2]
    )
    cmp_pizza = complement(store, "Borda", [("pizzas", pz1)], [("Catupiry", 500)])

    def flavor(pizza, name, size, price, **fields):
        item = PizzaFlavorFactory(pizza=pizza, name=name, **fields)
        PizzaFlavorPriceFactory(flavor=item, size=size, price_cents=price)
        return item

    f1 = flavor(pz1, "Calabresa", sz1, 1001)
    f2 = flavor(pz1, "Mussarela", sz1, 2000)
    f3 = flavor(pz1, "Portuguesa", sz1, 1500)
    f_off = flavor(pz1, "Off", sz1, 1, available=False)
    f4 = flavor(pz2, "Frango", sz2, 500)

    city = DeliveryCityFactory(store=store, name="Sao Paulo")
    centro = DeliveryNeighborhoodFactory(city=city, name="Centro", delivery_fee_cents=500)
    bairro_x = DeliveryNeighborhoodFactory(city=city, name="Bairro X", delivery_fee_cents=800)

    u1 = CustomerFactory(store=store, name="Cliente 1", phone_number="11999990001")
    u2 = CustomerFactory(store=store, name="Cliente 2", phone_number="11999990002")
    # a1: caixa diferente da area ("centro"/"sao paulo"): o casamento ignora caixa e espacos.
    a1 = AddressFactory(
        customer=u1, street="Rua A", number="1", district="centro", city="sao paulo",
        postal_code="01000-000",
    )  # fmt: skip
    a1x = AddressFactory(
        customer=u1, street="Rua B", number="2", district="Bairro X", city="Sao Paulo"
    )
    a_far = AddressFactory(
        customer=u1, street="Rua C", number="3", district="Longe", city="Sao Paulo"
    )
    a_city = AddressFactory(customer=u1, street="Rua D", number="4", district="Centro", city="Rio")
    a2 = AddressFactory(
        customer=u2, street="Rua E", number="5", district="Centro", city="Sao Paulo"
    )

    return World(**{k: v for k, v in locals().items() if k in World.__dataclass_fields__})


def sid(obj: Any) -> str:
    return str(obj.pk)


def base_order(w: World, **extra: Any) -> dict[str, Any]:
    """Corpo de um pedido valido (pickup, pix, 1 refri = 2500)."""
    payload = {
        "customerId": sid(w.u1),
        "clientName": "Cliente 1",
        "phoneNumber": "11999990001",
        "items": [{"productId": sid(w.prod_a), "quantity": 1}],
        "deliveryType": "pickup",
        "paymentMethod": "pix",
    }
    payload.update(extra)
    return {k: v for k, v in payload.items() if v is not ...}


def pizza_item(size: Any, qty: int, flavors: list[Any], **extra: Any) -> dict[str, Any]:
    return {
        "productId": f"pizza-size-{sid(size)}-flavors-{qty}",
        "quantity": 1,
        "flavorIds": [sid(f) for f in flavors],
        **extra,
    }


def sandwich_complements(w: World, molho_a: int = 2, bacon: int = 0) -> list[dict[str, Any]]:
    complements = [{"id": sid(w.cmp_req), "options": [{"name": "Molho A", "quantity": molho_a}]}]
    if bacon:
        complements.append(
            {"id": sid(w.cmp_bacon), "options": [{"name": "Bacon", "quantity": bacon}]}
        )
    return complements
