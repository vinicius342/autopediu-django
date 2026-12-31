"""Hook do drf-spectacular que documenta o envelope da API.

Os serializers descrevem so o conteudo de `data`; o renderer embrulha em `{ok: true, data}` e o
exception handler devolve `{ok: false, ...}`. Aqui o schema reflete isso.
"""

from __future__ import annotations

import re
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


_PATH_PARAM = re.compile(r"\{(\w+)\}")


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.capitalize() for part in rest)


def _camelize_path_params(result: dict[str, Any]) -> None:
    """`/pizzas/{pizza_id}` -> `/pizzas/{pizzaId}` (o contrato do front e camelCase)."""
    paths: dict[str, Any] = {}
    for path, item in result.get("paths", {}).items():
        new_path = _PATH_PARAM.sub(lambda m: "{" + _camel(m.group(1)) + "}", path)
        containers = [item, *(item[m] for m in HTTP_METHODS if m in item)]
        for container in containers:
            for parameter in container.get("parameters", []):
                if parameter.get("in") == "path":
                    parameter["name"] = _camel(parameter["name"])
        paths[new_path] = item
    result["paths"] = paths


def envelope_postprocessing_hook(
    result: dict[str, Any], generator: Any, request: Any, public: bool
) -> dict[str, Any]:
    result.setdefault("components", {}).setdefault(SCHEMAS_KEY, {}).update(ERROR_COMPONENTS)
    _camelize_path_params(result)

    for path, item in result.get("paths", {}).items():
        for method in HTTP_METHODS:
            operation = item.get(method)
            if operation is None:
                continue
            responses = operation.setdefault("responses", {})
            for status, response in list(responses.items()):
                if str(status).startswith("2"):
                    _wrap_success(response)
                elif str(status)[0] in "45" and not response.get("content"):
                    # Erro declarado so com descricao (OpenApiResponse): corpo e o envelope.
                    response["content"] = {"application/json": {"schema": ERROR_REF}}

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
            if any(p.get("in") == "query" for p in operation.get("parameters", [])):
                responses.setdefault(
                    "400",
                    _error_response("Parâmetro de consulta malformado.", ERROR_REF),
                )
            if "{" in path:
                responses.setdefault("404", _error_response("Recurso não encontrado.", ERROR_REF))
            responses.setdefault("429", _error_response("Muitas requisições.", ERROR_REF))
    return result
