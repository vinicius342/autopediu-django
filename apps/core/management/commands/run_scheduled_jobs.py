import json
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.core.scheduler import run_scheduled_jobs


class Command(BaseCommand):
    help = (
        "Roda os jobs agendados (cron unico a cada 5 min): expiracao de Pix sempre; geracao de "
        "faturas e limpeza uma vez por dia a partir da hora local configurada. Usa advisory lock."
    )

    def handle(self, *args: Any, **options: Any) -> None:
        report = run_scheduled_jobs()
        if not report.locked:
            self.stdout.write("Outra execucao em andamento (lock ocupado); nada a fazer.")
            return
        self.stdout.write(json.dumps(report.results, sort_keys=True))
        if report.failed:
            raise CommandError("Ao menos um job falhou (ver core_job_run e os logs).")
