from unittest import mock

import pytest

from apps.stores.models import DeliveryCity, DeliveryNeighborhood
from apps.stores.services.delivery_area import replace_delivery_area
from tests.factories import DeliveryCityFactory, DeliveryNeighborhoodFactory

URL = "/api/v1/store/delivery-area"
PUBLIC = "/api/v1/public/stores/{}/delivery-area"


def hood(name="Centro", minutes=30, fee=500):
    return {"name": name, "deliveryTimeInMinutes": minutes, "deliveryFee": fee}


def city(name="São Paulo", *neighborhoods):
    return {"city": name, "neighborhoods": list(neighborhoods)}


def put(client, cities):
    return client.put(URL, {"deliveryCities": cities}, format="json")


def data(response):
    return response.json()["data"]


class TestGet:
    def test_vazio(self, auth_client):
        response = auth_client.get(URL)
        assert response.status_code == 200
        assert data(response) == {"deliveryCities": []}

    def test_formato_e_ordem_de_cadastro(self, auth_client, store):
        sp = DeliveryCityFactory(store=store, name="São Paulo")
        DeliveryCityFactory(store=store, name="Campinas")
        DeliveryNeighborhoodFactory(
            city=sp, name="Moema", delivery_time_minutes=40, delivery_fee_cents=700
        )
        DeliveryNeighborhoodFactory(
            city=sp, name="Centro", delivery_time_minutes=20, delivery_fee_cents=0
        )
        assert data(auth_client.get(URL)) == {
            "deliveryCities": [
                {
                    "city": "São Paulo",
                    "neighborhoods": [
                        {"name": "Moema", "deliveryTimeInMinutes": 40, "deliveryFee": 700},
                        {"name": "Centro", "deliveryTimeInMinutes": 20, "deliveryFee": 0},
                    ],
                },
                {"city": "Campinas", "neighborhoods": []},
            ]
        }

    def test_so_a_propria_loja(self, auth_client, other_store):
        DeliveryCityFactory(store=other_store)
        assert data(auth_client.get(URL)) == {"deliveryCities": []}

    def test_numero_de_queries_constante(self, auth_client, store, django_assert_max_num_queries):
        for i in range(5):
            DeliveryNeighborhoodFactory(city=DeliveryCityFactory(store=store, name=f"C{i}"))
        with django_assert_max_num_queries(10):
            assert auth_client.get(URL).status_code == 200


class TestPut:
    def test_substituicao_total(self, auth_client, store, other_store):
        old = DeliveryCityFactory(store=store, name="Antiga")
        DeliveryNeighborhoodFactory(city=old, name="Velho")
        other = DeliveryCityFactory(store=other_store, name="Outra")
        DeliveryNeighborhoodFactory(city=other)
        response = put(
            auth_client,
            [city("São Paulo", hood("Centro", 30, 500), hood("Moema", 45, 800)), city("Osasco")],
        )
        assert response.status_code == 200
        assert data(response) == {
            "deliveryCities": [
                {
                    "city": "São Paulo",
                    "neighborhoods": [
                        {"name": "Centro", "deliveryTimeInMinutes": 30, "deliveryFee": 500},
                        {"name": "Moema", "deliveryTimeInMinutes": 45, "deliveryFee": 800},
                    ],
                },
                {"city": "Osasco", "neighborhoods": []},
            ]
        }
        assert not DeliveryCity.objects.filter(pk=old.pk).exists()
        assert DeliveryNeighborhood.objects.filter(city__store=store).count() == 2
        # outra loja intacta
        assert DeliveryCity.objects.filter(store=other_store).count() == 1
        assert DeliveryNeighborhood.objects.filter(city=other).count() == 1
        assert data(auth_client.get(URL)) == data(response)

    def test_name_key_preenchido(self, auth_client, store):
        put(auth_client, [city("  São Paulo ", hood(" Vila MARIANA "))])
        c = DeliveryCity.objects.get(store=store)
        assert (c.name, c.name_key) == ("São Paulo", "são paulo")
        n = DeliveryNeighborhood.objects.get(city=c)
        assert (n.name, n.name_key) == ("Vila MARIANA", "vila mariana")
        assert (n.delivery_time_minutes, n.delivery_fee_cents) == (30, 500)

    def test_lista_vazia_limpa_tudo(self, auth_client, store):
        DeliveryNeighborhoodFactory(city=DeliveryCityFactory(store=store))
        response = put(auth_client, [])
        assert response.status_code == 200
        assert data(response) == {"deliveryCities": []}
        assert not DeliveryCity.objects.filter(store=store).exists()
        assert not DeliveryNeighborhood.objects.exists()

    def test_mesmo_bairro_em_cidades_diferentes_e_aceito(self, auth_client):
        response = put(auth_client, [city("A", hood("Centro")), city("B", hood("Centro"))])
        assert response.status_code == 200

    def test_idempotente(self, auth_client, store):
        payload = [city("A", hood("X"), hood("Y"))]
        put(auth_client, payload)
        put(auth_client, payload)
        assert DeliveryCity.objects.filter(store=store).count() == 1
        assert DeliveryNeighborhood.objects.filter(city__store=store).count() == 2

    def test_taxa_zero_e_tempo_zero_sao_validos(self, auth_client):
        assert put(auth_client, [city("A", hood("X", 0, 0))]).status_code == 200

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"deliveryCities": None},
            {"deliveryCities": "x"},
            {"deliveryCities": {"city": "A"}},
            {"deliveryCities": 5},
        ],
    )
    def test_delivery_cities_precisa_ser_lista(self, auth_client, payload):
        response = auth_client.put(URL, payload, format="json")
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"

    def test_mensagem_quando_nao_e_lista(self, auth_client):
        response = auth_client.put(URL, {"deliveryCities": "x"}, format="json")
        assert response.json()["message"] == "deliveryCities deve ser uma lista."

    @pytest.mark.parametrize(
        "bad_city",
        [
            city(""),
            city("   "),
            city("x" * 101),
            {"neighborhoods": []},
            {"city": "A"},
            {"city": "A", "neighborhoods": "x"},
            {"city": "A", "neighborhoods": [hood("")]},
            {"city": "A", "neighborhoods": [hood("x" * 101)]},
            {"city": "A", "neighborhoods": [{"name": "B", "deliveryFee": 1}]},
            {"city": "A", "neighborhoods": [{"name": "B", "deliveryTimeInMinutes": 1}]},
            city("A", hood("B", -1, 0)),
            city("A", hood("B", 10, -1)),
            city("A", hood("B", 10_001, 0)),
            city("A", hood("B", 10, 10_000_001)),
            city("A", hood("B", "x", 0)),
            city("A", hood("B", 1.5, 0)),
            city("A", hood("B", 10, None)),
            city("A\x00"),
            None,
            "x",
        ],
    )
    def test_validacao_nao_altera_nada(self, auth_client, store, bad_city):
        DeliveryCityFactory(store=store, name="Existente")
        response = put(auth_client, [city("Boa", hood("Ok")), bad_city])
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert list(DeliveryCity.objects.filter(store=store).values_list("name", flat=True)) == [
            "Existente"
        ]

    def test_cidade_duplicada(self, auth_client):
        response = put(auth_client, [city("São Paulo"), city("  são paulo ")])
        assert response.status_code == 400
        assert "Cidade repetido" in response.json()["message"]

    def test_bairro_duplicado_na_mesma_cidade(self, auth_client):
        response = put(auth_client, [city("A", hood("Centro"), hood(" CENTRO"))])
        assert response.status_code == 400
        assert "Bairro repetido" in response.json()["message"]

    def test_nomes_que_colidem_so_apos_o_truncamento_da_chave_dao_400(self, auth_client, store):
        # "İ".lower() tem 2 caracteres: a chave de 100 posicoes ignora o sufixo "a"/"b".
        a, b = "İ" * 60 + "a", "İ" * 60 + "b"
        response = put(auth_client, [city(a), city(b)])
        assert response.status_code == 400
        assert "Cidade repetido" in response.json()["message"]
        response = put(auth_client, [city("X", hood(a), hood(b))])
        assert response.status_code == 400
        assert "Bairro repetido" in response.json()["message"]
        assert not DeliveryCity.objects.filter(store=store).exists()

    def test_acento_diferencia_nomes_como_no_legado(self, auth_client):
        assert put(auth_client, [city("Sao Paulo"), city("São Paulo")]).status_code == 200

    def test_limites_de_quantidade(self, auth_client):
        many_cities = [city(f"C{i}") for i in range(201)]
        assert put(auth_client, many_cities).status_code == 400
        many_hoods = [city("A", *[hood(f"B{i}") for i in range(501)])]
        assert put(auth_client, many_hoods).status_code == 400
        ok = [city("A", *[hood(f"B{i}") for i in range(500)])]
        assert put(auth_client, ok).status_code == 200

    def test_corpo_nao_objeto(self, auth_client):
        assert auth_client.put(URL, [], format="json").status_code == 400


def test_substituicao_e_atomica(store):
    old = DeliveryCityFactory(store=store, name="Antiga")
    cities = [
        {
            "name": "Nova",
            "neighborhoods": [{"name": "B", "delivery_time_minutes": 1, "delivery_fee_cents": 1}],
        }
    ]
    with (
        mock.patch.object(
            DeliveryNeighborhood.objects, "bulk_create", side_effect=RuntimeError("falha")
        ),
        pytest.raises(RuntimeError),
    ):
        replace_delivery_area(store, cities)
    assert list(DeliveryCity.objects.filter(store=store).values_list("pk", flat=True)) == [old.pk]


class TestPublic:
    def test_sem_token(self, api_client, store):
        c = DeliveryCityFactory(store=store, name="São Paulo")
        DeliveryNeighborhoodFactory(
            city=c, name="Centro", delivery_time_minutes=25, delivery_fee_cents=300
        )
        response = api_client.get(PUBLIC.format(store.id))
        assert response.status_code == 200
        assert data(response) == {
            "deliveryCities": [
                {
                    "city": "São Paulo",
                    "neighborhoods": [
                        {"name": "Centro", "deliveryTimeInMinutes": 25, "deliveryFee": 300}
                    ],
                }
            ]
        }

    def test_loja_sem_area_devolve_lista_vazia(self, api_client, store):
        assert data(api_client.get(PUBLIC.format(store.id))) == {"deliveryCities": []}

    def test_nao_mistura_lojas(self, api_client, store, other_store):
        DeliveryCityFactory(store=other_store, name="Outra")
        assert data(api_client.get(PUBLIC.format(store.id))) == {"deliveryCities": []}

    def test_loja_inexistente_404(self, api_client, db):
        response = api_client.get(PUBLIC.format("00000000-0000-4000-8000-000000000000"))
        assert response.status_code == 404

    def test_token_invalido_e_ignorado(self, api_client, store):
        api_client.credentials(HTTP_AUTHORIZATION="Bearer lixo")
        assert api_client.get(PUBLIC.format(store.id)).status_code == 200

    def test_metodos_de_escrita_nao_existem(self, auth_client, store):
        assert auth_client.put(PUBLIC.format(store.id), {}, format="json").status_code == 405
