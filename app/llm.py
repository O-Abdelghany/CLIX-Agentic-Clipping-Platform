"""The only place in CLIX that calls a language model.

Provider and model come from environment variables (see LLMConfig.from_env):
the Google Gemini API free tier by default, local Ollama as the backup.

    from app.llm import call_model
    skeleton = call_model(prompt, Pass1Output, system=INSTRUCTIONS)

What call_model does for every call:
  1. Sends the prompt and reads the text answer.
  2. Checks it against the Pydantic schema. If it does not fit, asks once more
     and shows the model the error. Still wrong -> LLMOutputError.
  3. On a rate limit (HTTP 429/503) waits and tries again; after `max_waits`
     waits, switches to Ollama if CLIX_LLM_FALLBACK=ollama, else LLMRateLimitError.
All errors are LLMError, so a stage can catch one type and record a stage error
instead of crashing the whole job. The API key is never put in URLs, logs or errors.

Uses only the Python standard library for HTTP (no extra packages).
"""

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models"
PROVIDERS = ("gemini", "ollama")


# ---------------- errors ----------------

class LLMError(Exception):
    """Any problem calling a model. Stages catch this and record a stage error."""


class LLMOutputError(LLMError):
    """The model answered, but not in the required format (after one retry)."""


class LLMRateLimitError(LLMError):
    """The provider kept saying "too many requests" and no fallback worked."""


class HTTPStatusError(LLMError):
    def __init__(self, status: int, body: str, headers: dict):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status, self.body, self.headers = status, body, headers


# ---------------- config ----------------

def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


@dataclass
class LLMConfig:
    provider: str = "gemini"
    gemini_api_key: str | None = field(default=None, repr=False)  # never printed
    gemini_model: str = "gemma-4-31b-it"
    gemini_json_mode: bool = False  # Gemma on the Gemini API may not support JSON mode
    ollama_url: str = "http://localhost:11434"
    ollama_model: str | None = None  # the tag depends on what each person pulled
    ollama_num_ctx: int = 16384
    fallback: str = "none"  # "ollama" or "none"
    max_waits: int = 5
    timeout: float = 300.0

    @classmethod
    def from_env(cls) -> "LLMConfig":
        env = os.environ.get
        cfg = cls(
            provider=env("CLIX_LLM_PROVIDER", "gemini").strip().lower(),
            gemini_api_key=env("GEMINI_API_KEY") or None,
            gemini_model=env("CLIX_GEMINI_MODEL", cls.gemini_model),
            gemini_json_mode=_flag(env("CLIX_GEMINI_JSON_MODE")),
            ollama_url=env("CLIX_OLLAMA_URL", cls.ollama_url).rstrip("/"),
            ollama_model=env("CLIX_OLLAMA_MODEL") or None,
            ollama_num_ctx=int(env("CLIX_OLLAMA_NUM_CTX", cls.ollama_num_ctx)),
            fallback=env("CLIX_LLM_FALLBACK", "none").strip().lower(),
            max_waits=int(env("CLIX_LLM_MAX_WAITS", cls.max_waits)),
            timeout=float(env("CLIX_LLM_TIMEOUT", cls.timeout)),
        )
        if cfg.provider not in PROVIDERS:
            raise LLMError(f"CLIX_LLM_PROVIDER must be one of {PROVIDERS}, got {cfg.provider!r}")
        if cfg.fallback not in ("ollama", "none"):
            raise LLMError(f"CLIX_LLM_FALLBACK must be 'ollama' or 'none', got {cfg.fallback!r}")
        return cfg


# ---------------- HTTP (the one function tests replace) ----------------

def _post_json(url: str, payload: dict, headers: dict, timeout: float) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise HTTPStatusError(exc.code, body, dict(exc.headers or {})) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        host = url.split("/")[2] if "//" in url else url
        raise LLMError(f"could not reach {host}: {exc}") from None
    except json.JSONDecodeError as exc:
        raise LLMError(f"provider sent a reply that is not JSON: {exc}") from None


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


# ---------------- providers ----------------

def _gemini_text(prompt: str, system: str | None, cfg: LLMConfig) -> str:
    if not cfg.gemini_api_key:
        raise LLMError("GEMINI_API_KEY is not set. Make a free key in Google AI Studio "
                       "and set it as an environment variable.")
    # System text goes before the prompt: Gemma may not accept system instructions.
    text = f"{system}\n\n{prompt}" if system else prompt
    payload: dict = {"contents": [{"role": "user", "parts": [{"text": text}]}],
                     "generationConfig": {"temperature": 0}}
    if cfg.gemini_json_mode:
        payload["generationConfig"]["responseMimeType"] = "application/json"
    reply = _post_json(f"{GEMINI_URL}/{cfg.gemini_model}:generateContent", payload,
                       {"x-goog-api-key": cfg.gemini_api_key}, cfg.timeout)
    candidates = reply.get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
    # Skip "thought" parts some models return; keep the answer text.
    answer = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not answer.strip():
        reason = (reply.get("promptFeedback") or {}).get("blockReason") or (
            candidates[0].get("finishReason") if candidates else "no candidates")
        raise LLMOutputError(f"Gemini returned no text ({reason})")
    return answer


def _ollama_text(prompt: str, system: str | None, cfg: LLMConfig) -> str:
    if not cfg.ollama_model:
        raise LLMError("CLIX_OLLAMA_MODEL is not set (the name of a model you pulled with ollama).")
    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": prompt})
    payload = {"model": cfg.ollama_model, "messages": messages, "stream": False, "format": "json",
               "options": {"num_ctx": cfg.ollama_num_ctx, "temperature": 0}}
    reply = _post_json(f"{cfg.ollama_url}/api/chat", payload, {}, cfg.timeout)
    answer = (reply.get("message") or {}).get("content", "")
    if not answer.strip():
        raise LLMOutputError("Ollama returned no text")
    return answer


_SENDERS = {"gemini": _gemini_text, "ollama": _ollama_text}


def _retry_delay(err: HTTPStatusError, waits_so_far: int) -> float:
    """Use the provider's hint (Gemini retryDelay or Retry-After), else 2, 4, 8 ... s; max 60."""
    hint = None
    try:
        for detail in json.loads(err.body).get("error", {}).get("details", []):
            if "retryDelay" in detail:
                hint = float(str(detail["retryDelay"]).rstrip("s"))
    except (ValueError, AttributeError, TypeError):
        pass
    if hint is None:
        try:
            hint = float(err.headers.get("Retry-After"))
        except (TypeError, ValueError):
            hint = 2.0 * 2 ** waits_so_far
    return min(max(hint, 0.0), 60.0)


def _send(prompt: str, system: str | None, cfg: LLMConfig) -> str:
    """Send with rate-limit waits, then fall back to Ollama if configured."""
    waits = 0
    while True:
        try:
            return _SENDERS[cfg.provider](prompt, system, cfg)
        except HTTPStatusError as err:
            if err.status not in (429, 503):
                raise LLMError(f"{cfg.provider} request failed: HTTP {err.status}: "
                               f"{err.body[:300]}") from None
            if waits < cfg.max_waits:
                _sleep(_retry_delay(err, waits))
                waits += 1
                continue
            if cfg.fallback == "ollama" and cfg.provider != "ollama":
                return _send(prompt, system, _as_ollama(cfg))
            raise LLMRateLimitError(
                f"{cfg.provider} is still rate-limited after {waits} waits") from None


def _as_ollama(cfg: LLMConfig) -> LLMConfig:
    return LLMConfig(**{**cfg.__dict__, "provider": "ollama", "fallback": "none"})


# ---------------- public ----------------

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def _json_part(text: str) -> str:
    """Take the JSON out of ```json ... ``` fences if the model added them."""
    match = _FENCE.search(text)
    return (match.group(1) if match else text).strip()


def call_model(prompt: str, schema: type[T], *, system: str | None = None,
               config: LLMConfig | None = None) -> T:
    """Ask the model and return its answer as a validated `schema` object.

    Retries once when the answer does not fit the schema. Raises LLMError (or a subclass).
    """
    cfg = config or LLMConfig.from_env()
    attempt_prompt, last_error = prompt, ""
    for _ in range(2):
        try:
            text = _send(attempt_prompt, system, cfg)
            return schema.model_validate_json(_json_part(text))
        except ValidationError as exc:
            last_error = str(exc)
        except LLMOutputError as exc:
            last_error = str(exc)
        attempt_prompt = (f"{prompt}\n\nYour previous answer was not valid:\n{last_error[:2000]}\n"
                          "Answer again with only the JSON object, in the required format.")
    raise LLMOutputError(f"answer did not match {schema.__name__} after one retry: "
                         f"{last_error[:500]}")


def count_tokens(text: str, config: LLMConfig | None = None) -> int:
    """Real token count from the Gemini API. Ollama has no count endpoint: raises LLMError
    (use app.stage2.lines.estimate_tokens instead)."""
    cfg = config or LLMConfig.from_env()
    if cfg.provider != "gemini":
        raise LLMError("token counting is only available with the Gemini API")
    if not cfg.gemini_api_key:
        raise LLMError("GEMINI_API_KEY is not set")
    reply = _post_json(f"{GEMINI_URL}/{cfg.gemini_model}:countTokens",
                       {"contents": [{"role": "user", "parts": [{"text": text}]}]},
                       {"x-goog-api-key": cfg.gemini_api_key}, cfg.timeout)
    return int(reply["totalTokens"])


# ---------------- command line: check your setup ----------------

class _Ping(BaseModel):
    ok: bool


def main(argv: list[str]) -> int:
    """python -m app.llm check  -> sends one tiny request with your settings."""
    if argv != ["check"]:
        print("usage: python -m app.llm check")
        return 2
    try:
        cfg = LLMConfig.from_env()
        model = cfg.gemini_model if cfg.provider == "gemini" else cfg.ollama_model
        call_model('Reply with exactly this JSON: {"ok": true}', _Ping, config=cfg)
    except LLMError as exc:
        print(f"FAILED: {exc}")
        return 1
    print(f"OK: {cfg.provider} / {model} answered in the right format.")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
