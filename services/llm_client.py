"""Provider adapter for optional OpenAI-compatible LLM services (Milestone 2B).

Supports DeepSeek or another OpenAI-compatible chat completions endpoint via
environment variables / Streamlit secrets. Uses only Python standard-library
HTTP client; no API key is ever logged, displayed or included in errors.

Environment configuration (never commit real keys):
    LLM_API_KEY           provider API key (secret)
    LLM_BASE_URL          base URL or full /chat/completions endpoint
                          (default: https://api.deepseek.com/chat/completions)
    LLM_MODEL             model name (default: deepseek-chat)
    LLM_TIMEOUT_SECONDS   bounded request timeout (default: 30, clamp 1..120)
    LLM_ENABLED           true/false override; if unset enabled when key present
    LLM_JSON_MODE         true/false request JSON object mode (default: true)
    LLM_MAX_RETRIES       bounded transient retries (default: 1, clamp 0..2)
"""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

DEFAULT_BASE_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_TIMEOUT_SECONDS = 30.0

_TRUTHY = {"1", "true", "yes", "on", "y"}
_FALSY = {"0", "false", "no", "off", "n", ""}


class LLMError(Exception):
    """Base class for provider errors (safe messages, no credentials)."""

    code = "provider_error"
    retryable = False


class LLMUnavailableError(LLMError):
    code = "unavailable"


class LLMConfigurationError(LLMError):
    code = "configuration_error"


class LLMTimeoutError(LLMError):
    code = "timeout"
    retryable = True


class LLMAuthenticationError(LLMError):
    code = "authentication_error"


class LLMRateLimitError(LLMError):
    code = "rate_limit"
    retryable = True


class LLMProviderError(LLMError):
    code = "provider_error"
    retryable = True


class LLMMalformedResponseError(LLMError):
    code = "malformed_response"


@dataclass
class LLMConfig:
    api_key: str | None = None
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    enabled: bool = True
    json_mode: bool = True
    max_retries: int = 1
    provider_name: str = "OpenAI-compatible (DeepSeek recommended)"
    env_keys_present: dict[str, bool] = field(default_factory=dict)

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key and str(self.api_key).strip())

    @property
    def configured(self) -> bool:
        return bool(
            self.enabled
            and self.has_api_key
            and str(self.base_url or "").strip()
            and str(self.model or "").strip()
        )

    @property
    def endpoint(self) -> str:
        base = str(self.base_url or DEFAULT_BASE_URL).strip()
        if base.endswith("/chat/completions"):
            return base
        if base.endswith("/v1"):
            return base + "/chat/completions"
        return base.rstrip("/") + "/chat/completions"

    def status(self) -> dict[str, Any]:
        """Safe provider status (never includes the API key)."""

        if not self.enabled:
            state = "disabled"
            message = "External LLM provider is disabled (LLM_ENABLED=false)."
        elif not self.has_api_key:
            state = "missing_api_key"
            message = "LLM_API_KEY is not configured; deterministic fallback will be used."
        elif not str(self.base_url or "").strip() or not str(self.model or "").strip():
            state = "incomplete_configuration"
            message = "LLM_BASE_URL or LLM_MODEL is missing."
        else:
            state = "configured"
            message = "External LLM provider is configured; explicit consent is still required before any call."
        return {
            "provider": self.provider_name,
            "state": state,
            "configured": bool(self.configured),
            "enabled": bool(self.enabled),
            "api_key_configured": bool(self.has_api_key),
            "base_url": str(self.base_url or ""),
            "endpoint": self.endpoint,
            "model": str(self.model or ""),
            "timeout_seconds": float(self.timeout_seconds),
            "json_mode": bool(self.json_mode),
            "max_retries": int(self.max_retries),
            "message": message,
        }

    @classmethod
    def from_mapping(
        cls, env: Mapping[str, Any] | None = None
    ) -> "LLMConfig":
        source: Mapping[str, Any] = env if env is not None else os.environ
        api_key_raw = source.get("LLM_API_KEY")
        api_key = str(api_key_raw).strip() if api_key_raw is not None else ""
        if not api_key:
            api_key = None
        base_url = str(source.get("LLM_BASE_URL") or DEFAULT_BASE_URL).strip()
        model = str(source.get("LLM_MODEL") or DEFAULT_MODEL).strip()
        try:
            timeout = float(source.get("LLM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
        except (TypeError, ValueError):
            timeout = DEFAULT_TIMEOUT_SECONDS
        timeout = max(1.0, min(120.0, timeout))
        enabled_raw = source.get("LLM_ENABLED")
        if enabled_raw is None or str(enabled_raw).strip() == "":
            enabled = True
        else:
            enabled = str(enabled_raw).strip().lower() in _TRUTHY
        json_raw = source.get("LLM_JSON_MODE")
        if json_raw is None or str(json_raw).strip() == "":
            json_mode = True
        else:
            json_mode = str(json_raw).strip().lower() in _TRUTHY
        try:
            retries = int(source.get("LLM_MAX_RETRIES", 1))
        except (TypeError, ValueError):
            retries = 1
        retries = max(0, min(2, retries))
        return cls(
            api_key=api_key,
            base_url=base_url,
            model=model,
            timeout_seconds=timeout,
            enabled=enabled,
            json_mode=json_mode,
            max_retries=retries,
            env_keys_present={
                "LLM_API_KEY": bool(api_key),
                "LLM_BASE_URL": "LLM_BASE_URL" in source,
                "LLM_MODEL": "LLM_MODEL" in source,
                "LLM_TIMEOUT_SECONDS": "LLM_TIMEOUT_SECONDS" in source,
                "LLM_ENABLED": "LLM_ENABLED" in source,
                "LLM_JSON_MODE": "LLM_JSON_MODE" in source,
                "LLM_MAX_RETRIES": "LLM_MAX_RETRIES" in source,
            },
        )

    @classmethod
    def from_env(
        cls,
        *,
        secrets: Mapping[str, Any] | None = None,
    ) -> "LLMConfig":
        merged: dict[str, Any] = dict(os.environ)
        if secrets:
            for key in (
                "LLM_API_KEY",
                "LLM_BASE_URL",
                "LLM_MODEL",
                "LLM_TIMEOUT_SECONDS",
                "LLM_ENABLED",
                "LLM_JSON_MODE",
                "LLM_MAX_RETRIES",
            ):
                try:
                    value = secrets[key]
                except Exception:
                    value = None
                if value is not None and not str(merged.get(key, "")).strip():
                    merged[key] = value
        return cls.from_mapping(merged)


@dataclass
class LLMCompletion:
    content: str
    model: str
    usage: dict[str, Any] = field(default_factory=dict)
    provider: str = "OpenAI-compatible"


class LLMClient:
    """Minimal bounded OpenAI-compatible chat completions client."""

    def __init__(
        self,
        config: LLMConfig | None = None,
        *,
        opener: Callable[..., Any] | None = None,
        sleeper: Callable[[float], None] | None = None,
    ) -> None:
        self.config = config or LLMConfig.from_env()
        self._opener = opener or urllib.request.urlopen
        self._sleeper = sleeper or time.sleep

    def status(self) -> dict[str, Any]:
        return self.config.status()

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1600,
        timeout: float | None = None,
    ) -> LLMCompletion:
        if not self.config.configured:
            raise LLMUnavailableError(
                "LLM provider is not configured or disabled; deterministic fallback required."
            )
        if not isinstance(messages, list) or not messages:
            raise LLMConfigurationError("Messages must be a non-empty list.")
        request_timeout = (
            float(timeout)
            if timeout is not None
            else float(self.config.timeout_seconds)
        )
        request_timeout = max(1.0, min(120.0, request_timeout))

        body: dict[str, Any] = {
            "model": self.config.model,
            "messages": [
                {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
                for m in messages
            ],
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
            "stream": False,
        }
        if self.config.json_mode:
            body["response_format"] = {"type": "json_object"}
        payload = json.dumps(body).encode("utf-8")
        url = self.config.endpoint
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {self.config.api_key}",
            "User-Agent": "TRACE-Lite/2B",
        }

        attempts = int(self.config.max_retries) + 1
        last_error: LLMError | None = None
        for attempt in range(attempts):
            req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
            try:
                response = self._opener(req, timeout=request_timeout)
                raw_bytes = response.read()
                status_code = int(getattr(response, "status", 200) or 200)
                if status_code >= 400:
                    raise self._http_error(status_code)
                try:
                    decoded = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                except Exception as exc:
                    raise LLMMalformedResponseError(
                        "LLM provider returned a non-JSON HTTP response."
                    ) from exc
                choices = decoded.get("choices") if isinstance(decoded, dict) else None
                if not isinstance(choices, list) or not choices:
                    raise LLMMalformedResponseError(
                        "LLM provider response did not contain choices."
                    )
                message = choices[0].get("message") if isinstance(choices[0], dict) else None
                content = message.get("content") if isinstance(message, dict) else None
                if not isinstance(content, str):
                    raise LLMMalformedResponseError(
                        "LLM provider response did not contain message content."
                    )
                return LLMCompletion(
                    content=content,
                    model=str(decoded.get("model") or self.config.model),
                    usage=decoded.get("usage") if isinstance(decoded.get("usage"), dict) else {},
                    provider=self.config.provider_name,
                )
            except LLMError as exc:
                last_error = exc
                if not exc.retryable or attempt >= attempts - 1:
                    raise
                self._sleeper(min(0.5, 0.2 * (attempt + 1)))
            except urllib.error.HTTPError as exc:
                err = self._http_error(int(getattr(exc, "code", 500) or 500))
                last_error = err
                if not err.retryable or attempt >= attempts - 1:
                    raise err from exc
                self._sleeper(min(0.5, 0.2 * (attempt + 1)))
            except urllib.error.URLError as exc:
                reason = getattr(exc, "reason", None)
                if isinstance(reason, (socket.timeout, TimeoutError)):
                    err = LLMTimeoutError("LLM provider request timed out.")
                else:
                    err = LLMProviderError("Could not reach LLM provider endpoint.")
                last_error = err
                if not err.retryable or attempt >= attempts - 1:
                    raise err from exc
                self._sleeper(min(0.5, 0.2 * (attempt + 1)))
            except (socket.timeout, TimeoutError) as exc:
                err = LLMTimeoutError("LLM provider request timed out.")
                last_error = err
                if not err.retryable or attempt >= attempts - 1:
                    raise err from exc
                self._sleeper(min(0.5, 0.2 * (attempt + 1)))
            except LLMError:
                raise
            except Exception as exc:
                # Never leak request headers/keys in error messages.
                raise LLMProviderError(
                    f"LLM provider request failed ({type(exc).__name__})."
                ) from exc
        raise last_error or LLMProviderError("LLM provider request failed.")

    @staticmethod
    def _http_error(status_code: int) -> LLMError:
        if status_code in (401, 403):
            return LLMAuthenticationError(
                f"LLM provider rejected credentials (HTTP {status_code})."
            )
        if status_code == 429:
            return LLMRateLimitError("LLM provider rate limit reached (HTTP 429).")
        if status_code in (408, 504):
            return LLMTimeoutError(f"LLM provider timeout (HTTP {status_code}).")
        if status_code >= 500:
            return LLMProviderError(f"LLM provider unavailable (HTTP {status_code}).")
        return LLMProviderError(f"LLM provider request rejected (HTTP {status_code}).")

    def complete_json(self, messages: list[dict[str, str]], **kwargs: Any) -> str:
        return self.complete(messages, **kwargs).content
