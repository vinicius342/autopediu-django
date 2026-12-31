from django.urls import path

from . import views

urlpatterns = [
    path("billing", views.SubscriptionView.as_view(), name="billing-subscription"),
    path("billing/invoices", views.InvoiceListView.as_view(), name="billing-invoice-list"),
    path(
        "billing/invoices/generate",
        views.GenerateInvoiceView.as_view(),
        name="billing-invoice-generate",
    ),
    path(
        "billing/invoices/<uuid:pk>",
        views.InvoiceDetailView.as_view(),
        name="billing-invoice-detail",
    ),
]
