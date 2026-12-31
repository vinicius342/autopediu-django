from django.urls import path

from . import views

urlpatterns = [
    path(
        "public/stores/<uuid:store_id>/orders",
        views.PublicOrderCreateView.as_view(),
        name="public-order-create",
    ),
    path(
        "public/stores/<uuid:store_id>/customers/<uuid:customer_id>/orders",
        views.CustomerOrderListView.as_view(),
        name="public-customer-orders",
    ),
    path("orders", views.OrderListView.as_view(), name="order-list"),
    path("orders/changes", views.OrderChangesView.as_view(), name="order-changes"),
    path("orders/<uuid:pk>", views.OrderDetailView.as_view(), name="order-detail"),
]
