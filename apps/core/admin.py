from django.contrib import admin

from .models import JobRun


@admin.register(JobRun)
class JobRunAdmin(admin.ModelAdmin):
    list_display = ("job_name", "run_key", "status", "started_at", "finished_at")
    list_filter = ("status", "job_name")
    search_fields = ("job_name", "run_key")
