from django.contrib import admin

from .models import Order, OrderItem


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    readonly_fields = ("name", "quantity", "unit_price_cents", "total_cents")
    fields = readonly_fields


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "store", "client_name", "status", "total_cents", "created_at")
    list_filter = ("status", "delivery_type", "payment_method")
    search_fields = ("client_name", "phone_number", "client_request_id", "store__restaurant_name")
    inlines = [OrderItemInline]


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ("name", "order", "quantity", "total_cents")
    search_fields = ("name", "product_ref")
