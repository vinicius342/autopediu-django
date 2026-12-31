import json
from typing import Any

from django.core.management.base import BaseCommand

from apps.billing.services.jobs import expire_pix_invoices


class Command(BaseCommand):
    help = "Rejeita faturas com Pix vencido (avulso; o cron usa run_scheduled_jobs)."

    def handle(self, *args: Any, **options: Any) -> None:
        self.stdout.write(json.dumps(expire_pix_invoices(), sort_keys=True))
