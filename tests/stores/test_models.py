import datetime as dt

import pytest
from django.db.models import ProtectedError

from apps.stores.models import (
    DeliveryCity,
    DeliveryNeighborhood,
    OpeningHour,
    Store,
    StoreSettings,
)
from tests.factories import (
    DeliveryCityFactory,
    DeliveryNeighborhoodFactory,
    OpeningHourFactory,
    OrderFactory,
    ScheduledPauseFactory,
    StoreFactory,
    StoreSettingsFactory,
    UserFactory,
)
from tests.utils import db_rejects

pytestmark = pytest.mark.django_db


def test_store_usa_uuid_e_nao_tem_coluna_billing_blocked():
    store = StoreFactory()
    assert store.pk.version == 4
    assert "billing_blocked" not in {f.name for f in Store._meta.get_fields()}
    assert store.closed_for_today_until is None
    assert str(store) == store.restaurant_name


def test_public_slug_unico():
    StoreFactory(public_slug="pizzaria")
    with db_rejects():
        StoreFactory(public_slug="pizzaria")


def test_owner_so_pode_ter_uma_loja():
    owner = UserFactory()
    StoreFactory(owner=owner)
    with db_rejects():
        StoreFactory(owner=owner)


def test_apagar_usuario_com_loja_e_protegido():
    store = StoreFactory()
    with pytest.raises(ProtectedError):
        store.owner.delete()


@pytest.mark.parametrize(("day", "ok"), [(0, True), (6, True), (-1, False), (7, False)])
def test_opening_hour_dia_da_semana_0_a_6(day, ok):
    if ok:
        assert OpeningHourFactory(day_of_week=day).pk
    else:
        with db_rejects():
            OpeningHourFactory(day_of_week=day)


@pytest.mark.parametrize(("copies", "ok"), [(1, True), (10, True), (0, False), (11, False)])
def test_settings_copias_1_a_10(copies, ok):
    if ok:
        assert StoreSettingsFactory(printer_copies=copies).pk
    else:
        with db_rejects():
            StoreSettingsFactory(printer_copies=copies)


def test_settings_defaults_e_um_para_um():
    settings_row = StoreSettingsFactory()
    assert settings_row.pk == settings_row.store_id
    assert settings_row.orders_sound_id == StoreSettings.SoundId.DINHEIRO_RECEBIDO
    assert settings_row.printer_paper_width == "80mm"
    assert settings_row.payment_methods == {}
    assert settings_row.store.settings == settings_row
    with db_rejects():
        StoreSettings.objects.create(store=settings_row.store)


def test_delivery_city_name_key_preenchido_no_save():
    city = DeliveryCityFactory(name="  São Paulo ")
    assert city.name_key == "são paulo"
    city.name = "Campinas"
    city.save(update_fields=["name"])
    city.refresh_from_db()
    assert city.name_key == "campinas"


def test_delivery_city_unica_por_loja_ignorando_caixa_espaco_e_nfc():
    store = StoreFactory()
    DeliveryCityFactory(store=store, name="São Paulo")
    with db_rejects():
        DeliveryCityFactory(store=store, name=" SÃO PAULO ")
    with db_rejects():
        DeliveryCityFactory(store=store, name="Sa\u0303o Paulo")  # NFD


def test_delivery_city_mesmo_nome_em_lojas_diferentes_passa():
    DeliveryCityFactory(name="Campinas")
    DeliveryCityFactory(name="Campinas")
    assert DeliveryCity.objects.filter(name_key="campinas").count() == 2


def test_bairro_unico_por_cidade_e_nao_negativo():
    city = DeliveryCityFactory()
    DeliveryNeighborhoodFactory(city=city, name="Centro")
    with db_rejects():
        DeliveryNeighborhoodFactory(city=city, name=" CENTRO ")
    DeliveryNeighborhoodFactory(name="Centro")  # outra cidade: ok
    with db_rejects():
        DeliveryNeighborhoodFactory(delivery_fee_cents=-1)
    with db_rejects():
        DeliveryNeighborhoodFactory(delivery_time_minutes=-1)
    assert DeliveryNeighborhoodFactory(delivery_fee_cents=0, delivery_time_minutes=0).pk


def test_apagar_loja_apaga_horarios_pausas_settings_e_areas():
    store = StoreFactory()
    OpeningHourFactory(store=store)
    ScheduledPauseFactory(store=store)
    StoreSettingsFactory(store=store)
    neighborhood = DeliveryNeighborhoodFactory(city=DeliveryCityFactory(store=store))
    store.delete()
    assert not OpeningHour.objects.exists()
    assert not StoreSettings.objects.exists()
    assert not DeliveryCity.objects.filter(pk=neighborhood.city_id).exists()


def test_apagar_loja_com_pedido_e_protegido():
    order = OrderFactory()
    with pytest.raises(ProtectedError):
        order.store.delete()


def test_closed_for_today_until_aceita_timestamptz():
    from django.utils import timezone

    until = timezone.now() + dt.timedelta(hours=3)
    store = StoreFactory(closed_for_today_until=until)
    store.refresh_from_db()
    assert store.closed_for_today_until == until


def test_cidade_e_bairro_bulk_create_sem_name_key_falham():
    city = DeliveryCityFactory()
    with db_rejects():
        DeliveryCity.objects.bulk_create([DeliveryCity(store=city.store, name="Campinas")])
    with db_rejects():
        DeliveryNeighborhood.objects.bulk_create([DeliveryNeighborhood(city=city, name="Centro")])
    DeliveryCity.objects.bulk_create(
        [DeliveryCity(store=city.store, name="Campinas", name_key="campinas")]
    )


def test_cidade_e_bairro_name_key_truncado_ao_tamanho_da_coluna():
    city = DeliveryCityFactory(name="İ" * 100)
    neighborhood = DeliveryNeighborhoodFactory(city=city, name="İ" * 100)
    assert len(city.name_key) == 100
    assert len(neighborhood.name_key) == 100
