import pytest
from rest_framework_simplejwt.tokens import AccessToken

pytestmark = pytest.mark.urls("tests.urls")

MENSAGEM = "Sessão inválida ou expirada. Faça login novamente."


def test_sem_token_retorna_401_com_mensagem_exata(api_client):
    response = api_client.get("/t/protected")
    assert response.status_code == 401
    assert response.json() == {"ok": False, "message": MENSAGEM}
    assert response["WWW-Authenticate"].startswith("Bearer")


def test_token_invalido_retorna_401_com_mensagem_exata(api_client):
    api_client.credentials(HTTP_AUTHORIZATION="Bearer lixo")
    response = api_client.get("/t/protected")
    assert response.status_code == 401
    assert response.json() == {"ok": False, "message": MENSAGEM}


def test_token_valido_acessa(api_client, django_user_model):
    user = django_user_model.objects.create_user("dono@example.com", "senha-forte-123")
    token = AccessToken.for_user(user)
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    response = api_client.get("/t/protected")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "data": {"id": str(user.pk)}}
