"""Groq OpenAI-compatible chat completion adapter."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import SecretStr

from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.llm.base import (
    DEFAULT_MODEL_LIST_TIMEOUT_SECONDS,
    LLMRequest,
    LLMResponse,
    ProviderId,
    ProviderModelOption,
    execute_json_get,
    execute_json_post,
    parse_openai_chat_response,
    parse_openai_models_response,
    require_non_empty_secret,
    validate_model_id,
)


class GroqAdapter:
    def __init__(
        self,
        *,
        base_url: str = "https://api.groq.com/openai/v1",
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client

    @property
    def provider_id(self) -> ProviderId:
        return ProviderId.GROQ

    def generate(self, request: LLMRequest, api_key: SecretStr) -> LLMResponse:
        model = validate_model_id(request.model)
        raw_secret = require_non_empty_secret(api_key)
        messages: list[dict[str, str]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.user_prompt})

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": request.parameters.temperature,
            "max_tokens": request.parameters.max_tokens,
            "top_p": request.parameters.top_p,
        }
        if request.parameters.seed is not None:
            payload["seed"] = request.parameters.seed

        data, latency_ms = execute_json_post(
            provider=ProviderId.GROQ,
            url=f"{self._base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {raw_secret}",
                "Content-Type": "application/json",
            },
            payload=payload,
            timeout_seconds=request.parameters.timeout_seconds,
            raw_secret=raw_secret,
            client=self._client,
        )
        return parse_openai_chat_response(ProviderId.GROQ, model, data, latency_ms)

    def list_models(
        self,
        api_key: SecretStr | None = None,
        *,
        timeout_seconds: float = DEFAULT_MODEL_LIST_TIMEOUT_SECONDS,
    ) -> list[ProviderModelOption]:
        if api_key is None:
            raise AppError(
                ErrorCode.CREDENTIAL_MISSING,
                "Groq requires an API key to list available models",
                {"provider": ProviderId.GROQ.value},
            )
        raw_secret = require_non_empty_secret(api_key)
        data = execute_json_get(
            provider=ProviderId.GROQ,
            url=f"{self._base_url}/models",
            headers={
                "Authorization": f"Bearer {raw_secret}",
                "Accept": "application/json",
            },
            timeout_seconds=timeout_seconds,
            raw_secret=raw_secret,
            client=self._client,
        )
        return parse_openai_models_response(ProviderId.GROQ, data, skip_inactive=True)
