"""Factories minimas para reuso nos testes (equivalente enxuto do WORLD de test/_helpers.js)."""

from __future__ import annotations

import datetime as dt
from typing import Any

import factory
from django.contrib.auth import get_user_model
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.billing.models import Invoice, Subscription
from apps.catalog.models import (
    Category,
    Complement,
    ComplementOption,
    Pizza,
    PizzaFlavor,
    PizzaFlavorPrice,
    PizzaSize,
    Product,
)
from apps.core.models import JobRun
from apps.customers.models import Address, Customer
from apps.orders.models import Order, OrderItem
from apps.payments.models import MpWebhookEvent
from apps.stores.models import (
    DeliveryCity,
    DeliveryNeighborhood,
    OpeningHour,
    ScheduledPause,
    Store,
    StoreSettings,
)

User = get_user_model()


class UserFactory(DjangoModelFactory[Any]):
    class Meta:
        model = User
        skip_postgeneration_save = True

    email = factory.Sequence(lambda n: f"dono{n}@example.com")

    @factory.post_generation
    def password(self, create: bool, extracted: str | None, **kwargs: Any) -> None:
        self.set_password(extracted or "senha-forte-123")
        if create:
            self.save()


class StoreFactory(DjangoModelFactory[Store]):
    class Meta:
        model = Store

    owner = factory.SubFactory(UserFactory)
    public_slug = factory.Sequence(lambda n: f"loja-{n}")
    restaurant_name = factory.Sequence(lambda n: f"Loja {n}")
    phone = "11999990000"


class OpeningHourFactory(DjangoModelFactory[OpeningHour]):
    class Meta:
        model = OpeningHour

    store = factory.SubFactory(StoreFactory)
    day_of_week = 1
    start_time = dt.time(10, 0)
    end_time = dt.time(22, 0)


class ScheduledPauseFactory(DjangoModelFactory[ScheduledPause]):
    class Meta:
        model = ScheduledPause

    store = factory.SubFactory(StoreFactory)
    start_date = dt.date(2026, 12, 24)
    start_time = dt.time(0, 0)
    end_date = dt.date(2026, 12, 26)
    end_time = dt.time(23, 59)


class StoreSettingsFactory(DjangoModelFactory[StoreSettings]):
    class Meta:
        model = StoreSettings

    store = factory.SubFactory(StoreFactory)


class DeliveryCityFactory(DjangoModelFactory[DeliveryCity]):
    class Meta:
        model = DeliveryCity

    store = factory.SubFactory(StoreFactory)
    name = factory.Sequence(lambda n: f"Cidade {n}")


class DeliveryNeighborhoodFactory(DjangoModelFactory[DeliveryNeighborhood]):
    class Meta:
        model = DeliveryNeighborhood

    city = factory.SubFactory(DeliveryCityFactory)
    name = factory.Sequence(lambda n: f"Bairro {n}")
    delivery_time_minutes = 30
    delivery_fee_cents = 500


class CategoryFactory(DjangoModelFactory[Category]):
    class Meta:
        model = Category

    store = factory.SubFactory(StoreFactory)
    name = factory.Sequence(lambda n: f"Categoria {n}")


class ProductFactory(DjangoModelFactory[Product]):
    class Meta:
        model = Product

    store = factory.SubFactory(StoreFactory)
    category = factory.SubFactory(CategoryFactory, store=factory.SelfAttribute("..store"))
    name = factory.Sequence(lambda n: f"Produto {n}")
    price_cents = 2500


class PizzaFactory(DjangoModelFactory[Pizza]):
    class Meta:
        model = Pizza

    store = factory.SubFactory(StoreFactory)
    name = factory.Sequence(lambda n: f"Pizza {n}")


class PizzaSizeFactory(DjangoModelFactory[PizzaSize]):
    class Meta:
        model = PizzaSize

    store = factory.SelfAttribute("pizza.store")
    pizza = factory.SubFactory(PizzaFactory)
    name = "Grande"
    slices = 8
    price_cents = 4000


class PizzaFlavorFactory(DjangoModelFactory[PizzaFlavor]):
    class Meta:
        model = PizzaFlavor

    store = factory.SelfAttribute("pizza.store")
    pizza = factory.SubFactory(PizzaFactory)
    name = factory.Sequence(lambda n: f"Sabor {n}")


class PizzaFlavorPriceFactory(DjangoModelFactory[PizzaFlavorPrice]):
    class Meta:
        model = PizzaFlavorPrice

    flavor = factory.SubFactory(PizzaFlavorFactory)
    size = factory.SubFactory(PizzaSizeFactory, pizza=factory.SelfAttribute("..flavor.pizza"))
    price_cents = 1000


class ComplementFactory(DjangoModelFactory[Complement]):
    class Meta:
        model = Complement

    store = factory.SubFactory(StoreFactory)
    name = factory.Sequence(lambda n: f"Complemento {n}")


class ComplementOptionFactory(DjangoModelFactory[ComplementOption]):
    class Meta:
        model = ComplementOption

    complement = factory.SubFactory(ComplementFactory)
    name = factory.Sequence(lambda n: f"Opcao {n}")
    price_cents = 200


class CustomerFactory(DjangoModelFactory[Customer]):
    class Meta:
        model = Customer

    store = factory.SubFactory(StoreFactory)
    name = factory.Sequence(lambda n: f"Cliente {n}")
    phone_number = factory.Sequence(lambda n: f"1198888{n:04d}")


class AddressFactory(DjangoModelFactory[Address]):
    class Meta:
        model = Address

    customer = factory.SubFactory(CustomerFactory)
    street = "Rua das Flores"
    number = "100"
    district = "Centro"
    city = "Sao Paulo"


class OrderFactory(DjangoModelFactory[Order]):
    class Meta:
        model = Order

    store = factory.SubFactory(StoreFactory)
    customer = factory.SubFactory(CustomerFactory, store=factory.SelfAttribute("..store"))
    restaurant_name = factory.SelfAttribute("store.restaurant_name")
    client_name = "Cliente"
    phone_number = "11988880000"
    delivery_type = Order.DeliveryType.PICKUP
    payment_method = Order.PaymentMethod.PIX
    items_total_cents = 2500
    delivery_fee_cents = 0
    total_cents = factory.LazyAttribute(lambda o: o.items_total_cents + o.delivery_fee_cents)


class OrderItemFactory(DjangoModelFactory[OrderItem]):
    class Meta:
        model = OrderItem

    order = factory.SubFactory(OrderFactory)
    product_ref = "produto"
    name = "Produto"
    unit_price_cents = 2500
    quantity = 1
    total_cents = factory.LazyAttribute(lambda o: o.unit_price_cents * o.quantity)


class SubscriptionFactory(DjangoModelFactory[Subscription]):
    class Meta:
        model = Subscription

    store = factory.SubFactory(StoreFactory)
    price_cents = 3999
    current_period_start = dt.date(2026, 12, 1)
    current_period_end = dt.date(2027, 1, 1)
    next_billing_date = dt.date(2027, 1, 1)


class InvoiceFactory(DjangoModelFactory[Invoice]):
    class Meta:
        model = Invoice

    subscription = factory.SubFactory(SubscriptionFactory)
    store = factory.SelfAttribute("subscription.store")
    amount_cents = 3999
    reference_month = "2026-12"
    due_date = factory.LazyFunction(lambda: timezone.now() + dt.timedelta(days=2))


class MpWebhookEventFactory(DjangoModelFactory[MpWebhookEvent]):
    class Meta:
        model = MpWebhookEvent

    request_id = factory.Sequence(lambda n: f"req-{n}")
    data_id = factory.Sequence(lambda n: f"{1000 + n}")


class JobRunFactory(DjangoModelFactory[JobRun]):
    class Meta:
        model = JobRun

    job_name = "generate_billing_invoices"
    run_key = "2026-12-26"


def make_world() -> dict[str, Any]:
    """Loja completa: catalogo, pizza, complemento, area de entrega, cliente e assinatura."""
    store = StoreFactory()
    category = CategoryFactory(store=store)
    product = ProductFactory(store=store, category=category)
    pizza = PizzaFactory(store=store)
    size = PizzaSizeFactory(pizza=pizza, available_flavor_quantities=[1, 2])
    flavor = PizzaFlavorFactory(pizza=pizza)
    PizzaFlavorPriceFactory(flavor=flavor, size=size)
    complement = ComplementFactory(store=store)
    ComplementOptionFactory(complement=complement, name="Bacon")
    city = DeliveryCityFactory(store=store, name="Sao Paulo")
    neighborhood = DeliveryNeighborhoodFactory(city=city, name="Centro")
    customer = CustomerFactory(store=store)
    address = AddressFactory(customer=customer)
    subscription = SubscriptionFactory(store=store)
    return {
        "store": store,
        "category": category,
        "product": product,
        "pizza": pizza,
        "size": size,
        "flavor": flavor,
        "complement": complement,
        "city": city,
        "neighborhood": neighborhood,
        "customer": customer,
        "address": address,
        "subscription": subscription,
    }
