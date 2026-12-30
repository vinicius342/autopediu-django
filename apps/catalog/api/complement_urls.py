from django.urls import path

from . import complement_views as views

urlpatterns = [
    path("complements", views.ComplementListCreateView.as_view(), name="complement-list"),
    path("complements/<uuid:pk>", views.ComplementDetailView.as_view(), name="complement-detail"),
    path(
        "complements/<uuid:pk>/categories/<uuid:category_id>",
        views.ComplementUnlinkCategoryView.as_view(),
        name="complement-unlink-category",
    ),
    path(
        "complements/<uuid:pk>/pizzas/<uuid:pizza_id>",
        views.ComplementUnlinkPizzaView.as_view(),
        name="complement-unlink-pizza",
    ),
    path(
        "public/stores/<uuid:store_id>/complements",
        views.PublicComplementListView.as_view(),
        name="public-store-complements",
    ),
]
