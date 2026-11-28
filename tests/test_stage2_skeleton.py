"""Pass 1 (skeleton) in window mode, with a fake model."""

import re
import unittest

from app.llm import LLMError
from app.stage2.skeleton import run_pass1, window_end
from app.stage2.lines import short_line, estimate_tokens
from tests.helpers import FakeModel, make_data


def bounds(prompt):
    first = re.search(r"first segment starts at (S\d+)", prompt).group(1)
    last = re.search(r"last one ends at (S\d+)", prompt).group(1)
    return int(first[1:]), int(last[1:])


def sid(n):
    return f"S{n:04d}"


def seg(a, b, title="t", thread="topic", kind="main", unfinished=False):
    return {"start_id": sid(a), "end_id": sid(b), "title": title, "summary": f"{title} summary",
            "thread": thread, "kind": kind, "unfinished": unfinished}


def split_in_two(prompt, unfinished_last=True):
    a, b = bounds(prompt)
    if a == b:
        return {"segments": [seg(a, b, f"T{a}")]}
    mid = (a + b) // 2
    last_window = "This is the end of the episode" in prompt
    return {"segments": [seg(a, mid, f"T{a}"),
                         seg(mid + 1, b, f"T{mid + 1}", unfinished=unfinished_last and not last_window)],
            "entities": [{"name": "Karim", "first_mention_id": sid(a), "intro": "a friend"}],
            "episode_summary": f"part from {a}"}


class Pass1Tests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(40)
        self.line_tokens = estimate_tokens(short_line(self.data.sentences[0])) + 1

    def test_window_end_respects_budget(self):
        lines = [short_line(s) for s in self.data.sentences]
        end = window_end(lines, 0, self.line_tokens * 10)
        self.assertEqual(end, 9)
        self.assertEqual(window_end(lines, 5, 1), 5)  # always at least one line

    def test_single_window(self):
        fake = FakeModel({"Pass1Output": [{"segments": [seg(1, 20, "A"), seg(21, 40, "B", "other")],
                                           "episode_summary": "whole"}]})
        skeleton, entities, errors = run_pass1(self.data, ask=fake, window_tokens=100_000)
        self.assertEqual(errors, [])
        self.assertEqual([s.id for s in skeleton.segments], ["SEG01", "SEG02"])
        self.assertEqual(skeleton.segments[0].start, self.data.sentences[0].start)
        self.assertEqual(skeleton.segments[1].end, self.data.sentences[39].end)
        self.assertEqual(skeleton.episode_summary, "whole")
        self.assertEqual(len(fake.prompts), 1)  # no merge call for one window

    def test_windows_restart_at_unfinished_segment(self):
        fake = FakeModel({"Pass1Output": [split_in_two] * 20, "MergeOutput": [{}]})
        skeleton, _, errors = run_pass1(self.data, ask=fake, window_tokens=self.line_tokens * 12)
        self.assertEqual(errors, [])
        windows = [bounds(p) for name, p in fake.prompts if name == "Pass1Output"]
        self.assertEqual(windows[0], (1, 12))
        self.assertEqual(windows[1][0], 7)  # restarts at the unfinished segment (7..12)
        # segments cover every sentence once, in order
        ids = [(s.start_id, s.end_id) for s in skeleton.segments]
        self.assertEqual(ids[0][0], "S0001")
        self.assertEqual(ids[-1][1], "S0040")
        for (_, end), (start, _) in zip(ids, ids[1:]):
            self.assertEqual(int(start[1:]), int(end[1:]) + 1)
        self.assertEqual(fake.prompts[-1][0], "MergeOutput")

    def test_long_unfinished_topic_is_closed(self):
        def long_last(prompt):
            a, b = bounds(prompt)
            if "end of the episode" in prompt or b - a < 3:
                return {"segments": [seg(a, b)]}
            return {"segments": [seg(a, a + 1), seg(a + 2, b, unfinished=True)]}
        fake = FakeModel({"Pass1Output": [long_last] * 20, "MergeOutput": [{}]})
        run_pass1(self.data, ask=fake, window_tokens=self.line_tokens * 12)
        windows = [bounds(p) for name, p in fake.prompts if name == "Pass1Output"]
        self.assertEqual(windows[1][0], 13)  # 3..12 is over half a window, so it was closed

    def test_whole_window_unfinished_still_moves_forward(self):
        def one_unfinished(prompt):
            a, b = bounds(prompt)
            return {"segments": [seg(a, b, unfinished="end of the episode" not in prompt)]}
        fake = FakeModel({"Pass1Output": [one_unfinished] * 20, "MergeOutput": [{}]})
        skeleton, _, _ = run_pass1(self.data, ask=fake, window_tokens=self.line_tokens * 12)
        self.assertEqual(skeleton.segments[-1].end_id, "S0040")

    def test_gaps_fixed_in_code_without_retry(self):
        fake = FakeModel({"Pass1Output": [{"segments": [seg(3, 15), seg(20, 38)]}]})
        skeleton, _, errors = run_pass1(self.data, ask=fake, window_tokens=100_000)
        self.assertEqual(len(fake.prompts), 1)
        self.assertEqual([(s.start_id, s.end_id) for s in skeleton.segments],
                         [("S0001", "S0019"), ("S0020", "S0040")])
        self.assertTrue(any("fixed" in e.message for e in errors))

    def test_unknown_ids_retry_then_fallback(self):
        bad = {"segments": [seg(1, 20), {**seg(21, 40), "end_id": "S9999"}]}
        fake = FakeModel({"Pass1Output": [bad, bad]})
        skeleton, _, errors = run_pass1(self.data, ask=fake, window_tokens=100_000)
        self.assertEqual(len(fake.prompts), 2)
        self.assertIn("S9999", fake.prompts[1][1])  # the retry shows the problem
        self.assertEqual(len(skeleton.segments), 1)
        self.assertEqual((skeleton.segments[0].start_id, skeleton.segments[0].end_id), ("S0001", "S0040"))
        self.assertTrue(errors)

    def test_model_error_does_not_crash(self):
        fake = FakeModel({"Pass1Output": [LLMError("quota")]})
        skeleton, _, errors = run_pass1(self.data, ask=fake, window_tokens=100_000)
        self.assertEqual(len(skeleton.segments), 1)
        self.assertIn("quota", errors[0].message)

    def test_merge_applied(self):
        two_windows = [
            lambda p: {"segments": [seg(bounds(p)[0], bounds(p)[1], "Start", "Tawseel")],
                       "entities": [{"name": "Ahmed", "first_mention_id": sid(bounds(p)[0]), "intro": "guest"}]},
        ] + [lambda p: {"segments": [seg(bounds(p)[0], bounds(p)[1], "More", "the delivery app")],
                        "entities": [{"name": "my brother", "first_mention_id": sid(bounds(p)[0]),
                                      "intro": "his brother"}]}] * 10
        merge = {"merge_with_next": [1], "thread_aliases": [{"alias": "the delivery app", "canonical": "Tawseel"}],
                 "entity_aliases": [{"alias": "my brother", "canonical": "Ahmed"}],
                 "episode_summary": "all"}
        fake = FakeModel({"Pass1Output": two_windows, "MergeOutput": [merge]})
        skeleton, entities, errors = run_pass1(self.data, ask=fake, window_tokens=self.line_tokens * 20)
        self.assertEqual(skeleton.segments[0].start_id, "S0001")
        self.assertEqual(skeleton.segments[0].end_id, "S0040")
        self.assertEqual({s.thread for s in skeleton.segments}, {"Tawseel"})
        self.assertEqual([e.name for e in entities], ["Ahmed"])
        self.assertEqual(skeleton.episode_summary, "all")

    def test_bad_merge_numbers_ignored(self):
        fake = FakeModel({"Pass1Output": [split_in_two] * 20,
                          "MergeOutput": [{"merge_with_next": [0, 99]}]})
        skeleton, _, errors = run_pass1(self.data, ask=fake, window_tokens=self.line_tokens * 12)
        self.assertTrue(skeleton.segments)
        self.assertTrue(any("merge" in e.step for e in errors))


if __name__ == "__main__":
    unittest.main()
