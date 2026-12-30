from django.contrib import admin

from .models import (
    Category,
    Complement,
    ComplementOption,
    Pizza,
    PizzaFlavor,
    PizzaFlavorPrice,
    PizzaSize,
    Product,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "store", "sort_order", "available")
    list_filter = ("available",)
    search_fields = ("name", "store__restaurant_name")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "store", "category", "price_cents", "available")
    list_filter = ("available",)
    search_fields = ("name", "store__restaurant_name")


@admin.register(Pizza)
class PizzaAdmin(admin.ModelAdmin):
    list_display = ("name", "store", "sort_order", "available")
    list_filter = ("available",)
    search_fields = ("name", "store__restaurant_name")


@admin.register(PizzaSize)
class PizzaSizeAdmin(admin.ModelAdmin):
    list_display = ("name", "pizza", "price_cents", "available")
    list_filter = ("available",)
    search_fields = ("name", "pizza__name")


@admin.register(PizzaFlavor)
class PizzaFlavorAdmin(admin.ModelAdmin):
    list_display = ("name", "pizza", "available")
    list_filter = ("available",)
    search_fields = ("name", "pizza__name")


@admin.register(PizzaFlavorPrice)
class PizzaFlavorPriceAdmin(admin.ModelAdmin):
    list_display = ("flavor", "size", "price_cents")


@admin.register(Complement)
class ComplementAdmin(admin.ModelAdmin):
    list_display = ("name", "store", "required", "available", "is_global")
    list_filter = ("required", "available", "is_global")
    search_fields = ("name", "store__restaurant_name")


@admin.register(ComplementOption)
class ComplementOptionAdmin(admin.ModelAdmin):
    list_display = ("name", "complement", "price_cents", "available")
    list_filter = ("available",)
    search_fields = ("name", "complement__name")
