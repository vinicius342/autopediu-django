import pytest
from rest_framework.test import APIClient

CUSTOMERS = "/api/v1/public/stores/{}/customers"


@pytest.fixture
def client(relaxed_throttles) -> APIClient:
    return APIClient()


def lookup(client, store, phone):
    return client.post(
        CUSTOMERS.format(store.pk) + "/lookup", {"phoneNumber": phone}, format="json"
    )


def create(client, store, **body):
    return client.post(CUSTOMERS.format(store.pk), body, format="json")
