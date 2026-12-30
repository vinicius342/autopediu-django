from django.contrib import admin

from .models import (
    DeliveryCity,
    DeliveryNeighborhood,
    OpeningHour,
    ScheduledPause,
    Store,
    StoreSettings,
)


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("restaurant_name", "public_slug", "owner", "created_at")
    search_fields = ("restaurant_name", "public_slug", "owner__email")
    readonly_fields = ("public_slug",)


@admin.register(OpeningHour)
class OpeningHourAdmin(admin.ModelAdmin):
    list_display = ("store", "day_of_week", "start_time", "end_time")
    list_filter = ("day_of_week",)


@admin.register(ScheduledPause)
class ScheduledPauseAdmin(admin.ModelAdmin):
    list_display = ("store", "start_date", "start_time", "end_date", "end_time")


@admin.register(StoreSettings)
class StoreSettingsAdmin(admin.ModelAdmin):
    list_display = ("store", "orders_sound_enabled", "printer_paper_width", "printer_copies")
    list_filter = ("printer_paper_width",)


@admin.register(DeliveryCity)
class DeliveryCityAdmin(admin.ModelAdmin):
    list_display = ("name", "store")
    search_fields = ("name", "store__restaurant_name")


@admin.register(DeliveryNeighborhood)
class DeliveryNeighborhoodAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "delivery_fee_cents", "delivery_time_minutes")
    search_fields = ("name", "city__name")
