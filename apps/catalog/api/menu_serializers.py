from __future__ import annotations

from rest_framework import serializers

from apps.catalog.models import Pizza
from apps.stores.api.serializers import (
    DeliveryCitySerializer,
    PublicStoreSerializer,
    PublicStoreSettingsSerializer,
)

from .catalog_serializers import (
    CategorySerializer,
    PizzaSerializer,
    ProductSerializer,
    PublicPizzaFlavorSerializer,
    PublicPizzaSizeSerializer,
)
from .complement_serializers import PublicComplementSerializer


class MenuPizzaSerializer(PizzaSerializer):
    """Pizza publica com tamanhos e sabores aninhados (sabores com `pricesBySizeId`)."""

    sizes = PublicPizzaSizeSerializer(many=True, read_only=True)
    flavors = PublicPizzaFlavorSerializer(many=True, read_only=True)

    class Meta(PizzaSerializer.Meta):
        model = Pizza
        fields = [*PizzaSerializer.Meta.fields, "sizes", "flavors"]


class MenuSerializer(serializers.Serializer[object]):
    """Tudo que o autoatendimento carrega ao abrir: so dados PUBLICOS (sem dono, e-mail,
    impressora/som, datas de controle ou dados de cobranca alem de `billingBlocked`)."""

    store = PublicStoreSerializer(read_only=True)
    categories = CategorySerializer(many=True, read_only=True)
    products = ProductSerializer(many=True, read_only=True)
    pizzas = MenuPizzaSerializer(many=True, read_only=True)
    complements = PublicComplementSerializer(many=True, read_only=True)
    settings = PublicStoreSettingsSerializer(read_only=True)
    delivery_cities = DeliveryCitySerializer(many=True, read_only=True)
