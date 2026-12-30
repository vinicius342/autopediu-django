from typing import Any

from djangorestframework_camel_case.parser import CamelCaseJSONParser
from rest_framework.exceptions import ParseError


class SafeCamelCaseJSONParser(CamelCaseJSONParser):
    """JSON camelCase -> snake_case; JSON aninhado demais vira 400 em vez de 500."""

    def parse(self, stream: Any, media_type: str | None = None, parser_context: Any = None) -> Any:
        try:
            return super().parse(stream, media_type, parser_context)
        except RecursionError as exc:
            raise ParseError("JSON aninhado demais.") from exc
