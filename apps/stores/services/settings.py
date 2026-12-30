from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from apps.stores.models import Store, StoreSettings

from .payment_rules import get_accepted_payment_methods, normalize_payment_methods

# Fonte unica do padrao: o default do model (migration), igual ao DEFAULT_SETTINGS do legado.
DEFAULT_SOUND_ID: str = StoreSettings._meta.get_field("orders_sound_id").default
DEFAULT_ORDERS_SOUND_ENABLED = True
DEFAULT_PAPER_WIDTH = StoreSettings.PaperWidth.MM80
DEFAULT_FONT_SIZE = StoreSettings.FontSize.MEDIUM
DEFAULT_PRINTER_COPIES = 1


def upsert_store_settings(store: Store, data: Mapping[str, Any]) -> StoreSettings:
    """Cria/atualiza as settings. Campos ausentes recebem o padrao (semantica de PUT do legado);
    `payment_methods` e normalizado com os padroes (nunca grava estrutura parcial)."""
    settings, _ = StoreSettings.objects.update_or_create(
        store=store,
        defaults={
            "orders_sound_enabled": data.get("orders_sound_enabled", DEFAULT_ORDERS_SOUND_ENABLED),
            "orders_sound_id": data.get("orders_sound_id", DEFAULT_SOUND_ID),
            "printer_paper_width": data.get("printer_paper_width", DEFAULT_PAPER_WIDTH),
            "printer_font_size": data.get("printer_font_size", DEFAULT_FONT_SIZE),
            "printer_copies": data.get("printer_copies", DEFAULT_PRINTER_COPIES),
            "payment_methods": normalize_payment_methods(data.get("payment_methods")),
        },
    )
    return settings


def get_store_accepted_payment_methods(store: Store) -> list[str]:
    """Formas de pagamento aceitas pela loja (settings inexistente = tudo habilitado)."""
    pm = StoreSettings.objects.filter(store=store).values_list("payment_methods", flat=True).first()
    return get_accepted_payment_methods(pm)
