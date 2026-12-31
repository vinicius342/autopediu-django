from __future__ import annotations

from typing import Any
from uuid import UUID

from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from apps.catalog import selectors
from apps.catalog.models import Pizza
from apps.catalog.services import category as category_service
from apps.catalog.services import pizza as pizza_service
from apps.catalog.services import pizza_flavor as flavor_service
from apps.catalog.services import pizza_size as size_service
from apps.catalog.services import product as product_service
from apps.core.mixins import StoreScopedMixin
from apps.stores.models import Store

from . import catalog_serializers as s

WITH_PRODUCTS = OpenApiParameter(
    "withProducts",
    OpenApiTypes.BOOL,
    description="true apaga os produtos da categoria na mesma transação; sem a flag, 409.",
)


class OwnerView(StoreScopedMixin, generics.GenericAPIView[Any]):
    # Base das views do painel. Subclasses declaram `queryset` (sem filtro de loja: o
    # `StoreScopedMixin` filtra) e os serializers de entrada e saida.

    input_serializer: Any
    output_serializer: Any
    lookup_url_kwarg = "pk"
    pagination_class = None

    def get_serializer_class(self) -> Any:
        return self.output_serializer

    def validated(
        self, request: Request, *, partial: bool = False, instance: Any = None
    ) -> dict[str, Any]:
        # `store` e `instance` no contexto: o ImageUrlField valida a URL contra o prefixo da loja.
        serializer = self.input_serializer(
            data=request.data,
            partial=partial,
            context={"store": self.store, "instance": instance},
        )
        serializer.is_valid(raise_exception=True)
        data: dict[str, Any] = serializer.validated_data
        return data

    def respond(self, instance: Any, code: int = status.HTTP_200_OK) -> Response:
        # Rele com prefetch: o `instance` recem-gravado nao tem o cache de `prices`.
        fresh = get_object_or_404(self.get_queryset(), pk=instance.pk)
        return Response(self.output_serializer(fresh).data, status=code)

    def deleted(self) -> Response:
        return Response(True)


class ListView(OwnerView):
    def list_items(self) -> Any:
        return self.get_queryset()

    def get(self, request: Request, **kwargs: Any) -> Response:
        return Response(self.output_serializer(self.list_items(), many=True).data)


class ListCreateView(ListView):
    def create_item(self, data: dict[str, Any]) -> Any:
        raise NotImplementedError

    def post(self, request: Request, **kwargs: Any) -> Response:
        return self.respond(self.create_item(self.validated(request)), status.HTTP_201_CREATED)


class DetailView(OwnerView):
    def update_item(self, instance: Any, data: dict[str, Any]) -> Any:
        raise NotImplementedError

    def delete_item(self, instance: Any, request: Request) -> None:
        raise NotImplementedError

    def get(self, request: Request, **kwargs: Any) -> Response:
        return Response(self.output_serializer(self.get_object()).data)

    def patch(self, request: Request, **kwargs: Any) -> Response:
        instance = self.get_object()
        self.update_item(instance, self.validated(request, partial=True, instance=instance))
        return self.respond(instance)

    def delete(self, request: Request, **kwargs: Any) -> Response:
        self.delete_item(self.get_object(), request)
        return self.deleted()


def _crud_schema(name: str, label: str, inp: Any, out: Any) -> Any:
    """Decorator que documenta lista e criacao."""
    return extend_schema_view(
        get=extend_schema(
            operation_id=f"{name}_list",
            description=f"Lista {label} da loja do usuário autenticado.",
            responses=out(many=True),
        ),
        post=extend_schema(
            operation_id=f"{name}_create",
            description=f"Cria {label}; a loja vem do token, nunca do corpo.",
            request=inp,
            responses={201: out},
        ),
    )


def _detail_schema(name: str, label: str, inp: Any, out: Any, **delete_kwargs: Any) -> Any:
    return extend_schema_view(
        get=extend_schema(
            operation_id=f"{name}_retrieve",
            description=f"Detalha {label}; 404 se for de outra loja.",
            responses=out,
        ),
        patch=extend_schema(
            operation_id=f"{name}_update",
            description=f"Atualiza {label} (somente os campos enviados).",
            request=inp,
            responses=out,
        ),
        delete=extend_schema(
            operation_id=f"{name}_delete",
            description=f"Exclui {label}; responde true.",
            responses={200: OpenApiTypes.BOOL},
            **delete_kwargs,
        ),
    )


# --- Categorias ------------------------------------------------------------------------------


@_crud_schema("category", "as categorias", s.CategoryInputSerializer, s.OwnerCategorySerializer)
class CategoryListCreateView(ListCreateView):
    queryset = selectors.category_queryset()
    input_serializer = s.CategoryInputSerializer
    output_serializer = s.OwnerCategorySerializer

    def create_item(self, data: dict[str, Any]) -> Any:
        return category_service.create_category(self.store, data)


@_detail_schema(
    "category",
    "a categoria",
    s.CategoryInputSerializer,
    s.OwnerCategorySerializer,
    parameters=[WITH_PRODUCTS],
)
class CategoryDetailView(DetailView):
    queryset = selectors.category_queryset()
    input_serializer = s.CategoryInputSerializer
    output_serializer = s.OwnerCategorySerializer

    def update_item(self, instance: Any, data: dict[str, Any]) -> Any:
        return category_service.update_category(instance, data)

    def delete_item(self, instance: Any, request: Request) -> None:
        raw = request.query_params.get("withProducts", "false").lower()
        if raw not in ("true", "false"):
            raise ValidationError({"with_products": ["Use true ou false."]})
        category_service.delete_category(instance, with_products=raw == "true")


# --- Produtos --------------------------------------------------------------------------------


@_crud_schema("product", "os produtos", s.ProductInputSerializer, s.OwnerProductSerializer)
class ProductListCreateView(ListCreateView):
    queryset = selectors.product_queryset()
    input_serializer = s.ProductInputSerializer
    output_serializer = s.OwnerProductSerializer

    def create_item(self, data: dict[str, Any]) -> Any:
        return product_service.create_product(self.store, data)


@_detail_schema("product", "o produto", s.ProductInputSerializer, s.OwnerProductSerializer)
class ProductDetailView(DetailView):
    queryset = selectors.product_queryset()
    input_serializer = s.ProductInputSerializer
    output_serializer = s.OwnerProductSerializer

    def update_item(self, instance: Any, data: dict[str, Any]) -> Any:
        return product_service.update_product(instance, data)

    def delete_item(self, instance: Any, request: Request) -> None:
        product_service.delete_product(instance)


# --- Pizzas ----------------------------------------------------------------------------------


@_crud_schema("pizza", "as pizzas", s.PizzaInputSerializer, s.OwnerPizzaSerializer)
class PizzaListCreateView(ListCreateView):
    queryset = selectors.pizza_queryset()
    input_serializer = s.PizzaInputSerializer
    output_serializer = s.OwnerPizzaSerializer

    def create_item(self, data: dict[str, Any]) -> Any:
        return pizza_service.create_pizza(self.store, data)


@_detail_schema("pizza", "a pizza", s.PizzaInputSerializer, s.OwnerPizzaSerializer)
class PizzaDetailView(DetailView):
    queryset = selectors.pizza_queryset()
    input_serializer = s.PizzaInputSerializer
    output_serializer = s.OwnerPizzaSerializer

    def update_item(self, instance: Any, data: dict[str, Any]) -> Any:
        return pizza_service.update_pizza(instance, data)

    def delete_item(self, instance: Any, request: Request) -> None:
        pizza_service.delete_pizza(instance)


# --- Tamanhos --------------------------------------------------------------------------------


class _PizzaChildListMixin:
    """`/pizzas/{pizzaId}/...`: a pizza e resolvida DENTRO da loja do dono (404 se de outra)."""

    def pizza(self) -> Pizza:
        return get_object_or_404(Pizza, pk=self.kwargs["pizza_id"], store=self.store)  # type: ignore[attr-defined]


@extend_schema_view(
    get=extend_schema(
        operation_id="pizza_size_all",
        description="Todos os tamanhos de pizza da loja.",
        responses=s.OwnerPizzaSizeSerializer(many=True),
    )
)
class PizzaSizeAllView(ListView):
    # Todos os tamanhos da loja; a criacao e por `/pizzas/{id}/sizes`.
    queryset = selectors.pizza_size_queryset()
    output_serializer = s.OwnerPizzaSizeSerializer


@_crud_schema(
    "pizza_size", "os tamanhos da pizza", s.PizzaSizeInputSerializer, s.OwnerPizzaSizeSerializer
)
class PizzaSizeListCreateView(_PizzaChildListMixin, ListCreateView):
    queryset = selectors.pizza_size_queryset()
    input_serializer = s.PizzaSizeInputSerializer
    output_serializer = s.OwnerPizzaSizeSerializer

    def list_items(self) -> Any:
        return self.get_queryset().filter(pizza=self.pizza())

    def create_item(self, data: dict[str, Any]) -> Any:
        return size_service.create_size(self.pizza(), data)


@_detail_schema(
    "pizza_size", "o tamanho de pizza", s.PizzaSizeInputSerializer, s.OwnerPizzaSizeSerializer
)
class PizzaSizeDetailView(DetailView):
    queryset = selectors.pizza_size_queryset()
    input_serializer = s.PizzaSizeInputSerializer
    output_serializer = s.OwnerPizzaSizeSerializer

    def update_item(self, instance: Any, data: dict[str, Any]) -> Any:
        return size_service.update_size(instance, data)

    def delete_item(self, instance: Any, request: Request) -> None:
        size_service.delete_size(instance)


# --- Sabores ---------------------------------------------------------------------------------


@extend_schema_view(
    get=extend_schema(
        operation_id="pizza_flavor_all",
        description="Todos os sabores de pizza da loja, com pricesBySizeId.",
        responses=s.OwnerPizzaFlavorSerializer(many=True),
    )
)
class PizzaFlavorAllView(ListView):
    queryset = selectors.pizza_flavor_queryset()
    output_serializer = s.OwnerPizzaFlavorSerializer


@_crud_schema(
    "pizza_flavor",
    "os sabores da pizza",
    s.PizzaFlavorInputSerializer,
    s.OwnerPizzaFlavorSerializer,
)
class PizzaFlavorListCreateView(_PizzaChildListMixin, ListCreateView):
    queryset = selectors.pizza_flavor_queryset()
    input_serializer = s.PizzaFlavorInputSerializer
    output_serializer = s.OwnerPizzaFlavorSerializer

    def list_items(self) -> Any:
        return self.get_queryset().filter(pizza=self.pizza())

    def create_item(self, data: dict[str, Any]) -> Any:
        return flavor_service.create_flavor(self.pizza(), data)


@_detail_schema(
    "pizza_flavor", "o sabor de pizza", s.PizzaFlavorInputSerializer, s.OwnerPizzaFlavorSerializer
)
class PizzaFlavorDetailView(DetailView):
    queryset = selectors.pizza_flavor_queryset()
    input_serializer = s.PizzaFlavorInputSerializer
    output_serializer = s.OwnerPizzaFlavorSerializer

    def update_item(self, instance: Any, data: dict[str, Any]) -> Any:
        return flavor_service.update_flavor(instance, data)

    def delete_item(self, instance: Any, request: Request) -> None:
        flavor_service.delete_flavor(instance)


# --- Rotas publicas (a loja vem da URL; token, se vier, e ignorado) --------------------------


class PublicCatalogView(generics.GenericAPIView[Any]):
    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    throttle_classes = [AnonRateThrottle]
    pagination_class = None
    output_serializer: Any
    queryset = None

    def get_serializer_class(self) -> Any:
        return self.output_serializer

    def store(self, store_id: UUID) -> Store:
        store = selectors.get_public_store(store_id)
        if store is None:
            raise Http404
        return store

    def items(self, store: Store, **kwargs: Any) -> Any:
        raise NotImplementedError

    def get(self, request: Request, store_id: UUID, **kwargs: Any) -> Response:
        store = self.store(store_id)
        return Response(self.output_serializer(self.items(store, **kwargs), many=True).data)


@extend_schema_view(
    get=extend_schema(
        operation_id="public_categories",
        description="Categorias da loja (todas, com o campo available).",
        responses=s.CategorySerializer(many=True),
    )
)
class PublicCategoryListView(PublicCatalogView):
    output_serializer = s.CategorySerializer

    def items(self, store: Store, **kwargs: Any) -> Any:
        return selectors.public_categories(store)


@extend_schema_view(
    get=extend_schema(
        operation_id="public_products",
        description="Produtos da loja (todos, com o campo available).",
        responses=s.ProductSerializer(many=True),
    )
)
class PublicProductListView(PublicCatalogView):
    output_serializer = s.ProductSerializer

    def items(self, store: Store, **kwargs: Any) -> Any:
        return selectors.public_products(store)


@extend_schema_view(
    get=extend_schema(
        operation_id="public_pizzas",
        description="Pizzas da loja (todas, com o campo available).",
        responses=s.PizzaSerializer(many=True),
    )
)
class PublicPizzaListView(PublicCatalogView):
    output_serializer = s.PizzaSerializer

    def items(self, store: Store, **kwargs: Any) -> Any:
        return selectors.public_pizzas(store)


@extend_schema_view(
    get=extend_schema(
        operation_id="public_pizza_sizes",
        description=(
            "Tamanhos da pizza; 404 se a pizza não for da loja. `available` já considera a pizza "
            "(pizza desligada = tamanhos indisponíveis)."
        ),
        responses=s.PublicPizzaSizeSerializer(many=True),
    )
)
class PublicPizzaSizeListView(PublicCatalogView):
    output_serializer = s.PublicPizzaSizeSerializer

    def items(self, store: Store, **kwargs: Any) -> Any:
        pizza = get_object_or_404(Pizza, pk=kwargs["pizza_id"], store=store)
        return selectors.public_pizza_sizes(store, pizza.pk)


@extend_schema_view(
    get=extend_schema(
        operation_id="public_pizza_flavors",
        description=(
            "Sabores da pizza com pricesBySizeId; 404 se a pizza não for da loja. `available` "
            "já considera a pizza (pizza desligada = sabores indisponíveis)."
        ),
        responses=s.PublicPizzaFlavorSerializer(many=True),
    )
)
class PublicPizzaFlavorListView(PublicCatalogView):
    output_serializer = s.PublicPizzaFlavorSerializer

    def items(self, store: Store, **kwargs: Any) -> Any:
        pizza = get_object_or_404(Pizza, pk=kwargs["pizza_id"], store=store)
        return selectors.public_pizza_flavors(store, pizza.pk)
