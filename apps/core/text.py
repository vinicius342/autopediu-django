import re
import unicodedata


def normalize_key(value: str, max_length: int | None = None) -> str:
    """Chave de comparacao de nomes: NFC + strip + lower (sem remover acentos).

    `lower()` pode expandir o texto (ex.: "İ" vira 2 caracteres); com `max_length` a chave e
    truncada ao tamanho da coluna para nao estourar o varchar.
    """
    key = unicodedata.normalize("NFC", value).strip().lower()
    return key if max_length is None else key[:max_length]


_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def has_unstorable_chars(value: str) -> bool:
    """True se o texto tem NUL ou surrogate solto: o Postgres nao grava (viraria 500)."""
    return _UNSTORABLE.search(value) is not None


def strip_unstorable_chars(value: str) -> str:
    """Remove NUL e surrogates soltos (que o Postgres nao grava) de texto livre."""
    return _UNSTORABLE.sub("", value)
