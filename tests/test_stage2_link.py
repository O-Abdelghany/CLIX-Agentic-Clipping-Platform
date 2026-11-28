"""Pass 3 (links) and saving/loading the episode map."""

import tempfile
import unittest
from pathlib import Path

from app.schemas.stage2 import (Entity, NeedsContext, Question, Segment, SegmentDetail, Skeleton,
                                StoredMoment, UnresolvedReference)
from app.stage2.link import run_pass3
from app.stage2.store import load_episode_map, write_stage2
from tests.helpers import FakeModel, make_data


def sid(n):
    return f"S{n:04d}"


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(30)
        s = self.data.sentences

        def seg(n, a, b, thread):
            return Segment(id=f"SEG{n:02d}", start_id=sid(a), end_id=sid(b), start=s[a - 1].start,
                           end=s[b - 1].end, title=f"title {n}", summary="sum", thread=thread, kind="main")
        self.skeleton = Skeleton(episode_id="fake", segments=[seg(1, 1, 10, "Tawseel"), seg(2, 11, 20, None),
                                                              seg(3, 21, 30, "Tawseel")])
        self.entities = [Entity(name="Karim", first_mention_id=sid(2), intro="friend")]
        moment = StoredMoment(id="SEG03-M01", segment_id="SEG03", start=s[21].start, end=s[24].end,
                              type="story", start_id=sid(22), end_id=sid(25), complete=True,
                              needs_context=[NeedsContext(phrase="that company", sentence_id=sid(22))])
        self.details = [
            SegmentDetail(segment_id="SEG01", ad=False,
                          questions=[Question(question_id=sid(5))]),
            SegmentDetail(segment_id="SEG02", ad=False),
            SegmentDetail(segment_id="SEG03", ad=False, moments=[moment],
                          unresolved_references=[UnresolvedReference(ref_id="R1", phrase="that company",
                                                                     sentence_id=sid(22))]),
        ]

    def test_links_and_points_to(self):
        reply = {"links": [
            {"type": "refers_to", "source_id": sid(22), "target_id": sid(3), "ref_id": "SEG03-R1",
             "confidence": 0.9},
            {"type": "answers", "source_id": sid(5), "target_id": sid(24), "confidence": 0.6},
            {"type": "continues", "source_segment": "SEG01", "target_segment": "SEG03", "confidence": 0.8},
            {"type": "refers_to", "source_id": sid(3), "target_id": sid(22), "confidence": 0.5},  # wrong way
        ]}
        fake = FakeModel({"Pass3Output": [reply, reply]})
        links, details, errors, model = run_pass3(self.data, self.skeleton, self.entities, self.details,
                                                  ask=fake)
        self.assertEqual(model, "fake/test-model")
        prompt = fake.prompts[0][1]
        self.assertIn("SEG03-R1", prompt)
        self.assertIn("SEG01 -> SEG03", prompt)  # same-thread candidate
        self.assertEqual(len(links), 3)  # the backwards refers_to was dropped
        self.assertTrue(errors)
        self.assertEqual(details[2].unresolved_references[0].ref_id, "SEG03-R1")
        self.assertEqual(details[2].moments[0].needs_context[0].points_to, sid(3))

    def test_nothing_to_link_skips_the_call(self):
        details = [SegmentDetail(segment_id=d.segment_id, ad=False) for d in self.details]
        skeleton = self.skeleton.model_copy(update={"segments": [s.model_copy(update={"thread": None})
                                                                 for s in self.skeleton.segments]})
        fake = FakeModel({})
        links, _, errors, _ = run_pass3(self.data, skeleton, [], details, ask=fake)
        self.assertEqual((links, errors, fake.prompts), ([], [], []))


class StoreTests(unittest.TestCase):
    def test_write_and_load(self):
        data = make_data(10)
        s = data.sentences
        skeleton = Skeleton(episode_id="fake", episode_summary="sum", segments=[
            Segment(id="SEG01", start_id=sid(1), end_id=sid(10), start=s[0].start, end=s[9].end,
                    title="قصة", summary="x", thread=None, kind="main")])
        moment = StoredMoment(id="SEG01-M01", segment_id="SEG01", start=0.0, end=4.0, type="joke",
                              start_id=sid(1), end_id=sid(1), complete=True)
        details = [SegmentDetail(segment_id="SEG01", ad=False, moments=[moment])]
        with tempfile.TemporaryDirectory() as tmp:
            episode = Path(tmp) / "ep"
            write_stage2(episode, skeleton, [], [], details, [])
            index_text = (episode / "stage2" / "index.json").read_text(encoding="utf-8")
            self.assertIn("قصة", index_text)  # Arabic kept as is, not \\u escapes
            self.assertTrue((episode / "stage2" / "segments" / "SEG01.json").is_file())
            loaded = load_episode_map(episode)
            self.assertEqual(loaded.index[0].moments, ["SEG01-M01"])
            self.assertEqual(loaded.segment("SEG01").moments[0].type, "joke")
            self.assertEqual(loaded.skeleton.episode_summary, "sum")


if __name__ == "__main__":
    unittest.main()
