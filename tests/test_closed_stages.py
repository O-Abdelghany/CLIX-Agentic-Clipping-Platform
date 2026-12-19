"""Closed stages: a closed stage keeps its saved output; its own command refuses to overwrite it
and the pipeline reuses it without calling the step."""

import json
import tempfile
import unittest
from pathlib import Path

from app.closed import StageClosed, changed_files, close, ensure_open, is_closed, main, reopen
from app.edit.run import run_edit_plan
from app.graph.pipeline import run_pipeline
from tests.test_pipeline import FakeSteps


class ClosedStageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ep = Path(self._tmp.name) / "ep"
        (self.ep / "stage1").mkdir(parents=True)
        (self.ep / "stage1" / "transcript.json").write_text("[]", encoding="utf-8")

    def write(self, rel, obj):
        path = self.ep / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj), encoding="utf-8")

    def test_close_needs_saved_files_and_can_be_opened_again(self):
        with self.assertRaises(ValueError):
            close(self.ep, "stage3-scorer")  # nothing saved yet
        with self.assertRaises(ValueError):
            close(self.ep, "stage9")
        info = close(self.ep, "stage1")
        self.assertIn("stage1/transcript.json", info["files"])
        self.assertTrue(is_closed(self.ep, "stage1"))
        self.assertEqual(changed_files(self.ep, "stage1"), [])
        (self.ep / "stage1" / "transcript.json").write_text("[1]", encoding="utf-8")
        self.assertEqual(changed_files(self.ep, "stage1"), ["stage1/transcript.json"])
        self.assertTrue(reopen(self.ep, "stage1"))
        self.assertFalse(is_closed(self.ep, "stage1"))
        self.assertEqual(main([str(self.ep), "close", "stage1"]), 0)

    def test_a_closed_stage_command_refuses_to_write(self):
        self.write("stage5/scorer/index.json", {"clips": []})
        close(self.ep, "stage5-scorer")
        with self.assertRaises(StageClosed):
            run_edit_plan(self.ep, "scorer")
        ensure_open(self.ep, "stage5-direct")  # other architecture stays open

    def test_pipeline_reuses_closed_stages_without_running_them(self):
        self.write("stage3/clips.json", {"clips": [{"clip_id": "CLIP01"}, {"clip_id": "CLIP02"}]})
        self.write("stage5/scorer/index.json", {"clips": [{"clip_id": "CLIP01"}, {"clip_id": "CLIP02"}]})
        close(self.ep, "stage3-scorer")
        close(self.ep, "stage5-scorer")
        fake = FakeSteps()
        state = run_pipeline(self.ep, "scorer", steps=fake.steps())
        self.assertEqual([c[0] for c in fake.calls], ["render"])  # no score, no stage3, no edit
        self.assertEqual((state["clips"], state["plans"], state["rendered"]), (2, 2, 2))
        self.assertEqual(len(state["skipped"]), 2)
        self.assertFalse(state["stopped"])


if __name__ == "__main__":
    unittest.main()
