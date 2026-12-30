import unicodedata


def normalize_key(value: str, max_length: int | None = None) -> str:
    """Chave de comparacao de nomes: NFC + strip + lower (sem remover acentos).

    `lower()` pode expandir o texto (ex.: "İ" vira 2 caracteres); com `max_length` a chave e
    truncada ao tamanho da coluna para nao estourar o varchar.
    """
    key = unicodedata.normalize("NFC", value).strip().lower()
    return key if max_length is None else key[:max_length]
