from django.urls import path

from . import catalog_views as v
from . import menu_views

urlpatterns = [
    path("categories", v.CategoryListCreateView.as_view(), name="category-list"),
    path("categories/<uuid:pk>", v.CategoryDetailView.as_view(), name="category-detail"),
    path("products", v.ProductListCreateView.as_view(), name="product-list"),
    path("products/<uuid:pk>", v.ProductDetailView.as_view(), name="product-detail"),
    path("pizzas", v.PizzaListCreateView.as_view(), name="pizza-list"),
    path("pizzas/<uuid:pk>", v.PizzaDetailView.as_view(), name="pizza-detail"),
    path(
        "pizzas/<uuid:pizza_id>/sizes", v.PizzaSizeListCreateView.as_view(), name="pizza-size-list"
    ),
    path("pizza-sizes", v.PizzaSizeAllView.as_view(), name="pizza-size-all"),
    path("pizza-sizes/<uuid:pk>", v.PizzaSizeDetailView.as_view(), name="pizza-size-detail"),
    path(
        "pizzas/<uuid:pizza_id>/flavors",
        v.PizzaFlavorListCreateView.as_view(),
        name="pizza-flavor-list",
    ),
    path("pizza-flavors", v.PizzaFlavorAllView.as_view(), name="pizza-flavor-all"),
    path("pizza-flavors/<uuid:pk>", v.PizzaFlavorDetailView.as_view(), name="pizza-flavor-detail"),
    path(
        "public/stores/<uuid:store_id>/categories",
        v.PublicCategoryListView.as_view(),
        name="public-categories",
    ),
    path(
        "public/stores/<uuid:store_id>/products",
        v.PublicProductListView.as_view(),
        name="public-products",
    ),
    path(
        "public/stores/<uuid:store_id>/pizzas",
        v.PublicPizzaListView.as_view(),
        name="public-pizzas",
    ),
    path(
        "public/stores/<uuid:store_id>/pizzas/<uuid:pizza_id>/sizes",
        v.PublicPizzaSizeListView.as_view(),
        name="public-pizza-sizes",
    ),
    path(
        "public/stores/<uuid:store_id>/pizzas/<uuid:pizza_id>/flavors",
        v.PublicPizzaFlavorListView.as_view(),
        name="public-pizza-flavors",
    ),
    path(
        "public/stores/<uuid:store_id>/menu",
        menu_views.PublicMenuView.as_view(),
        name="public-store-menu",
    ),
]
