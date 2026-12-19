"""Stage 3 checker: code checks, the model's yes/no checks, the repair loop, duplicates, saved files.
Every model call is faked (offline)."""

import csv
import json
import unittest

from app.builder.build import Candidate, LLMBoundsPicker, LLMColdOpenPicker, build_clip, make_request
from app.checker.check import (build_and_check, check_clip, clip_sentences, code_checks,
                               remove_duplicates)
from app.checker.run import run_stage3
from app.llm import LLMConfig, LLMError
from app.schemas.checker import ClipReport, Round, CheckResult
from tests.helpers import FakeModel, FixtureCopy, make_data

# make_data: sentence n (S000n) runs from 4.5*(n-1) to 4.5*(n-1)+4 seconds.


def sid(n):
    return f"S{n:04d}"


def bounds(a, b):
    return {"start_id": sid(a), "end_id": sid(b), "reason": "builder reason"}


def verdicts(payoff=None, fix=None, **bad):
    out = {k: {"ok": k not in bad, "reason": bad.get(k)} for k in
           ("topic_clear_early", "makes_sense_alone", "ends_on_payoff", "hook_one_reading")}
    out.update(payoff_id=payoff, fix=fix)
    return out


def request_for(data, start=40.0, end=100.0, score=0.9):
    return make_request(data.sentences, data.events, Candidate("fake", start, end, score, "trained"))


def built(data, a, b, cold=None):
    replies = {"BoundsAnswer": [bounds(a, b)]}
    cold_picker = None
    if cold:
        replies["ColdOpenAnswer"] = [{"sentence_id": sid(cold), "reason": "x"}]
    fake = FakeModel(replies)
    if cold:
        cold_picker = LLMColdOpenPicker(fake)
    return build_clip(request_for(data), LLMBoundsPicker(fake), cold_picker)[0]


class CodeCheckTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(n_sentences=60)

    def test_good_clip_passes(self):
        self.assertEqual(code_checks(built(self.data, 10, 18), self.data.sentences), [])

    def test_length_and_question(self):
        s = self.data.sentences
        s[11] = s[11].model_copy(update={"text": "وبعدين؟"})
        problems = code_checks(built(self.data, 10, 12), s)
        self.assertTrue(any("too short" in p for p in problems))
        self.assertTrue(any("ends on a question (S0012)" in p for p in problems))

    def test_cut_inside_a_neighbour_sentence_fails(self):
        clip = built(self.data, 10, 18).model_copy(update={"start": 38.0})  # inside S0009
        self.assertIn("not inside its first sentence", code_checks(clip, self.data.sentences)[0])

    def test_payoff_at_the_start_fails(self):
        clip = built(self.data, 10, 18)
        self.assertIn("payoff (S0010)", code_checks(clip, self.data.sentences, sid(10))[0])
        self.assertEqual(code_checks(clip, self.data.sentences, sid(18)), [])


class MeaningCheckTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(n_sentences=60)

    def test_checker_sees_only_the_clip(self):
        clip = built(self.data, 10, 18, cold=15)
        fake = FakeModel({"CheckAnswer": [verdicts(payoff=sid(18))]})
        result = check_clip(clip, self.data.sentences, fake)
        self.assertTrue(result.passed)
        prompt = fake.prompts[0][1]
        self.assertNotIn("builder reason", prompt)
        self.assertNotIn(">>", prompt)  # no scorer window marks
        self.assertNotIn(sid(9), prompt)
        self.assertNotIn(sid(19), prompt)
        lines = [l for l in prompt.splitlines() if l.startswith("S00")]
        self.assertTrue(lines[0].startswith(sid(15)))  # cold open first
        self.assertTrue(lines[1].startswith(sid(10)))
        self.assertEqual([s.sentence_id for s in clip_sentences(clip, self.data.sentences)][:2],
                         [sid(15), sid(10)])

    def test_a_no_answer_fails_with_its_reason(self):
        fake = FakeModel({"CheckAnswer": [verdicts(fix="start at S0008",
                                                   makes_sense_alone="who is 'he'?")]})
        result = check_clip(built(self.data, 10, 18), self.data.sentences, fake)
        self.assertFalse(result.passed)
        self.assertIn("who is 'he'?", result.meaning_problems[0])
        self.assertEqual(result.fix, "start at S0008")

    def test_model_error_is_a_fail_not_a_crash(self):
        fake = FakeModel({"CheckAnswer": [LLMError("down")]})
        result = check_clip(built(self.data, 10, 18), self.data.sentences, fake)
        self.assertFalse(result.passed)
        self.assertIn("could not run", result.meaning_problems[0])

    def test_checker_can_have_its_own_model(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"CLIX_CHECKER_GEMINI_MODEL": "other-model",
                                          "CLIX_GEMINI_MODEL": "builder-model"}):
            self.assertEqual(LLMConfig.from_env(env_file=None, role="checker").gemini_model,
                             "other-model")
            self.assertEqual(LLMConfig.from_env(env_file=None).gemini_model, "builder-model")


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(n_sentences=60)

    def run_loop(self, bounds_replies, check_replies):
        b = FakeModel({"BoundsAnswer": bounds_replies})
        c = FakeModel({"CheckAnswer": check_replies})
        report = build_and_check(request_for(self.data), self.data.sentences, LLMBoundsPicker(b),
                                 None, c, clip_id="CLIP01")
        return report, b, c

    def test_accepted_first_time(self):
        report, _, _ = self.run_loop([bounds(10, 18)], [verdicts(payoff=sid(18))])
        self.assertEqual(report.outcome, "accepted")
        self.assertEqual(len(report.rounds), 1)

    def test_fixed_on_repair_and_reasons_reach_the_builder(self):
        report, b, _ = self.run_loop(
            [bounds(10, 18), bounds(8, 18)],
            [verdicts(fix="start one sentence earlier", topic_clear_early="no setup"), verdicts()])
        self.assertEqual(report.outcome, "accepted")
        self.assertEqual(len(report.rounds), 2)
        self.assertEqual(report.rounds[-1].clip.start_id, sid(8))
        repair_prompt = b.prompts[1][1]
        self.assertIn("Previous clip: S0010 to S0018", repair_prompt)
        self.assertIn("no setup", repair_prompt)
        self.assertIn("start one sentence earlier", repair_prompt)

    def test_dropped_after_two_repairs(self):
        bad = verdicts(ends_on_payoff="no ending")
        report, b, c = self.run_loop([bounds(10, 18)] * 3, [bad] * 3)
        self.assertEqual(report.outcome, "dropped")
        self.assertEqual(len(report.rounds), 3)  # first try + 2 repairs
        self.assertEqual(len(c.prompts), 3)

    def test_builder_gives_up_during_repair(self):
        report, _, _ = self.run_loop([bounds(10, 18), {"start_id": None, "end_id": None}],
                                     [verdicts(ends_on_payoff="no ending")])
        self.assertEqual(report.outcome, "dropped")
        self.assertIn("repair round 1", report.reason)


class DuplicateTests(unittest.TestCase):
    def test_same_moment_keeps_the_higher_window(self):
        data = make_data(n_sentences=80)

        def accepted(a, b, score, cid):
            clip = built(data, a, b).model_copy(update={"clip_id": cid})
            return ClipReport(window_start=0, window_end=60, window_score=score, outcome="accepted",
                              rounds=[Round(round=1, clip=clip, check=CheckResult(passed=True))])

        reports = [accepted(10, 18, 0.7, "CLIP02"), accepted(11, 19, 0.9, "CLIP01"),
                   accepted(40, 48, 0.5, "CLIP03")]
        remove_duplicates(reports)
        self.assertEqual([r.outcome for r in reports], ["duplicate", "accepted", "accepted"])
        self.assertIn("CLIP01", reports[0].reason)


class RunTests(unittest.TestCase):
    def test_every_step_saves_readable_input_and_output(self):
        fx = FixtureCopy()
        self.addCleanup(fx.cleanup)
        ep = fx.read("episode.json")["episode_id"]
        scores = fx.episode / "trained_scores.csv"
        with open(scores, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ep", "start", "end", "score"])
            w.writerow([ep, 0, 60, 0.8])
        b = FakeModel({"BoundsAnswer": [{"start_id": "S0001", "end_id": "S0006", "reason": "قصة"}]})
        c = FakeModel({"CheckAnswer": [verdicts(payoff="S0006")]})
        result = run_stage3(fx.episode, scores, cold_open=False, builder_ask=b, checker_ask=c)
        self.assertEqual(result["counts"], {"accepted": 1})
        out = fx.episode / "stage3"
        for name in ("input/windows.json", "builder/model_calls.json", "checker/model_calls.json",
                     "checker/report.json", "clips.json"):
            self.assertTrue((out / name).is_file(), name)
        calls = json.loads((out / "builder" / "model_calls.json").read_text("utf-8"))
        self.assertEqual(calls[0]["schema"], "BoundsAnswer")
        self.assertIn("S0001|", calls[0]["prompt"])
        self.assertIn("قصة", (out / "builder" / "model_calls.json").read_text("utf-8"))
        clips = json.loads((out / "clips.json").read_text("utf-8"))["clips"]
        self.assertEqual(clips[0]["start_id"], "S0001")


if __name__ == "__main__":
    unittest.main()
