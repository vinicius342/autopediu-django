from django.conf import settings as django_settings
from django.db import models

from apps.core.models import (
    NameKeyModel,
    TimestampedModel,
    UUIDPrimaryKeyModel,
    name_key_not_blank_constraint,
)


class Store(UUIDPrimaryKeyModel, TimestampedModel):
    """Loja (antigo `storeProfiles`). O `id` e o novo "restaurantUid".

    `billingBlocked` nao e coluna: e calculado na leitura (decisao D6).
    """

    owner = models.OneToOneField(
        django_settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="store"
    )
    public_slug = models.SlugField(max_length=80, unique=True)  # imutavel apos criado
    restaurant_name = models.CharField(max_length=120)
    logo_url = models.CharField(max_length=500, blank=True, default="")
    description = models.TextField(blank=True, default="")
    phone = models.CharField(max_length=30, blank=True, default="")
    address = models.CharField(max_length=255, blank=True, default="")
    # = clouseForToday.resumeAt (D11): a loja fica fechada ate este instante.
    closed_for_today_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "stores_store"

    def __str__(self) -> str:
        return self.restaurant_name


class OpeningHour(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="opening_hours")
    day_of_week = models.PositiveSmallIntegerField()  # 0..6
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        db_table = "stores_opening_hour"
        indexes = [models.Index(fields=["store", "day_of_week"], name="ix_opening_hour_store_day")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(day_of_week__gte=0, day_of_week__lte=6),
                name="ck_opening_hour_day_0_6",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.store_id} d{self.day_of_week} {self.start_time}-{self.end_time}"


class ScheduledPause(models.Model):
    """Pausa agendada. `start > end` e rejeitado pelo serializer (D20), nao pelo banco."""

    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="scheduled_pauses")
    start_date = models.DateField()
    start_time = models.TimeField()
    end_date = models.DateField()
    end_time = models.TimeField()

    class Meta:
        db_table = "stores_scheduled_pause"
        indexes = [models.Index(fields=["store", "end_date"], name="ix_sched_pause_store_end")]

    def __str__(self) -> str:
        return f"{self.store_id} {self.start_date}..{self.end_date}"


class StoreSettings(TimestampedModel):
    """Configuracoes da loja (1:1). Linha ausente = padroes."""

    class SoundId(models.TextChoices):
        VITORIA_SUAVE = "vitoria-suave"
        DINHEIRO_RECEBIDO = "dinheiro-recebido"
        SINO_LEVE = "sino-leve"

    class PaperWidth(models.TextChoices):
        MM80 = "80mm"
        MM58 = "58mm"

    class FontSize(models.TextChoices):
        SMALL = "small"
        MEDIUM = "medium"
        LARGE = "large"

    store = models.OneToOneField(
        Store, on_delete=models.CASCADE, primary_key=True, related_name="settings"
    )
    orders_sound_enabled = models.BooleanField(default=True)
    orders_sound_id = models.CharField(
        max_length=32, choices=SoundId.choices, default=SoundId.DINHEIRO_RECEBIDO
    )
    printer_paper_width = models.CharField(
        max_length=4, choices=PaperWidth.choices, default=PaperWidth.MM80
    )
    printer_font_size = models.CharField(
        max_length=8, choices=FontSize.choices, default=FontSize.MEDIUM
    )
    printer_copies = models.PositiveSmallIntegerField(default=1)
    # Estrutura atual do Firestore; validada/normalizada pelo serializer (defaults do service).
    payment_methods = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "stores_settings"
        verbose_name_plural = "store settings"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(printer_copies__gte=1, printer_copies__lte=10),
                name="ck_store_settings_copies_1_10",
            ),
        ]

    def __str__(self) -> str:
        return f"settings({self.store_id})"


class DeliveryCity(NameKeyModel):
    name = models.CharField(max_length=100)
    name_key = models.CharField(max_length=100, editable=False, blank=True)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="delivery_cities")

    class Meta:
        db_table = "stores_delivery_city"
        verbose_name_plural = "delivery cities"
        constraints = [
            models.UniqueConstraint(fields=["store", "name_key"], name="uq_delivery_city_name"),
            name_key_not_blank_constraint("ck_delivery_city_name_key"),
        ]

    def __str__(self) -> str:
        return self.name


class DeliveryNeighborhood(NameKeyModel):
    name = models.CharField(max_length=100)
    name_key = models.CharField(max_length=100, editable=False, blank=True)
    city = models.ForeignKey(DeliveryCity, on_delete=models.CASCADE, related_name="neighborhoods")
    delivery_time_minutes = models.IntegerField(default=0)
    delivery_fee_cents = models.IntegerField(default=0)

    class Meta:
        db_table = "stores_delivery_neighborhood"
        constraints = [
            models.UniqueConstraint(
                fields=["city", "name_key"], name="uq_delivery_neighborhood_name"
            ),
            name_key_not_blank_constraint("ck_neighborhood_name_key"),
            models.CheckConstraint(
                condition=models.Q(delivery_time_minutes__gte=0),
                name="ck_neighborhood_time_gte_0",
            ),
            models.CheckConstraint(
                condition=models.Q(delivery_fee_cents__gte=0),
                name="ck_neighborhood_fee_gte_0",
            ),
        ]

    def __str__(self) -> str:
        return self.name
