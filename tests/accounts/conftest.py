import re
from urllib.parse import parse_qs, urlparse

import pytest
from django.core import mail
from rest_framework.test import APIClient

from tests.factories import UserFactory

PASSWORD = "senha-forte-123"
NEW_PASSWORD = "outra-senha-forte-456"


def register_payload(**overrides):
    payload = {
        "email": "dono@example.com",
        "password": PASSWORD,
        "restaurantName": "Pizzaria do Zé",
        "phone": "(11) 99999-0000",
    }
    payload.update(overrides)
    return payload


def post(client: APIClient, url: str, payload=None):
    return client.post(url, {} if payload is None else payload, format="json")


def data(response):
    return response.json()["data"]


def reset_link_params(message) -> dict[str, str]:
    """uid/token do link no corpo do e-mail de redefinicao."""
    match = re.search(r"https?://\S+", message.body)
    assert match, message.body
    query = parse_qs(urlparse(match.group(0)).query)
    return {"uid": query["uid"][0], "token": query["token"][0]}


@pytest.fixture
def user(db):
    return UserFactory(email="lojista@example.com")


@pytest.fixture
def outbox():
    mail.outbox.clear()
    return mail.outbox
