from django.contrib import admin

from .models import MpWebhookEvent


@admin.register(MpWebhookEvent)
class MpWebhookEventAdmin(admin.ModelAdmin):
    list_display = ("data_id", "received_at", "signature_ok", "processed", "result")
    list_filter = ("signature_ok", "processed", "result")
    search_fields = ("data_id", "request_id")
