from django.contrib import admin

from .models import Invoice, Subscription


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("store", "plan", "status", "is_trial", "next_billing_date")
    list_filter = ("status", "is_trial")
    search_fields = ("store__restaurant_name",)


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("store", "reference_month", "amount_cents", "status", "due_date")
    list_filter = ("status", "method")
    search_fields = ("store__restaurant_name", "payment_id_mp", "reference_month")
