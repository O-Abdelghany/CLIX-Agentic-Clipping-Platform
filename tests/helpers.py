"""Test helpers: copy the synthetic Stage 1 fixture and edit one file."""

import json
import shutil
import tempfile
from pathlib import Path

FIXTURE_EPISODE = Path(__file__).parent / "fixtures" / "synthetic_001"


class FixtureCopy:
    """A temporary copy of the fixture episode. Use in setUp / tearDown."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.episode = Path(self._tmp.name) / "synthetic_001"
        shutil.copytree(FIXTURE_EPISODE, self.episode)
        self.stage1 = self.episode / "stage1"

    def read(self, name):
        return json.loads((self.stage1 / name).read_text(encoding="utf-8"))

    def write(self, name, obj):
        (self.stage1 / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    def cleanup(self):
        self._tmp.cleanup()
