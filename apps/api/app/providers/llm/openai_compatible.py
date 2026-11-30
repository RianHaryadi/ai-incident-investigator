"""Minimal OpenAI-compatible chat-completions adapter.

Enabled only when ``LLM_PROVIDER=openai_compatible``. The API key is read from
the backend environment and is never logged, stored, or returned to clients.
Importing this module is safe without a key; an unconfigured provider raises a
clear :class:`ProviderUnavailableError` when an investigation actually runs.

The prompt already contains an explicit JSON output schema, so the adapter
sends ``response_format={"type": "json_object"}`` where supported and treats
the response body as untrusted raw text for backend validation.
"""

from __future__ import annotations

import httpx

from app.providers.llm.base import (
    InvestigationProvider,
    InvestigationRequest,
    InvestigationResult,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


class OpenAICompatibleProvider(InvestigationProvider):
    name = "openai_compatible"

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str,
        model: str,
        timeout_seconds: float,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self.model = model
        self._timeout = timeout_seconds

    def investigate(self, request: InvestigationRequest) -> InvestigationResult:
        if not self._api_key:
            raise ProviderUnavailableError(
                "LLM_API_KEY is not configured for the openai_compatible provider"
            )

        url = f"{self._base_url}/chat/completions"
        payload = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 4096,
            # Some OpenAI-compatible gateways (e.g. 9router) stream by
            # default and answer with SSE frames. The adapter parses a single
            # JSON document, so streaming must be turned off explicitly.
            "stream": False,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        try:
            response = httpx.post(
                url,
                json=payload,
                headers=headers,
                timeout=self._timeout,
            )
        except httpx.TimeoutException:
            raise ProviderTimeoutError("Provider request timed out") from None
        except httpx.HTTPError:
            # Deliberately no request/header details: they contain the key.
            raise ProviderResponseError("Provider request failed") from None

        if response.status_code >= 400:
            # Status code only; response bodies may echo request content.
            raise ProviderResponseError(
                f"Provider returned HTTP {response.status_code}"
            )

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise ProviderResponseError(
                "Provider response did not contain chat completion content"
            ) from None
        if not isinstance(content, str):
            raise ProviderResponseError("Provider content was not a JSON string")

        raw_usage = body.get("usage") or {}
        usage = {
            "prompt_tokens": int(raw_usage.get("prompt_tokens") or 0),
            "completion_tokens": int(raw_usage.get("completion_tokens") or 0),
        }
        return InvestigationResult(
            content=content,
            provider=self.name,
            model=self.model,
            usage=usage,
        )
