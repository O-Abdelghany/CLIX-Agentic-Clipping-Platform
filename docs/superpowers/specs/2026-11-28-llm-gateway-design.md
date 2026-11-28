# app/llm.py: the one place that calls a model (design)

Approved by ammar on 2026-11-28 ("okay start", after the provider decision in CLAUDE.md).

## Why
CLAUDE.md: one place calls models; provider and model come from config or environment; validate all output with Pydantic, retry once, then record a stage error; never crash the job; handle rate limits. Team default is the Gemini API free tier, with local Ollama as backup.

## Approaches
- Chosen: standard library HTTP (`urllib.request`) to the Gemini REST API and the Ollama REST API. No new library (CLAUDE.md "no new library if the standard library does the job").
- Rejected: `google-genai` + `ollama` Python packages (two new dependencies for two POST requests).
- Rejected: LangChain model wrappers (heavy; LangGraph does not need them).

## Interface
- `LLMConfig` (dataclass) from `LLMConfig.from_env()`:
  - `CLIX_LLM_PROVIDER` = `gemini` (default) | `ollama`
  - `CLIX_GEMINI_MODEL` default `gemma-4-31b-it`; key from `GEMINI_API_KEY` (never in code or logs)
  - `CLIX_GEMINI_JSON_MODE` default off (Gemma on the Gemini API may not support JSON mode; turn on for Gemini models)
  - `CLIX_OLLAMA_URL` default `http://localhost:11434`; `CLIX_OLLAMA_MODEL` (no default: the tag depends on what is pulled); `CLIX_OLLAMA_NUM_CTX` default 16384
  - `CLIX_LLM_FALLBACK` = `ollama` | `none` (default `none`)
  - `CLIX_LLM_MAX_WAITS` default 5 rate-limit waits; `CLIX_LLM_TIMEOUT` default 300 s
- `call_model(prompt, schema, *, system=None, config=None) -> T` (T = the Pydantic schema). Steps: send; extract text; strip ```json fences; `schema.model_validate_json`. On invalid JSON or validation error: one retry with the error appended to the prompt. Still invalid → `LLMOutputError`.
- Rate limits and temporary server errors: HTTP 429, 500, 502, 503 or 504 → wait (no waiting when Gemini says the per-day quota is used up; after a fallback the rest of the call stays on Ollama). Wait (Gemini `retryDelay` / `Retry-After` if given, else 2, 4, 8 … s, capped 60 s) and retry, up to `max_waits`. Still limited → fall back to Ollama if configured, else `LLMRateLimitError`.
- Other HTTP or network errors → `LLMError` with status and a short message (no key in it).
- `count_tokens(text, config=None) -> int`: Gemini `countTokens` endpoint; Ollama has none, so it raises `LLMError` there (callers fall back to the estimate in `app/stage2/lines.py`).
- All errors subclass `LLMError`, so a pass can catch one type and record a stage error.
- System text: sent as a system message to Ollama; for Gemini it is put before the prompt (Gemma may not accept system instructions).

## Tests
`tests/test_llm.py` patches the single HTTP function `app.llm._post_json(url, payload, headers, timeout)` and `app.llm._sleep`. No network.
