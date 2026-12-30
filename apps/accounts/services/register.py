from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts import selectors
from apps.accounts.models import User
from apps.billing.models import Subscription
from apps.billing.services.subscription import create_trial_subscription
from apps.core.exceptions import DomainError
from apps.stores.models import Store
from apps.stores.services.profile import generate_public_slug, slugify_store_name
from apps.stores.services.settings import upsert_store_settings

logger = logging.getLogger(__name__)

EMAIL_IN_USE_MESSAGE = "Este e-mail já está cadastrado."
MAX_SLUG_ATTEMPTS = 3
EMAIL_CONSTRAINT = "uq_user_email_lower"


@dataclass(frozen=True)
class RegisteredOwner:
    user: User
    store: Store
    subscription: Subscription


def _violated_constraint(exc: IntegrityError) -> str:
    """Nome da constraint violada (PostgreSQL via psycopg); vazio se desconhecido."""
    diag = getattr(exc.__cause__, "diag", None)
    return str(getattr(diag, "constraint_name", None) or "")


def _email_in_use() -> DomainError:
    return DomainError("EMAIL_IN_USE", EMAIL_IN_USE_MESSAGE)


def _create_store(user: User, restaurant_name: str, phone: str) -> Store:
    """Cria a loja; colisao do UNIQUE do slug (corrida) tenta de novo com id novo e sufixo."""
    for attempt in range(MAX_SLUG_ATTEMPTS):
        store_id = uuid.uuid4()
        if attempt == 0:
            slug = generate_public_slug(restaurant_name, store_id)
        else:
            slug = f"{slugify_store_name(restaurant_name)}-{store_id.hex[:6]}"
        try:
            with transaction.atomic():
                return Store.objects.create(
                    id=store_id,
                    owner=user,
                    public_slug=slug,
                    restaurant_name=restaurant_name,
                    phone=phone,
                )
        except IntegrityError as exc:
            if "public_slug" not in _violated_constraint(exc):
                raise  # outra violacao (ex.: dono duplicado) nao e corrida de slug
            logger.warning("register_slug_collision", extra={"attempt": attempt + 1})
    raise RuntimeError("Nao foi possivel gerar um slug unico para a loja.")


@transaction.atomic
def register_owner(
    *, email: str, password: str, restaurant_name: str, phone: str
) -> RegisteredOwner:
    """Cadastro atomico: User + Store + StoreSettings (padroes) + Subscription em trial.

    Qualquer falha desfaz tudo. `password` ja deve ter passado pelos validadores de senha
    (o serializer faz isso). E-mail repetido (sem distinguir caixa) -> `EMAIL_IN_USE`, inclusive
    na corrida entre dois cadastros simultaneos (o UNIQUE `Lower(email)` decide).
    """
    if selectors.email_in_use(email):
        raise _email_in_use()
    try:
        with transaction.atomic():
            user = get_user_model().objects.create_user(email=email, password=password)
    except IntegrityError as exc:
        if _violated_constraint(exc) != EMAIL_CONSTRAINT:
            raise
        raise _email_in_use() from exc

    store = _create_store(user, restaurant_name, phone)
    upsert_store_settings(store, {})
    subscription = create_trial_subscription(store, timezone.localdate())
    return RegisteredOwner(user=user, store=store, subscription=subscription)
