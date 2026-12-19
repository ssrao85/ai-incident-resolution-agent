"""Ollama LLM access through LangChain (langchain-ollama).

The rest of the application talks to the model only through :class:`LLMClient`, which:
* checks whether Ollama is reachable and the configured model is pulled,
* asks for JSON output (Ollama ``format="json"``) and parses it defensively,
* converts connection failures and timeouts into typed exceptions so the agent graph can
  route to the documented extractive fallback instead of crashing.

Tests replace the client with a deterministic fake via :func:`set_llm_client`.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Protocol

import httpx

from app.config import cfg, get_settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Base class for LLM failures."""


class LLMUnavailableError(LLMError):
    """Ollama is not reachable or the model is not installed."""


class LLMTimeoutError(LLMError):
    """The model did not answer within LLM_TIMEOUT_SECONDS."""


class LLMOutputError(LLMError):
    """The model answered but the output could not be parsed."""


class LLMClientProtocol(Protocol):
    name: str

    def available(self) -> tuple[bool, str]: ...

    def complete_json(self, system: str, user: str) -> dict[str, Any]: ...

    def complete_text(self, system: str, messages: list[dict[str, str]]) -> str: ...


def extract_json(text: str) -> dict[str, Any]:
    """Parse the first JSON object in ``text`` (tolerates code fences and prose)."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        value = json.loads(text[start : i + 1])
                        if isinstance(value, dict):
                            return value
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    raise LLMOutputError("Model output did not contain a valid JSON object")


class OllamaLLMClient:
    """Real client backed by a local Ollama server."""

    name = "ollama"

    def __init__(self) -> None:
        self._status_cache: tuple[float, bool, str] | None = None

    # -- availability -----------------------------------------------------
    def available(self, use_cache: bool = True) -> tuple[bool, str]:
        now = time.monotonic()
        if use_cache and self._status_cache and now - self._status_cache[0] < 15:
            return self._status_cache[1], self._status_cache[2]
        ok, reason = self._probe()
        self._status_cache = (now, ok, reason)
        return ok, reason

    def _probe(self) -> tuple[bool, str]:
        base = get_settings().ollama_base_url.rstrip("/")
        model = cfg("llm_model")
        try:
            resp = httpx.get(f"{base}/api/tags", timeout=3.0)
            resp.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            return False, f"Ollama not reachable at {base} ({type(exc).__name__})"
        names = {m.get("name", "") for m in resp.json().get("models", [])}
        wanted = {model, model if ":" in model else f"{model}:latest"}
        if not names & wanted:
            return False, f"Model '{model}' is not pulled in Ollama (run: ollama pull {model})"
        return True, "ok"

    def invalidate(self) -> None:
        self._status_cache = None

    # -- calls ---------------------------------------------------------------
    def _chat(self, json_mode: bool):
        from langchain_ollama import ChatOllama

        s = get_settings()
        kwargs: dict[str, Any] = dict(
            model=cfg("llm_model"),
            base_url=s.ollama_base_url,
            temperature=float(cfg("llm_temperature")),
            num_ctx=s.llm_num_ctx,
            client_kwargs={"timeout": s.llm_timeout_seconds},
        )
        if json_mode:
            kwargs["format"] = "json"
        return ChatOllama(**kwargs)

    def _invoke(self, json_mode: bool, messages: list[tuple[str, str]]) -> str:
        ok, reason = self.available()
        if not ok:
            raise LLMUnavailableError(reason)
        started = time.monotonic()
        try:
            result = self._chat(json_mode).invoke(messages)
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise LLMTimeoutError(f"LLM did not respond within {get_settings().llm_timeout_seconds}s") from exc
        except (httpx.ConnectError, ConnectionError) as exc:
            self.invalidate()
            raise LLMUnavailableError(f"Lost connection to Ollama ({type(exc).__name__})") from exc
        except Exception as exc:  # ollama.ResponseError etc.
            if "timeout" in str(exc).lower() or "timed out" in str(exc).lower():
                raise LLMTimeoutError(str(exc)) from exc
            self.invalidate()
            raise LLMUnavailableError(f"Ollama error: {type(exc).__name__}: {str(exc)[:200]}") from exc
        logger.info("llm call model=%s json=%s duration=%.1fs", cfg("llm_model"), json_mode, time.monotonic() - started)
        content = result.content if isinstance(result.content, str) else str(result.content)
        return content

    def complete_json(self, system: str, user: str) -> dict[str, Any]:
        raw = self._invoke(True, [("system", system), ("human", user)])
        try:
            return extract_json(raw)
        except LLMOutputError:
            logger.warning("llm returned unparsable JSON, retrying once")
            raw = self._invoke(True, [("system", system), ("human", user + "\n\nReturn ONLY a valid JSON object.")])
            return extract_json(raw)

    def complete_text(self, system: str, messages: list[dict[str, str]]) -> str:
        role_map = {"user": "human", "assistant": "ai", "system": "system"}
        msgs = [("system", system)] + [(role_map.get(m["role"], "human"), m["content"]) for m in messages]
        return self._invoke(False, msgs).strip()


_client: LLMClientProtocol | None = None


def get_llm_client() -> LLMClientProtocol:
    global _client
    if _client is None:
        _client = OllamaLLMClient()
    return _client


def set_llm_client(client: LLMClientProtocol | None) -> None:
    """Override the client (tests) or reset to the default (None)."""
    global _client
    _client = client
