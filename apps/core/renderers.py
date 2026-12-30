from typing import Any

from djangorestframework_camel_case.render import CamelCaseJSONRenderer


class EnvelopeJSONRenderer(CamelCaseJSONRenderer):
    """Embrulha sucessos em {ok: true, data} e converte chaves para camelCase.

    Erros (status >= 400) ja chegam no formato {ok: false, ...} pelo exception handler.
    """

    def render(
        self,
        data: Any,
        accepted_media_type: str | None = None,
        renderer_context: dict[str, Any] | None = None,
    ) -> bytes:
        response = (renderer_context or {}).get("response")
        status_code = getattr(response, "status_code", 200)
        if status_code < 400 and status_code not in (204, 304):
            data = {"ok": True, "data": data}
        return super().render(data, accepted_media_type, renderer_context)
