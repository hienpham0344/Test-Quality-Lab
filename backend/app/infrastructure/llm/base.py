"""Unified LLM provider contracts, validation, and sanitized transport helpers."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.core.exceptions import AppError, ErrorCode
from app.core.logging import redact_secrets

_MODEL_ID_RE = re.compile(r"^(?=.*[A-Za-z])[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}$")


class ProviderId(StrEnum):
    GROQ = "groq"
    GEMINI = "gemini"
    OPENROUTER = "openrouter"


@dataclass(frozen=True)
class ProviderDescriptor:
    id: ProviderId
    label: str
    auth_scheme: str


PROVIDER_CATALOG: tuple[ProviderDescriptor, ...] = (
    ProviderDescriptor(ProviderId.GROQ, "Groq", "Bearer header"),
    ProviderDescriptor(ProviderId.GEMINI, "Google Gemini", "x-goog-api-key header"),
    ProviderDescriptor(ProviderId.OPENROUTER, "OpenRouter", "Bearer header"),
)


def parse_provider_id(raw: str) -> ProviderId:
    normalized = raw.strip().lower()
    try:
        return ProviderId(normalized)
    except ValueError as exc:
        raise AppError(
            ErrorCode.PROVIDER_UNSUPPORTED,
            f"Unsupported AI provider: {raw!r}",
            {"provider": "Must be one of: groq, gemini, openrouter"},
        ) from exc


def validate_model_id(raw: str) -> str:
    candidate = raw.strip()
    if (
        not candidate
        or len(candidate) > 120
        or ".." in candidate
        or redact_secrets(candidate) != candidate
        or not _MODEL_ID_RE.match(candidate)
    ):
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Invalid model identifier",
            {
                "model": (
                    "Must be 1..120 safe characters containing at least one letter, "
                    "without spaces or path traversal"
                )
            },
        )
    return candidate


def require_non_empty_secret(api_key: SecretStr) -> str:
    raw = api_key.get_secret_value().strip()
    if not raw:
        raise AppError(
            ErrorCode.CREDENTIAL_MISSING,
            "API key cannot be empty",
            {"api_key": "Required"},
        )
    return raw


def strict_int(value: Any) -> int | None:
    return value if type(value) is int else None


class GenerationParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2048, strict=True, ge=1, le=16384)
    top_p: float = Field(default=1.0, ge=0.0, le=1.0)
    seed: int | None = Field(default=None, strict=True, ge=0, le=2_147_483_647)
    timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)


@dataclass(frozen=True)
class LLMRequest:
    model: str
    user_prompt: str
    system_prompt: str | None = None
    parameters: GenerationParameters = field(default_factory=GenerationParameters)
    target_function: str | None = None


@dataclass(frozen=True)
class LLMUsage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class LLMResponse:
    provider: ProviderId
    model: str
    content: str
    finish_reason: str | None
    usage: LLMUsage
    latency_ms: int


@dataclass(frozen=True)
class ProviderModelOption:
    id: str
    label: str
    context_length: int | None = None


DEFAULT_MODEL_LIST_TIMEOUT_SECONDS = 10.0
MAX_LISTED_MODELS = 1000


class ProviderHTTPError(AppError):
    """Provider answered with an HTTP error. Keeps the status and Retry-After for classification (FR-AIC-004)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        retry_after: float | None = None,
        fields: dict[str, str] | None = None,
    ) -> None:
        super().__init__(ErrorCode.PROVIDER_UPSTREAM_ERROR, message, fields=fields)
        self.status_code = status_code
        self.retry_after = retry_after


def parse_retry_after(raw: str | None) -> float | None:
    """Accept delta seconds or an HTTP date, bounded to one day."""
    if raw is None:
        return None
    try:
        seconds = float(raw.strip())
    except ValueError:
        try:
            date = parsedate_to_datetime(raw.strip())
            if date.tzinfo is None:
                date = date.replace(tzinfo=UTC)
            seconds = max(0.0, (date - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None
    return seconds if 0 <= seconds <= 86_400 else None


class ProviderAdapter(Protocol):
    @property
    def provider_id(self) -> ProviderId: ...

    def generate(self, request: LLMRequest, api_key: SecretStr) -> LLMResponse: ...

    def list_models(
        self,
        api_key: SecretStr | None = None,
        *,
        timeout_seconds: float = DEFAULT_MODEL_LIST_TIMEOUT_SECONDS,
    ) -> list[ProviderModelOption]: ...


def execute_json_post(
    *,
    provider: ProviderId,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout_seconds: float,
    raw_secret: str,
    client: httpx.Client | None = None,
) -> tuple[dict[str, Any], int]:
    """Perform a JSON POST with secret-scrubbed error handling."""
    started = time.perf_counter()
    owns_client = client is None
    active_client = client or httpx.Client(timeout=timeout_seconds)
    try:
        response = active_client.post(url, headers=headers, json=payload, timeout=timeout_seconds)
    except httpx.HTTPError as exc:
        safe_reason = redact_secrets(str(exc), extra_secrets=[raw_secret])
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} request failed: {safe_reason}",
        ) from exc
    finally:
        if owns_client:
            active_client.close()

    latency_ms = max(0, int((time.perf_counter() - started) * 1000))
    if response.status_code >= 400:
        safe_body = redact_secrets(response.text, extra_secrets=[raw_secret])[:500]
        raise ProviderHTTPError(
            f"{provider.value} returned HTTP {response.status_code}: {safe_body}",
            status_code=response.status_code,
            retry_after=parse_retry_after(response.headers.get("Retry-After")),
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} returned malformed JSON response",
        ) from exc
    if not isinstance(data, dict):
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} returned unexpected JSON shape",
        )
    return data, latency_ms


def parse_openai_chat_response(
    provider: ProviderId,
    fallback_model: str,
    data: dict[str, Any],
    latency_ms: int,
) -> LLMResponse:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} response contained no choices",
        )
    first: dict[str, Any] = choices[0] if isinstance(choices[0], dict) else {}
    raw_msg = first.get("message")
    message: dict[str, Any] = raw_msg if isinstance(raw_msg, dict) else {}
    content = message.get("content")
    if not isinstance(content, str):
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} response message lacked text content",
        )
    raw_usage = data.get("usage")
    usage_raw: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
    prompt_tok = usage_raw.get("prompt_tokens")
    comp_tok = usage_raw.get("completion_tokens")
    total_tok = usage_raw.get("total_tokens")
    usage = LLMUsage(
        prompt_tokens=strict_int(prompt_tok),
        completion_tokens=strict_int(comp_tok),
        total_tokens=strict_int(total_tok),
    )
    raw_finish = first.get("finish_reason")
    finish_reason = raw_finish if isinstance(raw_finish, str) else None
    raw_model = data.get("model")
    model_name = raw_model if isinstance(raw_model, str) else fallback_model
    return LLMResponse(
        provider=provider,
        model=model_name,
        content=content,
        finish_reason=finish_reason,
        usage=usage,
        latency_ms=latency_ms,
    )


def execute_json_get(
    *,
    provider: ProviderId,
    url: str,
    headers: dict[str, str],
    timeout_seconds: float = DEFAULT_MODEL_LIST_TIMEOUT_SECONDS,
    raw_secret: str | None = None,
    params: dict[str, Any] | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Perform a JSON GET with secret-scrubbed error handling."""
    extra_secrets = [raw_secret] if raw_secret else []
    owns_client = client is None
    active_client = client or httpx.Client(timeout=timeout_seconds)
    try:
        response = active_client.get(
            url, headers=headers, params=params, timeout=timeout_seconds
        )
    except httpx.TimeoutException as exc:
        safe_reason = redact_secrets(str(exc), extra_secrets=extra_secrets)
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} request timed out: {safe_reason}",
            {"reason": "timeout"},
        ) from exc
    except httpx.HTTPError as exc:
        safe_reason = redact_secrets(str(exc), extra_secrets=extra_secrets)
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} request failed: {safe_reason}",
        ) from exc
    finally:
        if owns_client:
            active_client.close()

    if response.status_code >= 400:
        safe_body = redact_secrets(response.text, extra_secrets=extra_secrets)[:500]
        raise ProviderHTTPError(
            f"{provider.value} returned HTTP {response.status_code}: {safe_body}",
            status_code=response.status_code,
            retry_after=parse_retry_after(response.headers.get("Retry-After")),
            fields={"upstream_status": str(response.status_code)},
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} returned malformed JSON response",
        ) from exc
    if not isinstance(data, dict):
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} returned unexpected JSON shape",
        )
    return data


def _safe_model_id(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    try:
        return validate_model_id(raw)
    except AppError:
        return None


def parse_openai_models_response(
    provider: ProviderId,
    data: dict[str, Any],
    *,
    skip_inactive: bool = False,
) -> list[ProviderModelOption]:
    raw_models = data.get("data")
    if not isinstance(raw_models, list):
        raise AppError(
            ErrorCode.PROVIDER_UPSTREAM_ERROR,
            f"{provider.value} response contained invalid models list",
        )
    seen: dict[str, ProviderModelOption] = {}
    for item in raw_models:
        if not isinstance(item, dict):
            continue
        if skip_inactive and item.get("active") is False:
            continue
        model_id = _safe_model_id(item.get("id"))
        if not model_id or model_id in seen:
            continue
        raw_name = item.get("name")
        label = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else model_id
        context_length = strict_int(item.get("context_length"))
        if context_length is None:
            context_length = strict_int(item.get("context_window"))
        seen[model_id] = ProviderModelOption(
            id=model_id,
            label=label,
            context_length=context_length,
        )
    ordered = sorted(seen.values(), key=lambda entry: entry.id.lower())
    return ordered[:MAX_LISTED_MODELS]
