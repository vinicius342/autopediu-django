"""Backend de e-mail do Django para o Resend (https://resend.com), via HTTP (httpx).

A chave vem so do ambiente (`RESEND_API_KEY`); nunca e logada. Dev usa o backend console e os
testes usam locmem.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from typing import Any

import httpx
from django.conf import settings
from django.core.mail import EmailMessage
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"
TIMEOUT = httpx.Timeout(8.0, connect=3.0)
MAX_ATTEMPTS = 2  # uma tentativa + um retry curto
RETRY_DELAY_SECONDS = 0.5


class ResendEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages: Sequence[EmailMessage]) -> int:
        sent = 0
        for message in email_messages:
            try:
                self._send(message)
            except Exception:
                # Sem destinatario/corpo no log (PII e tokens de reset).
                logger.exception("resend_send_failed")
                if not self.fail_silently:
                    raise
            else:
                sent += 1
        return sent

    @staticmethod
    def _send(message: EmailMessage) -> None:
        payload: dict[str, Any] = {
            "from": message.from_email or settings.DEFAULT_FROM_EMAIL,
            "to": list(message.to),
            "subject": message.subject,
            "text": message.body,
        }
        if message.cc:
            payload["cc"] = list(message.cc)
        if message.bcc:
            payload["bcc"] = list(message.bcc)
        if message.reply_to:
            payload["reply_to"] = list(message.reply_to)
        headers = {"Authorization": f"Bearer {settings.RESEND_API_KEY}"}
        for attempt in range(1, MAX_ATTEMPTS + 1):
            last = attempt == MAX_ATTEMPTS
            try:
                response = httpx.post(RESEND_URL, json=payload, headers=headers, timeout=TIMEOUT)
            except httpx.TransportError:  # inclui timeouts
                if last:
                    raise
            else:
                retryable = response.status_code == 429 or response.status_code >= 500
                if not (retryable and not last):
                    response.raise_for_status()
                    return
            time.sleep(RETRY_DELAY_SECONDS)
