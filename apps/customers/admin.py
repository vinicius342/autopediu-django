from django.contrib import admin

from .models import Address, Customer


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("name", "phone_number", "store", "created_at")
    search_fields = ("name", "phone_number", "store__restaurant_name")


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ("street", "number", "district", "city", "customer")
    list_filter = ("city",)
    search_fields = ("street", "district", "city", "postal_code")
