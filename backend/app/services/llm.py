"""One place that talks to AI providers.

Free providers are tried first, in this order:
  1. Google Gemini  (GEMINI_API_KEY)  - free tier, reads PDFs directly (works on scanned syllabi)
  2. Groq           (GROQ_API_KEY)    - free tier, fast open models, text only
  3. Claude         (ANTHROPIC_API_KEY, optional/paid)
If a provider fails (rate limit, outage, bad output) the next one is tried. If none
are configured or all fail, callers fall back to the rule-based code.
"""
from __future__ import annotations

import base64
import contextlib
import contextvars
import copy
import json
import logging
import time

import httpx

from ..config import get_settings
from . import limits

log = logging.getLogger(__name__)
settings = get_settings()

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
# Tried after GEMINI_MODEL, in order (all available on the free tier as of Nov 2026).
GEMINI_FALLBACK_MODELS = ("gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite")


class LLMError(Exception):
    pass


# A deadline (time.monotonic()) for every model call made inside `time_budget`. Chat must answer
# in seconds: when Gemini is overloaded, waiting out each model's full timeout took minutes.
_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar("llm_deadline", default=None)


@contextlib.contextmanager
def time_budget(seconds: float):
    token = _deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)


def _remaining() -> float | None:
    d = _deadline.get()
    return None if d is None else d - time.monotonic()


def _cap(timeout: float) -> float:
    """`timeout`, shortened to what's left of the budget. Raises when the budget is spent."""
    left = _remaining()
    if left is None:
        return timeout
    if left < 2.0:
        raise LLMError("out of time for this answer")
    return min(timeout, left)


class QuotaError(LLMError):
    """Every model of a provider said 'out of free quota'."""


QUOTA_MESSAGE = "The free AI limit for today has been reached. It resets daily; until then the app uses its built-in parser."


def _err(provider: str, r: httpx.Response) -> LLMError:
    """Short, readable error from an HTTP error response."""
    try:
        msg = str(r.json()["error"]["message"])[:200]
    except Exception:
        msg = r.text[:150]
    if r.status_code == 429:
        return QuotaError(f"{provider} error 429: {msg} (free daily/minute limit reached - try again later)")
    return LLMError(f"{provider} error {r.status_code}: {msg}")


def providers() -> list[str]:
    out = []
    if settings.gemini_api_key:
        out.append("gemini")
    if settings.groq_api_key:
        out.append("groq")
    if settings.anthropic_api_key:
        out.append("claude")
    return out


# ---------------------------------------------------------------- Gemini

def _gemini_schema(schema: dict) -> dict:
    """Gemini's responseSchema is an OpenAPI subset: drop keys it doesn't accept."""
    s = copy.deepcopy(schema)

    def clean(node):
        if isinstance(node, dict):
            node.pop("additionalProperties", None)
            for v in node.values():
                clean(v)
        elif isinstance(node, list):
            for v in node:
                clean(v)

    clean(s)
    return s


def _gemini(system: str, user_text: str, schema: dict | None, pdf: bytes | None, max_tokens: int) -> str:
    parts: list[dict] = []
    if pdf is not None:
        parts.append({"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(pdf).decode()}})
    parts.append({"text": user_text})
    gen: dict = {"maxOutputTokens": max_tokens, "temperature": 0.1}
    if schema is not None:
        gen["responseMimeType"] = "application/json"
        gen["responseSchema"] = _gemini_schema(schema)
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": gen,
    }
    # Free-tier quotas are per model, so if one model is busy, retired or out of quota, try the next.
    models = [settings.gemini_model] + [m for m in GEMINI_FALLBACK_MODELS if m != settings.gemini_model]
    # Reading a long PDF or writing a long structured answer (study sheets) takes a while;
    # a short chat answer should be quick.
    full = 150.0 if pdf is not None else 120.0 if schema is not None else 45.0
    last = ""
    quota_hits = 0
    for model in models:
        if _remaining() is not None and _remaining() < 2.0:
            last = last or "out of time"
            break
        wait = _cap(full)
        timeout = httpx.Timeout(wait, connect=min(15.0, wait))
        try:
            r = httpx.post(
                GEMINI_URL.format(model=model),
                headers={"x-goog-api-key": settings.gemini_api_key},
                json=body,
                timeout=timeout,
            )
        except httpx.TimeoutException:
            last = f"{model} timed out"
            log.warning("Gemini %s timed out, trying next model", model)
            continue
        if r.status_code in (404, 429, 500, 503):  # retired / out of quota / overloaded -> next model
            quota_hits += r.status_code == 429
            last = str(_err(f"Gemini ({model})", r))
            log.warning(last)
            continue
        if r.status_code != 200:
            raise _err("Gemini", r)
        data = r.json()
        cands = data.get("candidates") or []
        if not cands:
            raise LLMError(f"Gemini returned no answer: {str(data.get('promptFeedback', ''))[:200]}")
        text = "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", []) if not p.get("thought"))
        if not text.strip():
            raise LLMError(f"Gemini returned empty text (finishReason={cands[0].get('finishReason')})")
        return text
    if quota_hits == len(models):
        raise QuotaError(f"Gemini: every model is out of free quota ({last})")
    raise LLMError(f"Gemini: no model answered ({last})")


# ---------------------------------------------------------------- Groq

def _groq(system: str, user_text: str, schema: dict | None, max_tokens: int) -> str:
    sys = system
    if schema is not None:
        sys += (
            "\n\nRespond with ONLY a JSON object (no prose, no code fences) matching this JSON schema:\n"
            + json.dumps(schema)
        )
    body: dict = {
        "model": settings.groq_model,
        "messages": [{"role": "system", "content": sys}, {"role": "user", "content": user_text}],
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    if schema is not None:
        body["response_format"] = {"type": "json_object"}
    r = httpx.post(
        GROQ_URL, headers={"Authorization": f"Bearer {settings.groq_api_key}"}, json=body, timeout=_cap(120.0)
    )
    if r.status_code != 200:
        raise _err("Groq", r)
    return r.json()["choices"][0]["message"]["content"]


# ---------------------------------------------------------------- Claude (optional)

def _claude(system: str, user_text: str, schema: dict | None, pdf: bytes | None, max_tokens: int) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    content: list[dict] = []
    if pdf is not None:
        content.append(
            {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": base64.standard_b64encode(pdf).decode()}}
        )
    content.append({"type": "text", "text": user_text})
    output_config: dict = {"effort": "medium" if schema else "low"}
    if schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    with client.messages.stream(
        model=settings.anthropic_model,
        max_tokens=max(max_tokens, 16000),
        system=system,
        thinking={"type": "adaptive"},
        output_config=output_config,
        messages=[{"role": "user", "content": content}],
    ) as stream:
        resp = stream.get_final_message()
    if resp.stop_reason == "refusal":
        raise LLMError("Claude declined the request")
    return "".join(b.text for b in resp.content if b.type == "text")


# ---------------------------------------------------------------- public helpers

def _parse_json(text: str) -> dict:
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("{"):]
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise LLMError("AI response was not JSON")
    return json.loads(t[start : end + 1])


def generate_json(system: str, user_text: str, schema: dict, pdf: bytes | None = None, pdf_text: str = "") -> tuple[dict, str]:
    """Return (parsed JSON, provider name). Text-only providers get `pdf_text` instead of the PDF."""
    if limits.ai_paused():
        raise QuotaError(QUOTA_MESSAGE)
    errors: list[Exception] = []
    for p in providers():
        try:
            if p == "gemini":
                raw = _gemini(system, user_text, schema, pdf, 16384)
            elif p == "groq":
                if not pdf_text.strip():
                    raise LLMError("no selectable text for a text-only model")
                raw = _groq(system, f"<syllabus>\n{pdf_text}\n</syllabus>\n\n{user_text}", schema, 8000)
            else:
                raw = _claude(system, user_text, schema, pdf, 32000)
            return _parse_json(raw), p
        except Exception as exc:  # try the next provider
            log.warning("%s failed: %s", p, exc)
            errors.append(exc)
    _raise_all_failed(errors)


def _raise_all_failed(errors: list[Exception]):
    if not errors:
        raise LLMError("no AI provider configured")
    if all(isinstance(e, QuotaError) for e in errors):
        limits.pause_ai(300)  # stop hammering for 5 minutes
        raise QuotaError(QUOTA_MESSAGE)
    raise LLMError("; ".join(str(e) for e in errors))


def generate_text(system: str, prompt: str, max_tokens: int = 2048) -> tuple[str, str]:
    if limits.ai_paused():
        raise QuotaError(QUOTA_MESSAGE)
    errors: list[Exception] = []
    for p in providers():
        try:
            if p == "gemini":
                return _gemini(system, prompt, None, None, max_tokens).strip(), p
            if p == "groq":
                return _groq(system, prompt, None, min(max_tokens, 4000)).strip(), p
            return _claude(system, prompt, None, None, max(max_tokens, 4000)).strip(), p
        except Exception as exc:
            log.warning("%s failed: %s", p, exc)
            errors.append(exc)
    _raise_all_failed(errors)
