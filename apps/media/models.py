from django.db import models
from django.utils import timezone

from apps.core.models import UUIDPrimaryKeyModel
from apps.stores.models import Store


class ImageUploadGrant(UUIDPrimaryKeyModel):
    """Cada URL de upload autorizada (base da cota diaria por loja e da futura limpeza de imagens
    orfas: a chave fica registrada mesmo que o navegador nunca envie o arquivo)."""

    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="image_upload_grants")
    kind = models.CharField(max_length=16)
    key = models.CharField(max_length=255, unique=True)
    content_type = models.CharField(max_length=32)
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["store", "created_at"], name="media_grant_store_day_idx")]

    def __str__(self) -> str:
        return self.key
