"""The one door to language models.

`LLMProvider` is all the rest of the app needs: JSON out of a prompt (optionally with a PDF), or
plain text. `DefaultProvider` uses the free providers in services/llm.py (Gemini, then Groq, then
optional Claude). Tests install a `FakeProvider` with canned answers, so they never call a model.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Protocol

from ..config import get_settings
from ..services import llm

LLMError = llm.LLMError
QuotaError = llm.QuotaError


class LLMProvider(Protocol):
    name: str

    def available(self) -> bool: ...

    def generate_json(self, system: str, user: str, schema: dict, pdf: bytes | None = None, pdf_text: str = "",
                      fast: bool = False) -> tuple[dict, str]: ...

    def generate_text(self, system: str, prompt: str, max_tokens: int = 2048) -> tuple[str, str]: ...


class DefaultProvider:
    name = "default"

    def available(self) -> bool:
        return get_settings().ai_enabled

    def generate_json(self, system, user, schema, pdf=None, pdf_text="", fast=False):
        return _timed("json", lambda: llm.generate_json(system, user, schema, pdf=pdf, pdf_text=pdf_text, fast=fast))

    def generate_text(self, system, prompt, max_tokens=2048):
        return _timed("text", lambda: llm.generate_text(system, prompt, max_tokens=max_tokens))


def _timed(op: str, call: Callable[[], tuple[Any, str]]) -> tuple[Any, str]:
    """Run a model call and record (anonymously) which model answered, how long it took, and
    whether it failed. Prompts and answers are never recorded."""
    from ..services import metrics  # here, not at the top: services import this module

    start = time.monotonic()
    try:
        out = call()
    except Exception as exc:
        metrics.record("ai_call", "failed", op=op, ok=False, quota=isinstance(exc, llm.QuotaError),
                       error=type(exc).__name__, ms=int((time.monotonic() - start) * 1000))
        raise
    metrics.record("ai_call", str(out[1]), op=op, ok=True, ms=int((time.monotonic() - start) * 1000))
    return out


class FakeProvider:
    """For tests: answers come from a function of (system, user) or a fixed value. Records every call."""

    name = "fake"

    def __init__(self, json_answer: dict | Callable[[str, str], dict] | Exception | None = None, text_answer: str | Callable[[str, str], str] = "", available: bool = True):
        self.json_answer = json_answer
        self.text_answer = text_answer
        self._available = available
        self.calls: list[dict[str, Any]] = []

    def available(self) -> bool:
        return self._available

    def generate_json(self, system, user, schema, pdf=None, pdf_text="", fast=False):
        self.calls.append({"kind": "json", "system": system, "user": user, "has_pdf": pdf is not None, "fast": fast})
        a = self.json_answer
        if isinstance(a, Exception):
            raise a
        return (a(system, user) if callable(a) else (a or {})), "fake"

    def generate_text(self, system, prompt, max_tokens=2048):
        self.calls.append({"kind": "text", "system": system, "user": prompt})
        a = self.text_answer
        if isinstance(a, Exception):
            raise a
        return (a(system, prompt) if callable(a) else a), "fake"


_provider: LLMProvider = DefaultProvider()


def get_provider() -> LLMProvider:
    return _provider


def set_provider(p: LLMProvider) -> LLMProvider:
    """Swap the provider (tests). Returns the previous one so it can be restored."""
    global _provider
    old, _provider = _provider, p
    return old
