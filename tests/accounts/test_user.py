import uuid

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.db import IntegrityError, transaction

User = get_user_model()


def test_custom_user_configurado():
    assert User._meta.label == "accounts.User"
    assert User.USERNAME_FIELD == "email"


@pytest.mark.django_db
def test_cria_usuario_com_uuid_e_senha_hasheada():
    user = User.objects.create_user("Dono@Example.com", "senha-forte-123")
    assert isinstance(user.pk, uuid.UUID)
    assert user.email == "Dono@example.com"
    assert user.check_password("senha-forte-123")
    assert not user.is_staff
    assert not user.is_superuser


@pytest.mark.django_db
def test_email_duplicado_com_caixa_diferente_falha_no_banco():
    User.objects.create_user("dono@example.com", "senha-forte-123")
    with pytest.raises(IntegrityError), transaction.atomic():
        # QuerySet.create nao passa pelo manager, entao o banco e quem barra.
        User.objects.create(email="DONO@EXAMPLE.COM")


@pytest.mark.django_db
def test_email_duplicado_com_caixa_diferente_falha_via_manager():
    User.objects.create_user("dono@example.com", "senha-forte-123")
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create_user("Dono@Example.com", "outra-senha-123")


@pytest.mark.django_db
def test_validate_constraints_detecta_duplicata():
    from django.core.exceptions import ValidationError

    User.objects.create_user("dono@example.com", "senha-forte-123")
    with pytest.raises(ValidationError):
        User(email="DONO@example.com").validate_constraints()


@pytest.mark.django_db
def test_login_case_insensitive():
    User.objects.create_user("dono@example.com", "senha-forte-123")
    assert authenticate(username="DONO@example.com", password="senha-forte-123") is not None


@pytest.mark.django_db
def test_create_user_sem_email_falha():
    with pytest.raises(ValueError):
        User.objects.create_user("", "x")


@pytest.mark.django_db
def test_create_superuser():
    admin = User.objects.create_superuser("root@example.com", "senha-forte-123")
    assert admin.is_staff and admin.is_superuser
    with pytest.raises(ValueError):
        User.objects.create_superuser("r2@example.com", "x", is_staff=False)
