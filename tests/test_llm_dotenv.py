"""Settings can come from a .env file (git-ignored) as well as the environment."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.llm import LLMConfig, read_env_file


class DotEnvTests(unittest.TestCase):
    def write(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / ".env"
        path.write_text(text, encoding="utf-8")
        return path

    def test_reads_values_skips_comments_and_empty(self):
        path = self.write('# comment\nGEMINI_API_KEY="abc"\nCLIX_OLLAMA_MODEL=\n\nCLIX_LLM_FALLBACK=none\n')
        self.assertEqual(read_env_file(path), {"GEMINI_API_KEY": "abc", "CLIX_LLM_FALLBACK": "none"})

    def test_missing_file_is_empty(self):
        self.assertEqual(read_env_file(Path("no/such/.env")), {})

    def test_from_env_uses_file_but_real_env_wins(self):
        path = self.write("GEMINI_API_KEY=from-file\nCLIX_GEMINI_MODEL=file-model\n")
        with mock.patch.dict(os.environ, {"CLIX_GEMINI_MODEL": "env-model"}, clear=True):
            cfg = LLMConfig.from_env(env_file=path)
        self.assertEqual(cfg.gemini_api_key, "from-file")
        self.assertEqual(cfg.gemini_model, "env-model")


if __name__ == "__main__":
    unittest.main()
