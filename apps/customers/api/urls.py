from django.urls import path

from . import views

BASE = "public/stores/<uuid:store_id>/customers"

urlpatterns = [
    path(f"{BASE}/lookup", views.CustomerLookupView.as_view(), name="public-customer-lookup"),
    path(BASE, views.CustomerCreateView.as_view(), name="public-customer-create"),
    path(
        f"{BASE}/<uuid:customer_id>",
        views.CustomerDetailView.as_view(),
        name="public-customer-detail",
    ),
    path(
        f"{BASE}/<uuid:customer_id>/addresses",
        views.AddressListCreateView.as_view(),
        name="public-address-list",
    ),
    path(
        f"{BASE}/<uuid:customer_id>/addresses/<uuid:address_id>",
        views.AddressDetailView.as_view(),
        name="public-address-detail",
    ),
]
