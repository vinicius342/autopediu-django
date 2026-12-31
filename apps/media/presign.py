"""URL pre-assinada (AWS Signature V4, query string) para S3/Cloudflare R2, sem SDK.

So monta e assina a URL: nenhuma chamada de rede. Referencia: "Authenticating Requests: Using
Query Parameters (AWS Signature Version 4)" da documentacao do Amazon S3.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from datetime import datetime
from urllib.parse import quote

ALGORITHM = "AWS4-HMAC-SHA256"
UNSIGNED_PAYLOAD = "UNSIGNED-PAYLOAD"


def _uri_encode(value: str, *, keep_slash: bool = False) -> str:
    # Codifica tudo menos os caracteres nao reservados (A-Z a-z 0-9 - _ . ~), como exige o S3.
    return quote(value, safe="/~" if keep_slash else "~")


def _hmac(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode(), hashlib.sha256).digest()


def _signing_key(secret_key: str, date: str, region: str, service: str) -> bytes:
    key = _hmac(f"AWS4{secret_key}".encode(), date)
    key = _hmac(key, region)
    key = _hmac(key, service)
    return _hmac(key, "aws4_request")


def presign_url(
    *,
    method: str,
    scheme: str,
    host: str,
    path: str,
    access_key: str,
    secret_key: str,
    region: str,
    now: datetime,
    expires_in: int,
    headers: Mapping[str, str] | None = None,
    service: str = "s3",
    payload_hash: str = UNSIGNED_PAYLOAD,
) -> str:
    """Devolve a URL assinada. `path` e o caminho cru (sem codificacao), comecando por "/".

    `headers` (alem de `host`, sempre assinado) entram em `X-Amz-SignedHeaders`: o cliente
    precisa enviar exatamente esses valores (ex.: `content-type`, `content-length`).
    """
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date = amz_date[:8]
    scope = f"{date}/{region}/{service}/aws4_request"

    signed = {"host": host, **{k.lower(): str(v).strip() for k, v in (headers or {}).items()}}
    names = sorted(signed)
    signed_headers = ";".join(names)
    canonical_headers = "".join(f"{name}:{signed[name]}\n" for name in names)

    query = {
        "X-Amz-Algorithm": ALGORITHM,
        "X-Amz-Credential": f"{access_key}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(expires_in),
        "X-Amz-SignedHeaders": signed_headers,
    }
    canonical_query = "&".join(
        f"{_uri_encode(k)}={_uri_encode(v)}" for k, v in sorted(query.items())
    )
    canonical_uri = _uri_encode(path, keep_slash=True)
    canonical_request = "\n".join(
        [method, canonical_uri, canonical_query, canonical_headers, signed_headers, payload_hash]
    )
    string_to_sign = "\n".join(
        [ALGORITHM, amz_date, scope, hashlib.sha256(canonical_request.encode()).hexdigest()]
    )
    signature = hmac.new(
        _signing_key(secret_key, date, region, service),
        string_to_sign.encode(),
        hashlib.sha256,
    ).hexdigest()
    return f"{scheme}://{host}{canonical_uri}?{canonical_query}&X-Amz-Signature={signature}"
