from __future__ import annotations

from typing import TYPE_CHECKING

from django.contrib.auth import get_user_model
from django.db.models.functions import Lower

if TYPE_CHECKING:
    from .models import User


def get_user_by_email(email: str) -> User | None:
    """Usuario pelo e-mail, sem distinguir caixa (casa com `UniqueConstraint(Lower("email"))`)."""
    user_model = get_user_model()
    user: User | None = (
        user_model.objects.alias(email_lower=Lower("email"))
        .filter(email_lower=email.strip().lower())
        .first()
    )
    return user


def email_in_use(email: str) -> bool:
    return get_user_by_email(email) is not None
