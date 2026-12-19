"""The current pipeline in one command (LangGraph): score -> Stage 3 -> edit plan -> render.
Every step is replaced by a fake that records it was called."""

import tempfile
import unittest
from pathlib import Path

from app.graph.pipeline import run_pipeline


class FakeSteps:
    def __init__(self, clips=2, stage3_error=None):
        self.calls = []
        self.clips = clips
        self.stage3_error = stage3_error

    def steps(self):
        def score(folder, option, config):
            self.calls.append(("score", option))
            path = Path(folder) / "stage3" / "scorer" / f"{option}_scores.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("ep,start,end,score\n")
            return str(path)

        def stage3(folder, architecture, scores):
            self.calls.append(("stage3", architecture, scores and Path(scores).name))
            if self.stage3_error:
                raise SystemExit(self.stage3_error)
            return {"clips": [{}] * self.clips, "stopped": None}

        def edit(folder, architecture, title):
            self.calls.append(("edit", architecture, title))
            return {"plans": self.clips, "stopped": None}

        def render(folder, architecture):
            self.calls.append(("render", architecture))
            return {"rendered": self.clips, "failed": 0}

        return {"score": score, "stage3": stage3, "edit": edit, "render": render}


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ep = Path(self._tmp.name) / "ep"
        (self.ep / "stage1").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_architecture_1_scores_then_builds_plans_and_renders(self):
        fake = FakeSteps()
        state = run_pipeline(self.ep, "scorer", steps=fake.steps())
        self.assertEqual([c[0] for c in fake.calls], ["score", "stage3", "edit", "render"])
        self.assertEqual(fake.calls[1], ("stage3", "scorer", "trained_scores.csv"))
        self.assertEqual(state["rendered"], 2)
        self.assertFalse(state.get("stopped"))

    def test_existing_scores_are_reused(self):
        path = self.ep / "stage3" / "scorer" / "trained_scores.csv"
        path.parent.mkdir(parents=True)
        path.write_text("ep,start,end,score\n")
        fake = FakeSteps()
        run_pipeline(self.ep, "scorer", steps=fake.steps())
        self.assertNotIn("score", [c[0] for c in fake.calls])

    def test_architecture_2_needs_no_scorer(self):
        fake = FakeSteps()
        run_pipeline(self.ep, "direct", steps=fake.steps())
        self.assertEqual(fake.calls[0], ("stage3", "direct", None))
        self.assertEqual([c[0] for c in fake.calls], ["stage3", "edit", "render"])

    def test_no_clips_stops_before_the_edit_plan(self):
        fake = FakeSteps(clips=0)
        state = run_pipeline(self.ep, "scorer", steps=fake.steps())
        self.assertEqual([c[0] for c in fake.calls], ["score", "stage3"])
        self.assertTrue(state["stopped"])
        self.assertIn("no clips", state["errors"][-1])

    def test_a_step_error_is_recorded_and_stops_the_run(self):
        fake = FakeSteps(stage3_error="no scorer windows for episode 'ep'")
        state = run_pipeline(self.ep, "scorer", steps=fake.steps())
        self.assertTrue(state["stopped"])
        self.assertIn("no scorer windows", state["errors"][-1])

    def test_render_can_be_skipped_and_title_turned_off(self):
        fake = FakeSteps()
        run_pipeline(self.ep, "scorer", title=False, render=False, steps=fake.steps())
        self.assertEqual(fake.calls[-1], ("edit", "scorer", False))

    def test_missing_stage1_stops_at_once(self):
        fake = FakeSteps()
        state = run_pipeline(Path(self._tmp.name) / "nothing", "scorer", steps=fake.steps())
        self.assertEqual(fake.calls, [])
        self.assertIn("stage1", state["errors"][0])


if __name__ == "__main__":
    unittest.main()
