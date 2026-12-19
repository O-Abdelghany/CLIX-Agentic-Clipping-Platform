"""app/llm.py: every model call is faked here, so tests run offline."""

import json
import unittest
from unittest import mock

from pydantic import BaseModel

from app import llm
from app.llm import (LLMConfig, LLMError, LLMOutputError, LLMRateLimitError, call_model,
                     count_tokens)


class Answer(BaseModel):
    title: str
    ids: list[str] = []


def gemini_reply(text, prompt_tokens=10):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": prompt_tokens}}


def ollama_reply(text):
    return {"message": {"role": "assistant", "content": text}, "prompt_eval_count": 10}


def rate_limited(delay="3s"):
    body = {"error": {"code": 429, "details": [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}}
    return llm.HTTPStatusError(429, json.dumps(body), {})


GEMINI = LLMConfig(provider="gemini", gemini_api_key="test-key", gemini_model="gemma-4-26b-a4b-it")
WITH_FALLBACK = LLMConfig(provider="gemini", gemini_api_key="test-key",
                          gemini_model="gemma-4-26b-a4b-it", fallback="ollama", ollama_model="small")


class CallModelTests(unittest.TestCase):
    def setUp(self):
        self.post = mock.patch.object(llm, "_post_json").start()
        self.sleep = mock.patch.object(llm, "_sleep").start()
        self.addCleanup(mock.patch.stopall)

    def test_gemini_success(self):
        self.post.return_value = gemini_reply('{"title": "قصة توصيل", "ids": ["S0411"]}')
        out = call_model("prompt", Answer, system="Answer in JSON.", config=GEMINI)
        self.assertEqual(out, Answer(title="قصة توصيل", ids=["S0411"]))
        url, payload, headers, _ = self.post.call_args.args
        self.assertIn("models/gemma-4-26b-a4b-it:generateContent", url)
        self.assertEqual(headers["x-goog-api-key"], "test-key")
        self.assertNotIn("test-key", url)
        text = payload["contents"][0]["parts"][0]["text"]
        self.assertTrue(text.startswith("Answer in JSON."))
        self.assertIn("prompt", text)
        self.assertNotIn("responseMimeType", payload.get("generationConfig", {}))

    def test_gemini_json_mode_when_enabled(self):
        self.post.return_value = gemini_reply('{"title": "x"}')
        cfg = LLMConfig(provider="gemini", gemini_api_key="k", gemini_model="gemini-flash",
                        gemini_json_mode=True)
        call_model("p", Answer, config=cfg)
        payload = self.post.call_args.args[1]
        self.assertEqual(payload["generationConfig"]["responseMimeType"], "application/json")

    def test_code_fences_stripped(self):
        self.post.return_value = gemini_reply('Here:\n```json\n{"title": "x"}\n```')
        self.assertEqual(call_model("p", Answer, config=GEMINI).title, "x")

    def test_invalid_output_retried_once_with_error(self):
        self.post.side_effect = [gemini_reply('{"ids": []}'), gemini_reply('{"title": "ok"}')]
        self.assertEqual(call_model("p", Answer, config=GEMINI).title, "ok")
        retry_text = self.post.call_args.args[1]["contents"][0]["parts"][0]["text"]
        self.assertIn("title", retry_text)  # the validation error is shown to the model

    def test_invalid_output_twice_raises(self):
        self.post.return_value = gemini_reply("not json at all")
        with self.assertRaises(LLMOutputError):
            call_model("p", Answer, config=GEMINI)
        self.assertEqual(self.post.call_count, 2)

    def test_rate_limit_waits_then_succeeds(self):
        self.post.side_effect = [rate_limited("3s"), gemini_reply('{"title": "ok"}')]
        self.assertEqual(call_model("p", Answer, config=GEMINI).title, "ok")
        self.sleep.assert_called_once_with(3.0)

    def test_rate_limit_backoff_without_hint(self):
        self.post.side_effect = [llm.HTTPStatusError(503, "busy", {}),
                                 llm.HTTPStatusError(429, "slow down", {}),
                                 gemini_reply('{"title": "ok"}')]
        call_model("p", Answer, config=GEMINI)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [2.0, 4.0])

    def test_rate_limit_gives_up(self):
        self.post.side_effect = rate_limited("1s")
        with self.assertRaises(LLMRateLimitError):
            call_model("p", Answer, config=GEMINI)
        self.assertEqual(self.sleep.call_count, GEMINI.max_waits)

    def test_rate_limit_falls_back_to_ollama(self):
        def fake(url, payload, headers, timeout):
            if "generativelanguage" in url:
                raise rate_limited("1s")
            return ollama_reply('{"title": "from ollama"}')
        self.post.side_effect = fake
        self.assertEqual(call_model("p", Answer, config=WITH_FALLBACK).title, "from ollama")

    def test_other_http_error_raises_without_key(self):
        self.post.side_effect = llm.HTTPStatusError(400, "bad request", {})
        with self.assertRaises(LLMError) as ctx:
            call_model("p", Answer, config=GEMINI)
        self.assertIn("400", str(ctx.exception))
        self.assertNotIn("test-key", str(ctx.exception))

    def test_missing_api_key(self):
        with self.assertRaisesRegex(LLMError, "GEMINI_API_KEY"):
            call_model("p", Answer, config=LLMConfig(provider="gemini", gemini_api_key=None))
        self.post.assert_not_called()

    def test_empty_candidates_is_output_error(self):
        self.post.return_value = {"candidates": [], "promptFeedback": {"blockReason": "OTHER"}}
        with self.assertRaises(LLMOutputError):
            call_model("p", Answer, config=GEMINI)

    def test_ollama_payload(self):
        self.post.return_value = ollama_reply('{"title": "x"}')
        cfg = LLMConfig(provider="ollama", ollama_model="small", ollama_num_ctx=8192)
        call_model("p", Answer, system="sys", config=cfg)
        url, payload, _, _ = self.post.call_args.args
        self.assertEqual(url, "http://localhost:11434/api/chat")
        self.assertEqual(payload["model"], "small")
        self.assertEqual(payload["format"], "json")
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["options"]["num_ctx"], 8192)
        self.assertEqual(payload["messages"][0], {"role": "system", "content": "sys"})

    def test_ollama_needs_model_name(self):
        with self.assertRaisesRegex(LLMError, "CLIX_OLLAMA_MODEL"):
            call_model("p", Answer, config=LLMConfig(provider="ollama", ollama_model=None))


class CountTokensTests(unittest.TestCase):
    def test_gemini_count_tokens(self):
        with mock.patch.object(llm, "_post_json", return_value={"totalTokens": 1234}) as post:
            self.assertEqual(count_tokens("نص", config=GEMINI), 1234)
        self.assertIn(":countTokens", post.call_args.args[0])

    def test_ollama_has_no_count(self):
        with self.assertRaises(LLMError):
            count_tokens("x", config=LLMConfig(provider="ollama", ollama_model="small"))


class ConfigTests(unittest.TestCase):
    def test_from_env(self):
        env = {"CLIX_LLM_PROVIDER": "ollama", "CLIX_OLLAMA_MODEL": "m", "CLIX_OLLAMA_NUM_CTX": "4096",
               "CLIX_LLM_FALLBACK": "none", "GEMINI_API_KEY": "k", "CLIX_GEMINI_JSON_MODE": "1"}
        with mock.patch.dict("os.environ", env, clear=True):
            cfg = LLMConfig.from_env()
        self.assertEqual((cfg.provider, cfg.ollama_model, cfg.ollama_num_ctx), ("ollama", "m", 4096))
        self.assertTrue(cfg.gemini_json_mode)
        self.assertEqual(cfg.gemini_model, "gemini-4-hydrogen")

    def test_defaults(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            cfg = LLMConfig.from_env()
        # Decided 2026-12-19: production runs free on the laptop (Ollama), no daily limits.
        self.assertEqual((cfg.provider, cfg.ollama_model), ("ollama", "gemma4:e4b"))
        self.assertIsNone(cfg.gemini_api_key)
        self.assertEqual(cfg.fallback, "none")

    def test_bad_provider(self):
        with mock.patch.dict("os.environ", {"CLIX_LLM_PROVIDER": "openai"}, clear=True):
            with self.assertRaises(LLMError):
                LLMConfig.from_env()

    def test_repr_hides_key(self):
        self.assertNotIn("test-key", repr(GEMINI))



class CheckCommandTests(unittest.TestCase):
    def test_check_command_ok(self):
        with mock.patch.object(llm, "_post_json", return_value=gemini_reply('{"ok": true}')), \
                mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k", "CLIX_LLM_PROVIDER": "gemini",
                                               "CLIX_CHECKER_PROVIDER": "gemini"}, clear=True):
            self.assertEqual(llm.main(["check"]), 0)

    def test_check_command_reports_error(self):
        # Gemini without a key: fails before any network call (Ollama may be running on this PC).
        with mock.patch.dict("os.environ", {"CLIX_LLM_PROVIDER": "gemini"}, clear=True):
            self.assertEqual(llm.main(["check"]), 1)


class RobustnessTests(unittest.TestCase):
    """Odd replies, bad settings and network problems must become LLMError, never a crash."""

    def setUp(self):
        self.post = mock.patch.object(llm, "_post_json").start()
        self.sleep = mock.patch.object(llm, "_sleep").start()
        self.addCleanup(mock.patch.stopall)

    def test_odd_gemini_replies(self):
        for reply in ([], {"candidates": [None]}, {"candidates": [{"content": {"parts": [{"text": None}]}}]},
                      {"candidates": "x"}):
            with self.subTest(reply=reply):
                self.post.return_value = reply
                with self.assertRaises(LLMOutputError):
                    call_model("p", Answer, config=GEMINI)

    def test_odd_ollama_reply(self):
        self.post.return_value = {"message": {"content": None}}
        with self.assertRaises(LLMOutputError):
            call_model("p", Answer, config=LLMConfig(provider="ollama", ollama_model="m"))

    def test_count_tokens_empty_reply_is_zero(self):
        self.post.return_value = {}
        self.assertEqual(count_tokens("", config=GEMINI), 0)

    def test_bad_number_in_env(self):
        for name, value in (("CLIX_OLLAMA_NUM_CTX", "16k"), ("CLIX_LLM_TIMEOUT", "")):
            with self.subTest(name=name), mock.patch.dict("os.environ", {name: value}, clear=True):
                with self.assertRaisesRegex(LLMError, name):
                    LLMConfig.from_env()

    def test_fallback_without_ollama_model_uses_the_default(self):
        env = {"CLIX_LLM_PROVIDER": "gemini", "CLIX_LLM_FALLBACK": "ollama"}
        with mock.patch.dict("os.environ", env, clear=True):
            self.assertEqual(LLMConfig.from_env().ollama_model, "gemma4:e4b")

    def test_fallback_with_no_ollama_model_at_all(self):
        with self.assertRaisesRegex(LLMError, "CLIX_OLLAMA_MODEL"):
            call_model("p", Answer, config=LLMConfig(provider="ollama", ollama_model=None))

    def test_check_command_bad_env_no_traceback(self):
        with mock.patch.dict("os.environ", {"CLIX_LLM_TIMEOUT": "soon"}, clear=True):
            self.assertEqual(llm.main(["check"]), 1)

    def test_fallback_is_sticky_for_the_retry(self):
        calls = []
        def fake(url, payload, headers, timeout):
            calls.append(url)
            if "generativelanguage" in url:
                raise rate_limited("1s")
            return ollama_reply('{"bad": 1}') if len(calls) <= WITH_FALLBACK.max_waits + 2                 else ollama_reply('{"title": "ok"}')
        self.post.side_effect = fake
        self.assertEqual(call_model("p", Answer, config=WITH_FALLBACK).title, "ok")
        self.assertEqual(sum("generativelanguage" in u for u in calls), WITH_FALLBACK.max_waits + 1)

    def test_daily_quota_skips_waits(self):
        body = {"error": {"code": 429, "details": [
            {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
             "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "40s"}]}}
        self.post.side_effect = llm.HTTPStatusError(429, json.dumps(body), {})
        with self.assertRaisesRegex(LLMRateLimitError, "daily"):
            call_model("p", Answer, config=GEMINI)
        self.sleep.assert_not_called()

    def test_retry_after_header_any_case_and_nan(self):
        err = llm.HTTPStatusError(429, "", {"retry-after": "30"})
        self.assertEqual(llm._retry_delay(err, 0), 30.0)
        err = llm.HTTPStatusError(429, "", {"Retry-After": "nan"})
        self.assertEqual(llm._retry_delay(err, 1), 4.0)

    def test_server_errors_500_504_are_retried(self):
        self.post.side_effect = [llm.HTTPStatusError(500, "oops", {}),
                                 llm.HTTPStatusError(504, "deadline", {}),
                                 gemini_reply('{"title": "ok"}')]
        self.assertEqual(call_model("p", Answer, config=GEMINI).title, "ok")


class PostJsonTests(unittest.TestCase):
    def test_bad_url_is_llm_error(self):
        for url in ("http//localhost:11434/api/chat", "http://local host:11434/api/chat"):
            with self.subTest(url=url):
                with self.assertRaises(LLMError):
                    llm._post_json(url, {}, {}, 1)


if __name__ == "__main__":
    unittest.main()
