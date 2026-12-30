"""Hook do drf-spectacular que documenta o envelope da API.

Os serializers descrevem so o conteudo de `data`; o renderer embrulha em `{ok: true, data}` e o
exception handler devolve `{ok: false, ...}`. Aqui o schema reflete isso.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

SCHEMAS_KEY = "schemas"
ERROR_REF = {"$ref": "#/components/schemas/ErrorResponse"}
SESSION_ERROR_REF = {"$ref": "#/components/schemas/SessionErrorResponse"}

ERROR_COMPONENTS: dict[str, Any] = {
    "ErrorResponse": {
        "type": "object",
        "description": "Envelope de erro: {ok: false, code, message, ...}.",
        "required": ["ok", "message"],
        "properties": {
            "ok": {"type": "boolean", "enum": [False]},
            "code": {
                "type": "string",
                "description": "Ex.: VALIDATION_ERROR, NOT_FOUND, RATE_LIMITED, PERMISSION_DENIED.",
            },
            "message": {"type": "string"},
            "errors": {
                "type": "object",
                "description": "So em VALIDATION_ERROR: campo -> lista de mensagens.",
                "additionalProperties": True,
            },
            "retryAfter": {"type": "integer", "description": "So em 429 (segundos)."},
        },
    },
    "SessionErrorResponse": {
        "type": "object",
        "description": "401: sessao ausente, invalida ou expirada (sem `code`).",
        "required": ["ok", "message"],
        "properties": {
            "ok": {"type": "boolean", "enum": [False]},
            "message": {"type": "string"},
        },
    },
}

HTTP_METHODS = ("get", "put", "post", "patch", "delete")


def _error_response(description: str, ref: dict[str, str]) -> dict[str, Any]:
    return {"description": description, "content": {"application/json": {"schema": ref}}}


def _wrap_success(response: dict[str, Any]) -> None:
    content = response.get("content", {}).get("application/json")
    if not content or "schema" not in content:
        return
    content["schema"] = {
        "type": "object",
        "required": ["ok", "data"],
        "properties": {
            "ok": {"type": "boolean", "enum": [True]},
            "data": deepcopy(content["schema"]),
        },
    }


def envelope_postprocessing_hook(
    result: dict[str, Any], generator: Any, request: Any, public: bool
) -> dict[str, Any]:
    result.setdefault("components", {}).setdefault(SCHEMAS_KEY, {}).update(ERROR_COMPONENTS)

    for path, item in result.get("paths", {}).items():
        for method in HTTP_METHODS:
            operation = item.get(method)
            if operation is None:
                continue
            responses = operation.setdefault("responses", {})
            for status, response in list(responses.items()):
                if str(status).startswith("2"):
                    _wrap_success(response)

            authenticated = any(operation.get("security", []))
            if "requestBody" in operation:
                responses.setdefault(
                    "400", _error_response("Validação ou JSON inválido.", ERROR_REF)
                )
            if authenticated:
                responses.setdefault(
                    "401", _error_response("Sessão inválida ou expirada.", SESSION_ERROR_REF)
                )
                responses.setdefault("403", _error_response("Conta sem loja.", ERROR_REF))
            if "{" in path:
                responses.setdefault("404", _error_response("Recurso não encontrado.", ERROR_REF))
            responses.setdefault("429", _error_response("Muitas requisições.", ERROR_REF))
    return result
