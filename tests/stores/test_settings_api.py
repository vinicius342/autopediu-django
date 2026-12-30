import pytest

from apps.stores.models import StoreSettings
from tests.factories import StoreSettingsFactory

URL = "/api/v1/store/settings"
PUBLIC = "/api/v1/public/stores/{}/settings"

FULL = {
    "ordersSoundEnabled": False,
    "ordersSoundId": "sino-leve",
    "printerPaperWidth": "58mm",
    "printerFontSize": "large",
    "printerCopies": 3,
    "paymentMethods": {
        "cash": {"enabled": False},
        "card": {
            "enabled": True,
            "adjustment": {"enabled": True, "type": "discount", "valueType": "fixed", "value": 5},
        },
        "credit": {"enabled": True},
        "debit": {"enabled": False},
        "pix": {
            "enabled": True,
            "pixData": {"name": "Loja", "keyType": "email", "key": "loja@example.com"},
        },
    },
}


def data(response):
    return response.json()["data"]


class TestGet:
    def test_sem_linha_devolve_padroes(self, auth_client, store):
        body = data(auth_client.get(URL))
        assert body["ordersSoundEnabled"] is True
        assert body["ordersSoundId"] == "dinheiro-recebido"
        assert body["printerPaperWidth"] == "80mm"
        assert body["printerFontSize"] == "medium"
        assert body["printerCopies"] == 1
        pm = body["paymentMethods"]
        assert pm["cash"] == {"enabled": True}
        assert pm["card"]["adjustment"] == {
            "enabled": False,
            "type": "surcharge",
            "valueType": "percentage",
            "value": 0.0,
        }
        assert pm["pix"] == {"enabled": True, "pixData": {"name": "", "keyType": "cpf", "key": ""}}
        assert not StoreSettings.objects.filter(store=store).exists()  # GET nao cria linha

    def test_normaliza_estrutura_parcial_gravada(self, auth_client, store):
        StoreSettingsFactory(store=store, payment_methods={"pix": {"enabled": False}})
        pm = data(auth_client.get(URL))["paymentMethods"]
        assert pm["pix"]["enabled"] is False
        assert pm["cash"] == {"enabled": True}

    def test_so_a_propria_loja(self, auth_client, other_store):
        StoreSettingsFactory(store=other_store, printer_copies=7)
        assert data(auth_client.get(URL))["printerCopies"] == 1


class TestPut:
    def test_grava_e_devolve(self, auth_client, store):
        response = auth_client.put(URL, FULL, format="json")
        assert response.status_code == 200
        body = data(response)
        assert body["ordersSoundId"] == "sino-leve"
        assert body["printerCopies"] == 3
        assert body["paymentMethods"]["pix"]["pixData"]["key"] == "loja@example.com"
        assert body["paymentMethods"]["card"]["adjustment"]["valueType"] == "fixed"
        assert body["paymentMethods"]["debit"]["enabled"] is False
        row = StoreSettings.objects.get(store=store)
        assert row.orders_sound_enabled is False
        assert row.printer_paper_width == "58mm"
        # JSON guardado normalizado (todas as chaves presentes)
        assert set(row.payment_methods) == {"cash", "card", "credit", "debit", "pix"}
        assert row.payment_methods["credit"]["adjustment"]["type"] == "surcharge"
        assert auth_client.get(URL).json()["data"] == body

    def test_put_vazio_aplica_padroes(self, auth_client, store):
        StoreSettingsFactory(store=store, printer_copies=5, orders_sound_enabled=False)
        response = auth_client.put(URL, {}, format="json")
        assert response.status_code == 200
        row = StoreSettings.objects.get(store=store)
        assert (row.printer_copies, row.orders_sound_enabled) == (1, True)
        assert row.orders_sound_id == "dinheiro-recebido"
        assert row.payment_methods["pix"]["enabled"] is True

    def test_segundo_put_substitui_e_nao_mescla(self, auth_client, store):
        auth_client.put(URL, FULL, format="json")
        auth_client.put(URL, {"printerCopies": 2}, format="json")
        row = StoreSettings.objects.get(store=store)
        assert row.printer_copies == 2
        assert row.payment_methods["cash"]["enabled"] is True
        assert row.payment_methods["pix"]["pix_data"]["key"] == ""
        assert StoreSettings.objects.filter(store=store).count() == 1

    def test_payment_methods_parcial_e_completado(self, auth_client):
        response = auth_client.put(
            URL, {"paymentMethods": {"pix": {"pixData": {"key": "123"}}}}, format="json"
        )
        pm = data(response)["paymentMethods"]
        assert pm["pix"] == {
            "enabled": True,
            "pixData": {"name": "", "keyType": "cpf", "key": "123"},
        }
        assert pm["card"]["enabled"] is True

    def test_nao_afeta_outra_loja(self, auth_client, other_store):
        StoreSettingsFactory(store=other_store, printer_copies=9)
        auth_client.put(URL, {"printerCopies": 2}, format="json")
        assert StoreSettings.objects.get(store=other_store).printer_copies == 9

    def test_campos_desconhecidos_sao_ignorados(self, auth_client, store, other_store):
        response = auth_client.put(
            URL, {"store": str(other_store.id), "restaurantUid": str(other_store.id)}, format="json"
        )
        assert response.status_code == 200
        assert StoreSettings.objects.filter(store=store).exists()
        assert not StoreSettings.objects.filter(store=other_store).exists()

    @pytest.mark.parametrize(
        "payload",
        [
            {"ordersSoundId": "outro"},
            {"ordersSoundEnabled": "talvez"},
            {"printerPaperWidth": "100mm"},
            {"printerFontSize": "huge"},
            {"printerCopies": 0},
            {"printerCopies": 11},
            {"printerCopies": "x"},
            {"printerCopies": 1.5},
            {"paymentMethods": "x"},
            {"paymentMethods": []},
            {"paymentMethods": {"pix": {"enabled": "sim"}}},
            {"paymentMethods": {"pix": "x"}},
            {"paymentMethods": {"pix": {"pixData": {"keyType": "outro"}}}},
            {"paymentMethods": {"pix": {"pixData": {"key": "k" * 141}}}},
            {"paymentMethods": {"pix": {"pixData": {"name": "n" * 121}}}},
            {"paymentMethods": {"card": {"adjustment": {"type": "bonus"}}}},
            {"paymentMethods": {"card": {"adjustment": {"valueType": "x"}}}},
            {"paymentMethods": {"card": {"adjustment": {"value": -1}}}},
            {"paymentMethods": {"card": {"adjustment": {"value": "abc"}}}},
            {"paymentMethods": {"credit": {"adjustment": {"value": 1e12}}}},
        ],
    )
    def test_validacao(self, auth_client, store, payload):
        response = auth_client.put(URL, payload, format="json")
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert not StoreSettings.objects.filter(store=store).exists()

    @pytest.mark.parametrize("sound", ["vitoria-suave", "dinheiro-recebido", "sino-leve"])
    def test_sons_validos(self, auth_client, sound):
        assert auth_client.put(URL, {"ordersSoundId": sound}, format="json").status_code == 200

    @pytest.mark.parametrize("key_type", ["cpf", "cnpj", "phone", "email", "random"])
    def test_tipos_de_chave_pix_validos(self, auth_client, key_type):
        payload = {"paymentMethods": {"pix": {"pixData": {"keyType": key_type}}}}
        assert auth_client.put(URL, payload, format="json").status_code == 200


class TestPublic:
    def test_so_payment_methods(self, api_client, store):
        StoreSettingsFactory(
            store=store,
            printer_copies=4,
            orders_sound_id="sino-leve",
            payment_methods={"pix": {"enabled": True, "pix_data": {"name": "N", "key": "K"}}},
        )
        response = api_client.get(PUBLIC.format(store.id))
        assert response.status_code == 200
        body = data(response)
        assert set(body) == {"paymentMethods"}
        assert body["paymentMethods"]["pix"]["pixData"] == {
            "name": "N",
            "keyType": "cpf",
            "key": "K",
        }
        text = response.content.decode()
        for private in ("printer", "Sound", "sound", "copies", "restaurantUid", "owner"):
            assert private not in text

    def test_sem_linha_devolve_tudo_habilitado(self, api_client, store):
        pm = data(api_client.get(PUBLIC.format(store.id)))["paymentMethods"]
        assert pm["cash"]["enabled"] and pm["card"]["enabled"] and pm["pix"]["enabled"]

    def test_loja_inexistente_404(self, api_client, db):
        response = api_client.get(PUBLIC.format("00000000-0000-4000-8000-000000000000"))
        assert response.status_code == 404
        assert response.json()["code"] == "NOT_FOUND"

    def test_id_que_nao_e_uuid_404(self, api_client, db):
        assert api_client.get(PUBLIC.format("abc")).status_code == 404

    def test_nao_precisa_de_token_e_ignora_token_invalido(self, api_client, store):
        api_client.credentials(HTTP_AUTHORIZATION="Bearer lixo")
        assert api_client.get(PUBLIC.format(store.id)).status_code == 200

    def test_dono_logado_recebe_a_mesma_visao_publica(self, auth_client, store):
        body = data(auth_client.get(PUBLIC.format(store.id)))
        assert set(body) == {"paymentMethods"}
