import uuid
from typing import Any

from django.db import models
from django.utils import timezone

from .text import normalize_key


class UUIDPrimaryKeyModel(models.Model):
    """PK uuid4 (nao enumeravel) para entidades expostas pela API."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class NameKeyModel(models.Model):
    """`name_key` = NFC + strip + lower de `name`, recalculado em todo `save()`.

    A chave e truncada ao `max_length` da coluna. `bulk_create`/`bulk_update`/`QuerySet.update` nao
    chamam `save()`: quem usa essas APIs deve preencher `name_key` com `core.text.normalize_key`
    (o CHECK `name_key vazio so se name em branco` do banco barra o esquecimento).
    """

    name = models.CharField(max_length=120)
    name_key = models.CharField(max_length=120, editable=False, blank=True)

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        max_length = self._meta.get_field("name_key").max_length  # type: ignore[union-attr]
        self.name_key = normalize_key(self.name, max_length)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "name" in update_fields:
            kwargs["update_fields"] = {*update_fields, "name_key"}
        super().save(*args, **kwargs)


def name_key_not_blank_constraint(name: str) -> models.CheckConstraint:
    """`name_key` so pode ser vazio quando `name` e vazio ou so espacos."""
    return models.CheckConstraint(
        condition=~models.Q(name_key="") | models.Q(name__regex=r"^\s*$"), name=name
    )


class JobRun(models.Model):
    """Registro de execucao de job agendado; UNIQUE (job_name, run_key) evita rodar duas vezes."""

    class Status(models.TextChoices):
        RUNNING = "running", "Em execucao"
        OK = "ok", "Concluido"
        # Concluido com falha em parte dos itens (ex.: algumas lojas no ciclo diario): nao e
        # retentado no mesmo dia; os itens com falha ficam em `stats`.
        PARTIAL = "partial", "Concluido com falhas"
        ERROR = "error", "Erro"

    job_name = models.CharField(max_length=64)
    run_key = models.CharField(max_length=32)  # ex.: "2026-12-26"
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.RUNNING)
    stats = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "core_job_run"
        indexes = [
            # /healthz/jobs: ultimo `ok` de cada job.
            models.Index(
                fields=["job_name", "status", "finished_at"], name="ix_job_run_name_status_end"
            )
        ]
        constraints = [
            models.UniqueConstraint(fields=["job_name", "run_key"], name="uq_job_run_name_key"),
            models.CheckConstraint(
                condition=models.Q(status__in=["running", "ok", "partial", "error"]),
                name="ck_job_run_status",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.job_name}@{self.run_key} ({self.status})"
