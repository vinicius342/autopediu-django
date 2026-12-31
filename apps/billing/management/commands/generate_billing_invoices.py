import datetime as dt
import json
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandParser
from django.db import transaction

from apps.billing.services.jobs import generate_billing_invoices
from apps.stores.services.availability import STORE_TIME_ZONE


class Command(BaseCommand):
    help = (
        "Ciclo diario de cobranca (avulso; o cron usa run_scheduled_jobs). Idempotente. "
        "--date simula outro dia; --dry-run desfaz tudo no fim."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--date", type=dt.date.fromisoformat, help="YYYY-MM-DD (fuso local)")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        now = None
        if options["date"]:
            hour = dt.time(hour=settings.BILLING_DAILY_JOB_HOUR)
            now = dt.datetime.combine(options["date"], hour, tzinfo=STORE_TIME_ZONE)
        if options["dry_run"]:
            # So no dry-run tudo roda numa transacao externa (desfeita no fim); no modo normal
            # cada assinatura tem a propria transacao, como no cron.
            with transaction.atomic():
                stats = generate_billing_invoices(now)
                transaction.set_rollback(True)
        else:
            stats = generate_billing_invoices(now)
        prefix = "[dry-run] " if options["dry_run"] else ""
        self.stdout.write(prefix + json.dumps(stats, sort_keys=True))
