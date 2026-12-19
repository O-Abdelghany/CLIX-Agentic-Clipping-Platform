"""The only place in CLIX that calls a language model.

Provider and model come from environment variables, or from a `.env` file in the
project folder (git-ignored; copy .env.example). Real environment variables win.
See LLMConfig.from_env.
Providers: local Ollama on the laptop (default, decided by ammar 2026-12-19: production
runs free on the laptop, no daily limits), the Google Gemini API and Groq (optional, their
free tiers allow only ~20 / ~100 requests a day, less than one episode needs).
Default models: gemma4:e4b for the builder, architecture 2, titles and the scorer LLM;
the checker uses a different model, qwen3.5:9b (CLIX_CHECKER_OLLAMA_MODEL in .env).
Each part picks its own model with a role, e.g. LLMConfig.from_env(role="checker").

    from app.llm import call_model
    skeleton = call_model(prompt, Pass1Output, system=INSTRUCTIONS)

What call_model does for every call:
  1. Sends the prompt and reads the text answer.
  2. Checks it against the Pydantic schema. If it does not fit, asks once more
     and shows the model the error. Still wrong -> LLMOutputError.
  3. On a rate limit or a temporary server error (HTTP 429, 500, 502, 503, 504) waits
     and tries again; after `max_waits` waits (or at once when the daily quota is used
     up), switches to Ollama if CLIX_LLM_FALLBACK=ollama, else LLMRateLimitError.
     Once it has switched, the rest of that call stays on Ollama. When the daily quota
     is used up, the rest of the whole run goes straight to Ollama, and a line on the
     console says so.
  4. Remembers which model answered (`last_model()`, e.g. "ollama/gemma4:e4b") so each
     stage can save that label with its output.
All errors are LLMError, so a stage can catch one type and record a stage error
instead of crashing the whole job. The API key is never put in URLs, logs or errors.

Uses only the Python standard library for HTTP (no extra packages).
"""

import http.client
import json
import math
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
PROVIDERS = ("gemini", "groq", "ollama")
RETRY_STATUSES = (429, 500, 502, 503, 504)  # rate limit or temporary server trouble


# ---------------- errors ----------------

class LLMError(Exception):
    """Any problem calling a model. Stages catch this and record a stage error."""


class LLMOutputError(LLMError):
    """The model answered, but not in the required format (after one retry)."""


class LLMRateLimitError(LLMError):
    """The provider kept saying "too many requests" and no fallback worked."""


class LLMConnectionError(LLMError):
    """The model server could not be reached or did not answer in time."""


class HTTPStatusError(LLMError):
    def __init__(self, status: int, body: str, headers: dict):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status, self.body, self.headers = status, body, headers


# ---------------- config ----------------

# The project's .env file. Tests set this to None so they never read a real key.
ENV_FILE: Path | None = Path(__file__).resolve().parent.parent / ".env"


def read_env_file(path: Path) -> dict[str, str]:
    """Read KEY=VALUE lines. Skips comments, blank lines and empty values; strips quotes."""
    values = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value:
            values[key.strip()] = value
    return values


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


@dataclass
class LLMConfig:
    provider: str = "ollama"
    gemini_api_key: str | None = field(default=None, repr=False)  # never printed
    gemini_model: str = "gemini-4-hydrogen"
    gemini_json_mode: bool = False  # Gemma on the Gemini API may not support JSON mode
    # Thinking level sent to Gemini. "" = the model's own default (Gemini 4 Hydrogen: "high").
    # Gemini 4 Hydrogen rejects "minimal"; for Gemma 4 set "minimal" (its default thinking
    # took ~150 s per Pass 2 call, "minimal" ~12 s).
    gemini_thinking: str = ""
    gemini_timeout: float = 180.0  # seconds per Gemini request; then retry / fall back
    groq_api_key: str | None = field(default=None, repr=False)  # never printed
    groq_model: str = "qwen/qwen3.8-27b"
    # Qwen on Groq thinks before answering; "hidden" returns only the answer. "" = send nothing
    # (needed for Groq models that do not take this setting, e.g. gpt-oss).
    groq_reasoning_format: str = "hidden"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str | None = "gemma4:e4b"  # pull it first: ollama pull gemma4:e4b
    ollama_num_ctx: int = 16384
    fallback: str = "none"  # "ollama" or "none"
    max_waits: int = 5
    timeout: float = 300.0

    @classmethod
    def from_env(cls, env_file: Path | None = None, role: str | None = None) -> "LLMConfig":
        """Settings from the environment, then from the .env file (ENV_FILE by default).

        `role` (e.g. "checker", "scorer") lets one part of the pipeline use its own model:
        CLIX_<ROLE>_PROVIDER, CLIX_<ROLE>_GEMINI_MODEL, CLIX_<ROLE>_GEMINI_THINKING,
        CLIX_<ROLE>_GROQ_MODEL, CLIX_<ROLE>_OLLAMA_MODEL and CLIX_<ROLE>_OLLAMA_NUM_CTX replace the usual settings
        when they are set. Everything else (keys, fallback, retries) is shared."""
        path = env_file if env_file is not None else ENV_FILE
        merged = {**(read_env_file(path) if path else {}), **os.environ}
        env = merged.get

        def number(name, kind, default):
            raw = env(name)
            if raw is None:
                return default
            try:
                return kind(raw)
            except ValueError:
                raise LLMError(f"{name} must be a number, got {raw!r}") from None

        prefix = f"CLIX_{role.upper()}_" if role else None
        cfg = cls(
            provider=env("CLIX_LLM_PROVIDER", cls.provider).strip().lower(),
            gemini_api_key=env("GEMINI_API_KEY") or None,
            gemini_model=env("CLIX_GEMINI_MODEL", cls.gemini_model),
            gemini_json_mode=_flag(env("CLIX_GEMINI_JSON_MODE")),
            gemini_thinking=env("CLIX_GEMINI_THINKING", cls.gemini_thinking).strip(),
            gemini_timeout=number("CLIX_GEMINI_TIMEOUT", float, cls.gemini_timeout),
            groq_api_key=env("GROQ_API_KEY") or None,
            groq_model=env("CLIX_GROQ_MODEL", cls.groq_model),
            groq_reasoning_format=env("CLIX_GROQ_REASONING_FORMAT", cls.groq_reasoning_format).strip(),
            ollama_url=env("CLIX_OLLAMA_URL", cls.ollama_url).rstrip("/"),
            ollama_model=env("CLIX_OLLAMA_MODEL") or cls.ollama_model,
            ollama_num_ctx=number("CLIX_OLLAMA_NUM_CTX", int, cls.ollama_num_ctx),
            fallback=env("CLIX_LLM_FALLBACK", "none").strip().lower(),
            max_waits=number("CLIX_LLM_MAX_WAITS", int, cls.max_waits),
            timeout=number("CLIX_LLM_TIMEOUT", float, cls.timeout),
        )
        if prefix:
            cfg.provider = (env(prefix + "PROVIDER") or cfg.provider).strip().lower()
            cfg.gemini_model = env(prefix + "GEMINI_MODEL") or cfg.gemini_model
            thinking = env(prefix + "GEMINI_THINKING")
            cfg.gemini_thinking = cfg.gemini_thinking if thinking is None else thinking.strip()
            cfg.groq_model = env(prefix + "GROQ_MODEL") or cfg.groq_model
            cfg.ollama_model = env(prefix + "OLLAMA_MODEL") or cfg.ollama_model
            cfg.ollama_num_ctx = number(prefix + "OLLAMA_NUM_CTX", int, cfg.ollama_num_ctx)
        if cfg.provider not in PROVIDERS:
            raise LLMError(f"CLIX_LLM_PROVIDER must be one of {PROVIDERS}, got {cfg.provider!r}")
        if cfg.fallback not in ("ollama", "none"):
            raise LLMError(f"CLIX_LLM_FALLBACK must be 'ollama' or 'none', got {cfg.fallback!r}")
        if cfg.fallback == "ollama" and not cfg.ollama_model:
            raise LLMError("CLIX_LLM_FALLBACK=ollama needs CLIX_OLLAMA_MODEL (a model you pulled)")
        return cfg


# ---------------- HTTP (the one function tests replace) ----------------

# Some providers' firewalls (Groq behind Cloudflare: HTTP 403, error 1010) refuse Python's default
# "Python-urllib" agent, so every request names a plain client instead.
USER_AGENT = "clix-pipeline/1.0"

def _post_json(url: str, payload: dict, headers: dict, timeout: float) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        request = urllib.request.Request(
            url, data=data, method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT, **headers})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        # Lower-case header names so Retry-After is found whatever its case.
        headers_out = {k.lower(): v for k, v in (exc.headers or {}).items()}
        raise HTTPStatusError(exc.code, body, headers_out) from None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LLMError(f"provider sent a reply that is not JSON: {exc}") from None
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError,
            ValueError) as exc:
        raise LLMConnectionError(f"could not reach the model server ({url}): {exc}") from None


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
    if cfg.gemini_thinking:
        payload["generationConfig"]["thinkingConfig"] = {"thinkingLevel": cfg.gemini_thinking}
    reply = _post_json(f"{GEMINI_URL}/{cfg.gemini_model}:generateContent", payload,
                       {"x-goog-api-key": cfg.gemini_api_key}, cfg.gemini_timeout)
    try:
        candidates = reply.get("candidates") or []
        first = candidates[0] if candidates else {}
        parts = (first.get("content") or {}).get("parts") or []
        # Skip "thought" parts some models return; keep the answer text.
        answer = "".join(p.get("text") or "" for p in parts if not p.get("thought"))
        reason = (reply.get("promptFeedback") or {}).get("blockReason") or (
            first.get("finishReason") or "no candidates")
    except (AttributeError, TypeError, KeyError, IndexError) as exc:
        raise LLMOutputError(f"Gemini reply has an unexpected shape: {exc}") from None
    if not answer.strip():
        raise LLMOutputError(f"Gemini returned no text ({reason})")
    return answer


def _groq_text(prompt: str, system: str | None, cfg: LLMConfig) -> str:
    """Groq's free tier (OpenAI-style chat API). Limits per model: see console.groq.com."""
    if not cfg.groq_api_key:
        raise LLMError("GROQ_API_KEY is not set. Make a free key at console.groq.com "
                       "and put it in .env.")
    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": prompt})
    payload: dict = {"model": cfg.groq_model, "messages": messages, "temperature": 0}
    if cfg.groq_reasoning_format:
        payload["reasoning_format"] = cfg.groq_reasoning_format
    reply = _post_json(GROQ_URL, payload, {"Authorization": f"Bearer {cfg.groq_api_key}"},
                       cfg.gemini_timeout)
    try:
        choices = reply.get("choices") or []
        answer = ((choices[0] if choices else {}).get("message") or {}).get("content") or ""
    except (AttributeError, TypeError, IndexError) as exc:
        raise LLMOutputError(f"Groq reply has an unexpected shape: {exc}") from None
    if not isinstance(answer, str) or not answer.strip():
        raise LLMOutputError("Groq returned no text")
    return answer


def _ollama_text(prompt: str, system: str | None, cfg: LLMConfig) -> str:
    if not cfg.ollama_model:
        raise LLMError("CLIX_OLLAMA_MODEL is not set (the name of a model you pulled with ollama).")
    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": prompt})
    payload = {"model": cfg.ollama_model, "messages": messages, "stream": False, "format": "json",
               "options": {"num_ctx": cfg.ollama_num_ctx, "temperature": 0}}
    reply = _post_json(f"{cfg.ollama_url}/api/chat", payload, {}, cfg.timeout)
    try:
        answer = (reply.get("message") or {}).get("content") or ""
    except AttributeError as exc:
        raise LLMOutputError(f"Ollama reply has an unexpected shape: {exc}") from None
    if not isinstance(answer, str) or not answer.strip():
        raise LLMOutputError("Ollama returned no text")
    return answer


_SENDERS = {"gemini": _gemini_text, "groq": _groq_text, "ollama": _ollama_text}


def _details(err: HTTPStatusError) -> list:
    try:
        details = json.loads(err.body).get("error", {}).get("details", [])
        return details if isinstance(details, list) else []
    except (ValueError, AttributeError, TypeError):
        return []


def _daily_quota_used_up(err: HTTPStatusError) -> bool:
    """Gemini says which quota was hit; waiting a minute will not fix a per-day quota."""
    for d in _details(err):
        violations = d.get("violations") if isinstance(d, dict) else None
        for v in violations if isinstance(violations, list) else []:
            if isinstance(v, dict) and "PerDay" in str(v.get("quotaId", "")):
                return True
    return False


def _retry_delay(err: HTTPStatusError, waits_so_far: int) -> float:
    """Use the provider's hint (Gemini retryDelay or Retry-After), else 2, 4, 8 ... s; max 60."""
    hint = None
    for d in _details(err):
        if isinstance(d, dict) and "retryDelay" in d:
            try:
                hint = float(str(d["retryDelay"]).rstrip("s"))
            except ValueError:
                pass
    if hint is None:
        try:
            hint = float((err.headers or {}).get("retry-after"))
        except (TypeError, ValueError):
            hint = None
    if hint is None or not math.isfinite(hint):
        hint = 2.0 * 2 ** waits_so_far
    return min(max(hint, 0.0), 60.0)


# ---------------- which model answered ----------------

_local = threading.local()  # per thread: Pass 2 workers each have their own label
_state_lock = threading.Lock()
_exhausted: set[str] = set()  # providers whose daily quota ran out during this run


def label(cfg: LLMConfig) -> str:
    model = {"gemini": cfg.gemini_model, "groq": cfg.groq_model}.get(cfg.provider, cfg.ollama_model)
    return f"{cfg.provider}/{model}"


def set_last_model(name: str | None) -> None:
    _local.label = name


def last_model() -> str | None:
    """The model that produced the last successful call_model answer in this thread."""
    return getattr(_local, "label", None)


def _announce(message: str) -> None:
    print(f"[CLIX model] {message}", file=sys.stderr, flush=True)


def _fall_back(prompt, system, cfg, why: str):
    backup = _as_ollama(cfg)
    try:
        return _send(prompt, system, backup)
    except LLMOutputError:
        raise
    except LLMError as exc:
        raise LLMRateLimitError(f"{cfg.provider}: {why}, and the Ollama backup failed: {exc}") from None


def _send(prompt: str, system: str | None, cfg: LLMConfig) -> tuple[str, LLMConfig]:
    """Send with waits on rate limits, then fall back to Ollama if configured.

    Returns the answer and the config that produced it, so a retry can stay on
    Ollama after a fallback instead of waiting for Gemini all over again.
    """
    if cfg.provider in _exhausted and cfg.fallback == "ollama":
        return _fall_back(prompt, system, cfg, "the daily free quota is used up")
    waits = 0
    while True:
        try:
            return _SENDERS[cfg.provider](prompt, system, cfg), cfg
        except LLMConnectionError as err:
            # No answer in time (or no connection): one request to the backup, if there is one.
            if cfg.fallback == "ollama" and cfg.provider != "ollama":
                _announce(f"{label(cfg)}: {err}. Using {label(_as_ollama(cfg))} for this request.")
                return _fall_back(prompt, system, cfg, "no answer in time")
            raise
        except HTTPStatusError as err:
            if err.status not in RETRY_STATUSES:
                raise LLMError(f"{cfg.provider} request failed: HTTP {err.status}: "
                               f"{err.body[:300]}") from None
            daily = err.status == 429 and _daily_quota_used_up(err)
            if not daily and waits < cfg.max_waits:
                _sleep(_retry_delay(err, waits))
                waits += 1
                continue
            why = "the daily free quota is used up" if daily else f"still failing after {waits} waits"
            if cfg.fallback == "ollama" and cfg.provider != "ollama":
                with _state_lock:
                    first_time = daily and cfg.provider not in _exhausted
                    if daily:
                        _exhausted.add(cfg.provider)
                if first_time:
                    _announce(f"{label(cfg)}: {why}. Switching to {label(_as_ollama(cfg))} "
                              "for the rest of this run.")
                elif not daily:
                    _announce(f"{label(cfg)}: {why}. Using {label(_as_ollama(cfg))} for this request.")
                return _fall_back(prompt, system, cfg, why)
            raise LLMRateLimitError(f"{cfg.provider}: {why} (HTTP {err.status})") from None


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
            text, cfg = _send(attempt_prompt, system, cfg)  # stays on Ollama after a fallback
            result = schema.model_validate_json(_json_part(text))
            set_last_model(label(cfg))
            return result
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
                       {"x-goog-api-key": cfg.gemini_api_key}, cfg.gemini_timeout)
    try:
        # proto3 JSON leaves out zero values, so an empty text gives {}.
        return int(reply.get("totalTokens", 0))
    except (AttributeError, TypeError, ValueError) as exc:
        raise LLMError(f"unexpected countTokens reply: {exc}") from None


# ---------------- command line: check your setup ----------------

class _Ping(BaseModel):
    ok: bool


def main(argv: list[str]) -> int:
    """python -m app.llm check  -> sends one tiny request to each model in your settings."""
    if argv != ["check"]:
        print("usage: python -m app.llm check")
        return 2
    if getattr(sys.stdout, "reconfigure", None):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        cfg = LLMConfig.from_env()
    except LLMError as exc:
        print(f"FAILED: {exc}")
        return 1
    checks = [("main", LLMConfig(**{**cfg.__dict__, "fallback": "none"}))]
    for role in ("scorer", "checker"):  # parts that use their own model (see from_env)
        try:
            other = LLMConfig.from_env(role=role)
        except LLMError as exc:
            print(f"FAILED ({role}): {exc}")
            return 1
        if label(other) != label(cfg):
            checks.append((role, LLMConfig(**{**other.__dict__, "fallback": "none"})))
    if cfg.fallback == "ollama" and cfg.provider != "ollama":
        checks.append(("backup", _as_ollama(cfg)))
    failed = False
    for role, c in checks:
        try:
            call_model('Reply with exactly this JSON: {"ok": true}', _Ping, config=c)
            print(f"OK ({role}): {label(c)} answered in the right format.")
        except LLMError as exc:
            print(f"FAILED ({role}): {label(c)}: {exc}")
            failed = True
    if len(checks) == 1:
        print("No backup model set (CLIX_LLM_FALLBACK=none).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
