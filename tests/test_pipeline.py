"""The LangGraph pipeline: Stage 2, stopping early on bad Stage 1 files."""

import unittest

from app.graph.pipeline import run_pipeline
from tests.helpers import FakeModel, FixtureCopy
from tests.test_stage2_run import PASS1, pass2


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.fx = FixtureCopy()

    def tearDown(self):
        self.fx.cleanup()

    def test_runs_stage2(self):
        fake = FakeModel({"Pass1Output": [PASS1], "Pass2Output": [pass2] * 4,
                          "Pass3Output": [{"links": []}]})
        state = run_pipeline(self.fx.episode, ask=fake)
        self.assertIs(state["stopped"], False)
        self.assertTrue((self.fx.episode / "stage2" / "index.json").is_file())
        self.assertFalse((self.fx.episode / "stage3").exists())

    def test_stops_after_stage2_when_stage1_is_broken(self):
        (self.fx.stage1 / "events.json").unlink()
        state = run_pipeline(self.fx.episode, ask=FakeModel({}))
        self.assertTrue(state["stopped"])
        self.assertFalse((self.fx.episode / "stage3").exists())


if __name__ == "__main__":
    unittest.main()
