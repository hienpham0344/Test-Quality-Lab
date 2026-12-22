"""Google Gemini generateContent adapter (header-authenticated, zero URL secrets)."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import SecretStr

from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.llm.base import (
    DEFAULT_MODEL_LIST_TIMEOUT_SECONDS,
    MAX_LISTED_MODELS,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    ProviderId,
    ProviderModelOption,
    execute_json_get,
    execute_json_post,
    require_non_empty_secret,
    strict_int,
    validate_model_id,
)


class GeminiAdapter:
    def __init__(
        self,
        *,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client

    @property
    def provider_id(self) -> ProviderId:
        return ProviderId.GEMINI

    def generate(self, request: LLMRequest, api_key: SecretStr) -> LLMResponse:
        model = validate_model_id(request.model)
        if "/" in model or ":" in model:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Invalid Gemini model identifier",
                {"model": "Provide the model slug without slashes or colons (e.g. gemini-2.5-flash)"},
            )
        raw_secret = require_non_empty_secret(api_key)
        gen_config: dict[str, Any] = {
            "temperature": request.parameters.temperature,
            "maxOutputTokens": request.parameters.max_tokens,
            "topP": request.parameters.top_p,
        }
        if request.parameters.seed is not None:
            gen_config["seed"] = request.parameters.seed

        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": request.user_prompt}]}],
            "generationConfig": gen_config,
        }
        if request.system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": request.system_prompt}]}

        data, latency_ms = execute_json_post(
            provider=ProviderId.GEMINI,
            url=f"{self._base_url}/models/{model}:generateContent",
            headers={
                "x-goog-api-key": raw_secret,
                "Content-Type": "application/json",
            },
            payload=payload,
            timeout_seconds=request.parameters.timeout_seconds,
            raw_secret=raw_secret,
            client=self._client,
        )

        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise AppError(
                ErrorCode.PROVIDER_UPSTREAM_ERROR,
                "gemini response contained no candidates",
            )
        first: dict[str, Any] = candidates[0] if isinstance(candidates[0], dict) else {}
        raw_content = first.get("content")
        content_obj: dict[str, Any] = raw_content if isinstance(raw_content, dict) else {}
        raw_parts = content_obj.get("parts")
        parts: list[Any] = raw_parts if isinstance(raw_parts, list) else []
        texts = [p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)]
        if not texts:
            raise AppError(
                ErrorCode.PROVIDER_UPSTREAM_ERROR,
                "gemini candidate contained no text parts",
            )

        raw_usage = data.get("usageMetadata")
        usage_meta: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        prompt_tok = usage_meta.get("promptTokenCount")
        comp_tok = usage_meta.get("candidatesTokenCount")
        total_tok = usage_meta.get("totalTokenCount")
        usage = LLMUsage(
            prompt_tokens=strict_int(prompt_tok),
            completion_tokens=strict_int(comp_tok),
            total_tokens=strict_int(total_tok),
        )
        raw_finish = first.get("finishReason")
        finish_reason = raw_finish if isinstance(raw_finish, str) else None
        return LLMResponse(
            provider=ProviderId.GEMINI,
            model=model,
            content="".join(texts),
            finish_reason=finish_reason,
            usage=usage,
            latency_ms=latency_ms,
        )

    def list_models(
        self,
        api_key: SecretStr | None = None,
        *,
        timeout_seconds: float = DEFAULT_MODEL_LIST_TIMEOUT_SECONDS,
    ) -> list[ProviderModelOption]:
        if api_key is None:
            raise AppError(
                ErrorCode.CREDENTIAL_MISSING,
                "Google Gemini requires an API key to list available models",
                {"provider": ProviderId.GEMINI.value},
            )
        raw_secret = require_non_empty_secret(api_key)
        seen: dict[str, ProviderModelOption] = {}
        page_token: str | None = None
        for _ in range(5):
            params: dict[str, Any] = {"pageSize": 200}
            if page_token:
                params["pageToken"] = page_token
            data = execute_json_get(
                provider=ProviderId.GEMINI,
                url=f"{self._base_url}/models",
                headers={
                    "x-goog-api-key": raw_secret,
                    "Accept": "application/json",
                },
                params=params,
                timeout_seconds=timeout_seconds,
                raw_secret=raw_secret,
                client=self._client,
            )
            raw_models = data.get("models")
            if not isinstance(raw_models, list):
                raise AppError(
                    ErrorCode.PROVIDER_UPSTREAM_ERROR,
                    "gemini response contained invalid models list",
                )
            for item in raw_models:
                if not isinstance(item, dict):
                    continue
                methods = item.get("supportedGenerationMethods")
                if isinstance(methods, list) and "generateContent" not in methods:
                    continue
                raw_name = item.get("name")
                if not isinstance(raw_name, str):
                    continue
                slug = raw_name.removeprefix("models/").strip()
                if not slug or "/" in slug or ":" in slug:
                    continue
                try:
                    model_id = validate_model_id(slug)
                except AppError:
                    continue
                if model_id in seen:
                    continue
                display_name = item.get("displayName")
                label = (
                    display_name.strip()
                    if isinstance(display_name, str) and display_name.strip()
                    else model_id
                )
                seen[model_id] = ProviderModelOption(
                    id=model_id,
                    label=label,
                    context_length=strict_int(item.get("inputTokenLimit")),
                )
            next_token = data.get("nextPageToken")
            if not isinstance(next_token, str) or not next_token.strip():
                break
            page_token = next_token.strip()
        return sorted(seen.values(), key=lambda entry: entry.id.lower())[:MAX_LISTED_MODELS]
