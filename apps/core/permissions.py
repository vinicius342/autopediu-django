from typing import Any

from rest_framework.permissions import BasePermission
from rest_framework.request import Request


class StoreOwnerPermission(BasePermission):
    """Exige usuario autenticado dono de uma loja e expoe `request.store`.

    Sem credencial valida o DRF responde 401 (envelope com a mensagem de sessao invalida);
    autenticado sem loja recebe 403. A loja NUNCA vem do corpo/URL: so de `request.user`.
    """

    message = "Esta conta não possui loja."

    def has_permission(self, request: Request, view: Any) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False
        store = getattr(user, "store", None)  # reverse OneToOne: ausente -> None
        if store is None:
            return False
        request.store = store  # type: ignore[attr-defined]
        return True
