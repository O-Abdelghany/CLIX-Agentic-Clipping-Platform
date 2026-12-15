"""After Stage 2, Ollama's model leaves the GPU so Stage 1 of the next video has all of it.
No real Ollama is called: the HTTP helper is faked."""
import unittest
from unittest import mock

from app import llm
from app.stage2 import run as stage2_run
from tests.helpers import FakeModel, FixtureCopy
from tests.test_stage2_run import PASS1, pass2


def fake_model():
    return FakeModel({"Pass1Output": [PASS1], "Pass2Output": [pass2] * 4,
                      "Pass3Output": [{"links": []}]})


def cfg(**kw):
    base = dict(provider="ollama", ollama_model="gemma4:e4b", fallback="none")
    return llm.LLMConfig(**{**base, **kw})


class UnloadOllamaTest(unittest.TestCase):
    def test_sends_keep_alive_zero_for_the_model(self):
        with mock.patch.object(llm, "_post_json", return_value={}) as post:
            self.assertTrue(llm.unload_ollama(cfg()))
        url, payload = post.call_args.args[:2]
        self.assertEqual(url, "http://localhost:11434/api/generate")
        self.assertEqual(payload, {"model": "gemma4:e4b", "keep_alive": 0})

    def test_also_when_ollama_is_only_the_backup(self):
        with mock.patch.object(llm, "_post_json", return_value={}) as post:
            self.assertTrue(llm.unload_ollama(cfg(provider="gemini", fallback="ollama")))
        post.assert_called_once()

    def test_nothing_to_do_without_ollama(self):
        with mock.patch.object(llm, "_post_json") as post:
            self.assertFalse(llm.unload_ollama(cfg(provider="gemini", ollama_model=None)))
        post.assert_not_called()

    def test_never_raises_when_ollama_is_not_running(self):
        with mock.patch.object(llm, "_post_json", side_effect=llm.LLMConnectionError("refused")):
            self.assertFalse(llm.unload_ollama(cfg()))


class Stage2UnloadsTest(unittest.TestCase):
    def setUp(self):
        self.fx = FixtureCopy()

    def tearDown(self):
        self.fx.cleanup()

    def test_unloads_after_the_real_model_ran(self):
        fake = fake_model()
        # Pretend `fake` is the real call_model: run_stage2 unloads only for the real model.
        with mock.patch.object(stage2_run, "call_model", fake), \
                mock.patch.object(stage2_run, "unload_ollama") as unload:
            stage2_run.run_stage2(self.fx.episode, ask=fake)
        unload.assert_called_once_with()

    def test_fake_models_never_touch_ollama(self):
        with mock.patch.object(stage2_run, "unload_ollama") as unload:
            stage2_run.run_stage2(self.fx.episode, ask=fake_model())
        unload.assert_not_called()


if __name__ == "__main__":
    unittest.main()
