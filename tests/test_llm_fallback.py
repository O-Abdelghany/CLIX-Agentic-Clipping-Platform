"""Ollama takes over when the Gemini free quota ends, and every answer is labelled."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from pydantic import BaseModel

from app import llm
from app.llm import LLMConfig, LLMError, LLMRateLimitError, call_model, last_model

CFG = LLMConfig(provider="gemini", gemini_api_key="k", gemini_model="gemma-4-26b-a4b-it",
                fallback="ollama", ollama_model="gemma4:e4b")


class Answer(BaseModel):
    ok: bool


def daily_429():
    body = {"error": {"code": 429, "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
         "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}
    return llm.HTTPStatusError(429, json.dumps(body), {})


class FallbackTests(unittest.TestCase):
    def setUp(self):
        llm._exhausted.clear()
        self.addCleanup(llm._exhausted.clear)
        self.sleep = mock.patch.object(llm, "_sleep").start()
        self.addCleanup(mock.patch.stopall)
        self.calls = []

    def fake(self, gemini_error=None, ollama_error=None):
        def post(url, payload, headers, timeout):
            self.calls.append("gemini" if "generativelanguage" in url else "ollama")
            if "generativelanguage" in url:
                if gemini_error:
                    raise gemini_error
                return {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}
            if ollama_error:
                raise ollama_error
            return {"message": {"content": '{"ok": true}'}}
        mock.patch.object(llm, "_post_json", side_effect=post).start()

    def test_gemini_answer_is_labelled(self):
        self.fake()
        call_model("p", Answer, config=CFG)
        self.assertEqual(last_model(), "gemini/gemma-4-26b-a4b-it")

    def test_daily_quota_switches_for_the_rest_of_the_run(self):
        self.fake(gemini_error=daily_429())
        err = io.StringIO()
        with redirect_stderr(err):
            call_model("p", Answer, config=CFG)
            self.assertEqual(last_model(), "ollama/gemma4:e4b")
            call_model("p", Answer, config=CFG)
        self.assertEqual(self.calls, ["gemini", "ollama", "ollama"])  # no more Gemini requests
        self.assertEqual(err.getvalue().count("Switching to ollama/gemma4:e4b"), 1)
        self.sleep.assert_not_called()

    def test_backup_unreachable_stops_the_job(self):
        self.fake(gemini_error=daily_429(), ollama_error=LLMError("could not reach the model server"))
        with redirect_stderr(io.StringIO()), self.assertRaisesRegex(LLMRateLimitError, "Ollama backup failed"):
            call_model("p", Answer, config=CFG)

    def test_check_command_tests_both_models(self):
        self.fake()
        out = io.StringIO()
        with mock.patch.object(LLMConfig, "from_env", return_value=CFG), redirect_stdout(out):
            code = llm.main(["check"])
        self.assertEqual(code, 0)
        self.assertIn("OK (main): gemini/gemma-4-26b-a4b-it", out.getvalue())
        self.assertIn("OK (backup): ollama/gemma4:e4b", out.getvalue())

    def test_check_command_reports_backup_failure(self):
        self.fake(ollama_error=LLMError("could not reach the model server"))
        out = io.StringIO()
        with mock.patch.object(LLMConfig, "from_env", return_value=CFG), redirect_stdout(out):
            self.assertEqual(llm.main(["check"]), 1)
        self.assertIn("FAILED (backup)", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class ThinkingAndTimeoutTests(unittest.TestCase):
    """Gemma 4 on the Gemini API "thinks" for thousands of tokens by default (about 150 s per
    Pass 2 call on a real episode); thinkingLevel "minimal" cut it to about 12 s."""

    def setUp(self):
        llm._exhausted.clear()
        self.post = mock.patch.object(llm, "_post_json", return_value={
            "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}).start()
        self.addCleanup(mock.patch.stopall)

    def test_model_default_thinking_and_short_gemini_timeout_by_default(self):
        # Gemini 4 Hydrogen rejects "minimal", so by default no thinking level is sent.
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k", "CLIX_LLM_PROVIDER": "gemini"}, clear=True):
            cfg = LLMConfig.from_env()
        call_model("p", Answer, config=cfg)
        _, payload, _, timeout = self.post.call_args.args
        self.assertNotIn("thinkingConfig", payload["generationConfig"])
        self.assertEqual(timeout, cfg.gemini_timeout)
        self.assertLess(cfg.gemini_timeout, cfg.timeout)

    def test_minimal_thinking_for_gemma(self):
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k", "CLIX_LLM_PROVIDER": "gemini", "CLIX_GEMINI_THINKING": "minimal"},
                             clear=True):
            cfg = LLMConfig.from_env()
        call_model("p", Answer, config=cfg)
        self.assertEqual(self.post.call_args.args[1]["generationConfig"]["thinkingConfig"],
                         {"thinkingLevel": "minimal"})

    def test_thinking_setting_can_be_turned_off(self):
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k", "CLIX_LLM_PROVIDER": "gemini", "CLIX_GEMINI_THINKING": ""}, clear=True):
            cfg = LLMConfig.from_env()
        call_model("p", Answer, config=cfg)
        self.assertNotIn("thinkingConfig", self.post.call_args.args[1]["generationConfig"])

    def test_gemini_timeout_falls_back_to_ollama(self):
        def post(url, payload, headers, timeout):
            if "generativelanguage" in url:
                raise llm.LLMConnectionError("could not reach the model server: timed out")
            return {"message": {"content": '{"ok": true}'}}
        self.post.side_effect = post
        with mock.patch.object(llm, "_sleep"), redirect_stderr(io.StringIO()):
            call_model("p", Answer, config=CFG)
        self.assertEqual(last_model(), "ollama/gemma4:e4b")
