from django.urls import path

from . import views

urlpatterns = [
    path(
        "billing/invoices/<uuid:pk>/pix",
        views.CreatePixView.as_view(),
        name="billing-invoice-pix",
    ),
    path(
        "webhooks/mercadopago",
        views.MercadoPagoWebhookView.as_view(),
        name="mercadopago-webhook",
    ),
]
