"""app/llm.py: the Groq provider and per-role model settings. Every call is faked (offline)."""

import unittest
from unittest import mock

from pydantic import BaseModel

from app import llm
from app.llm import LLMConfig, LLMError, LLMOutputError, call_model, last_model


class Answer(BaseModel):
    ok: bool


def groq_reply(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


class GroqTests(unittest.TestCase):
    def setUp(self):
        llm._exhausted.clear()
        self.post = mock.patch.object(llm, "_post_json", return_value=groq_reply('{"ok": true}')).start()
        self.addCleanup(mock.patch.stopall)

    def test_sends_openai_style_request_with_hidden_reasoning(self):
        cfg = LLMConfig(provider="groq", groq_api_key="g-key", groq_model="qwen/qwen3.8-27b")
        self.assertTrue(call_model("p", Answer, system="sys", config=cfg).ok)
        url, payload, headers, _ = self.post.call_args.args
        self.assertEqual(url, llm.GROQ_URL)
        self.assertEqual(payload["model"], "qwen/qwen3.8-27b")
        self.assertEqual(payload["messages"][0], {"role": "system", "content": "sys"})
        self.assertEqual(payload["reasoning_format"], "hidden")
        self.assertEqual(headers, {"Authorization": "Bearer g-key"})
        self.assertEqual(last_model(), "groq/qwen/qwen3.8-27b")

    def test_reasoning_format_can_be_left_out(self):
        cfg = LLMConfig(provider="groq", groq_api_key="k", groq_reasoning_format="")
        call_model("p", Answer, config=cfg)
        self.assertNotIn("reasoning_format", self.post.call_args.args[1])

    def test_missing_key_is_a_clear_error(self):
        with self.assertRaises(LLMError):
            call_model("p", Answer, config=LLMConfig(provider="groq", groq_api_key=None))

    def test_empty_answer_is_an_output_error(self):
        self.post.return_value = groq_reply("")
        with self.assertRaises(LLMOutputError):
            call_model("p", Answer, config=LLMConfig(provider="groq", groq_api_key="k"))

    def test_rate_limit_falls_back_to_ollama(self):
        self.post.side_effect = [llm.HTTPStatusError(429, "{}", {"retry-after": "0"})] * 6 + [
            {"message": {"content": '{"ok": true}'}}]
        with mock.patch.object(llm, "_sleep"), mock.patch("sys.stderr"):
            cfg = LLMConfig(provider="groq", groq_api_key="k", fallback="ollama", ollama_model="gemma4:e4b")
            self.assertTrue(call_model("p", Answer, config=cfg).ok)
        self.assertEqual(last_model(), "ollama/gemma4:e4b")

    def test_key_is_not_in_repr(self):
        self.assertNotIn("secret-g", repr(LLMConfig(groq_api_key="secret-g")))


class RoleTests(unittest.TestCase):
    ENV = {"GEMINI_API_KEY": "k", "GROQ_API_KEY": "g", "CLIX_LLM_PROVIDER": "gemini",
           "CLIX_GEMINI_MODEL": "gemini-4-hydrogen",
           "CLIX_SCORER_GEMINI_MODEL": "gemini-3.8-flash", "CLIX_SCORER_OLLAMA_MODEL": "qwen3.5:4b",
           "CLIX_CHECKER_PROVIDER": "groq", "CLIX_CHECKER_GROQ_MODEL": "qwen/qwen3.8-27b",
           "CLIX_OLLAMA_MODEL": "gemma4:e4b"}

    def cfg(self, role=None, **extra):
        with mock.patch.dict("os.environ", {**self.ENV, **extra}, clear=True):
            return LLMConfig.from_env(env_file=None, role=role)

    def test_each_part_gets_its_own_model(self):
        self.assertEqual(llm.label(self.cfg()), "gemini/gemini-4-hydrogen")
        self.assertEqual(llm.label(self.cfg("scorer")), "gemini/gemini-3.8-flash")
        self.assertEqual(llm.label(self.cfg("checker")), "groq/qwen/qwen3.8-27b")
        self.assertEqual(self.cfg("scorer").ollama_model, "qwen3.5:4b")
        self.assertEqual(self.cfg("checker").ollama_model, "gemma4:e4b")

    def test_role_without_settings_uses_the_main_model(self):
        self.assertEqual(llm.label(self.cfg("title")), "gemini/gemini-4-hydrogen")

    def test_role_thinking(self):
        self.assertEqual(self.cfg("scorer", CLIX_SCORER_GEMINI_THINKING="low").gemini_thinking, "low")
        self.assertEqual(self.cfg("scorer", CLIX_GEMINI_THINKING="medium").gemini_thinking, "medium")

    def test_laptop_setup(self):
        # The default production setup (2026-12-19): everything on Ollama, checker on another model.
        env = {"CLIX_CHECKER_OLLAMA_MODEL": "qwen3.5:9b", "CLIX_CHECKER_OLLAMA_NUM_CTX": "8192"}
        with mock.patch.dict("os.environ", env, clear=True):
            main = LLMConfig.from_env(env_file=None)
            checker = LLMConfig.from_env(env_file=None, role="checker")
        self.assertEqual(llm.label(main), "ollama/gemma4:e4b")
        self.assertEqual(llm.label(checker), "ollama/qwen3.5:9b")
        self.assertEqual(checker.ollama_num_ctx, 8192)
        self.assertEqual(main.ollama_num_ctx, LLMConfig.ollama_num_ctx)

    def test_bad_role_provider(self):
        with self.assertRaises(LLMError):
            self.cfg("checker", CLIX_CHECKER_PROVIDER="openai")


if __name__ == "__main__":
    unittest.main()
