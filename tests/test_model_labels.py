"""Every saved output says which model produced it."""

import json
import unittest

from app.stage2.run import run_stage2
from tests.helpers import FakeModel, FixtureCopy
from tests.test_stage2_run import PASS1, pass2

LABEL = "fake/test-model"


class ModelLabelTests(unittest.TestCase):
    def setUp(self):
        self.fx = FixtureCopy()
        self.addCleanup(self.fx.cleanup)
        run_stage2(self.fx.episode, ask=FakeModel({"Pass1Output": [PASS1], "Pass2Output": [pass2] * 4,
                                                   "Pass3Output": [{"links": [
                                                       {"type": "continues", "source_segment": "SEG01",
                                                        "target_segment": "SEG02"}]}]}))
        self.stage2 = self.fx.episode / "stage2"

    def read(self, name):
        return json.loads((self.stage2 / name).read_text(encoding="utf-8"))

    def test_stage2_files_are_labelled(self):
        index = self.read("index.json")
        self.assertEqual(index["models_used"], [LABEL])
        self.assertEqual(index["pass3_model"], LABEL)
        self.assertTrue(all(s["model"] == LABEL for s in self.read("skeleton.json")["segments"]))
        seg2 = self.read("segments/SEG02.json")
        self.assertEqual(seg2["model"], LABEL)
        self.assertEqual(seg2["moments"][0]["model"], LABEL)


if __name__ == "__main__":
    unittest.main()
