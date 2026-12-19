"""Run Stage 3 (builder + checker) on one episode.

    python -m app.checker.run data/episodes/<episode_id> [--scores <csv>]
        [--top 10] [--no-cold-open] [--episode-id ID]

Without --scores it reads <episode>/stage3/scorer/trained_scores.csv, which
`python -m scorer_compare score --episode <episode>` writes for a new episode.

Every step saves what went in and what came out, as readable UTF-8 JSON, under <episode>/stage3/:
  input/windows.json         the scorer windows used (the builder's input) + skipped Stage 1 records
  builder/model_calls.json   every builder prompt and the model's answer
  checker/model_calls.json   every checker prompt and the model's answer
  checker/report.json        per window: each round's clip, its checks, and the outcome
  clips.json                 the final accepted clips (the output of Stage 3)
"""

import argparse
import sys
from pathlib import Path

from app.builder.build import LLMBoundsPicker, LLMColdOpenPicker, make_request, top_windows
from app.builder.run import load_episode, read_scores
from app.checker.check import build_and_check, remove_duplicates
from app.closed import ensure_open
from app.config import BUILDER_TOP_WINDOWS
from app.llm import LLMConfig, LLMRateLimitError, call_model
from app.records import RecordingAsk, write_json


DEFAULT_SCORES = Path("stage3") / "scorer" / "trained_scores.csv"


def checker_model(prompt, schema, system=None):
    """The checker's model call: same gateway, but its own model setting (role "checker")."""
    return call_model(prompt, schema, system=system, config=LLMConfig.from_env(role="checker"))


def run_stage3(folder, scores_csv, top: int = BUILDER_TOP_WINDOWS, cold_open: bool = True,
               episode_id: str | None = None, builder_ask=None, checker_ask=None,
               scorer: str | None = None) -> dict:
    folder = Path(folder)
    ensure_open(folder, "stage3-scorer")
    out = folder / "stage3"
    data = load_episode(folder)
    if not data.sentences:
        raise SystemExit(f"no usable Stage 1 sentences in {folder}")
    ep = episode_id or data.episode_id
    if scorer is None:
        stem = Path(scores_csv).stem
        scorer = stem[:-len("_scores")] if stem.endswith("_scores") else stem
    candidates = top_windows(read_scores(scores_csv, ep, scorer), top)
    write_json(out / "input" / "windows.json", {
        "episode_id": ep, "scores_file": str(scores_csv), "top": top,
        "windows": [vars(c) for c in candidates], "skipped_stage1": data.skipped})
    if not candidates:
        raise SystemExit(f"no scorer windows for episode {ep!r} in {scores_csv}")

    b_ask = RecordingAsk(builder_ask or call_model, "builder")
    c_ask = RecordingAsk(checker_ask or checker_model, "checker")
    picker = LLMBoundsPicker(b_ask)
    cold_picker = LLMColdOpenPicker(b_ask) if cold_open else None

    reports, stopped = [], None
    for n, cand in enumerate(candidates, 1):
        request = make_request(data.sentences, data.events, cand)
        try:
            reports.append(build_and_check(request, data.sentences, picker, cold_picker, c_ask,
                                           clip_id=f"CLIP{n:02d}"))
        except LLMRateLimitError as exc:
            stopped = f"stopped at window {cand.start:g}-{cand.end:g} s: model rate limit ({exc})"
            break
    remove_duplicates(reports)

    accepted = [r.rounds[-1].clip.model_dump() for r in reports if r.outcome == "accepted"]
    write_json(out / "builder" / "model_calls.json", b_ask.calls)
    write_json(out / "checker" / "model_calls.json", c_ask.calls)
    write_json(out / "checker" / "report.json",
               {"episode_id": ep, "stopped": stopped, "windows": [r.model_dump() for r in reports]})
    path = write_json(out / "clips.json", {"episode_id": ep, "clips": accepted})
    counts = {}
    for r in reports:
        counts[r.outcome] = counts.get(r.outcome, 0) + 1
    return {"episode_id": ep, "clips": accepted, "counts": counts, "stopped": stopped,
            "path": str(path)}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Stage 3: builder + checker")
    parser.add_argument("episode")
    parser.add_argument("--scores", default=None,
                        help="scorer CSV (ep,start,end,score); default <episode>/stage3/scorer/trained_scores.csv")
    parser.add_argument("--top", type=int, default=BUILDER_TOP_WINDOWS)
    parser.add_argument("--no-cold-open", action="store_true")
    parser.add_argument("--episode-id", default=None)
    args = parser.parse_args(argv)
    scores = args.scores or str(Path(args.episode) / DEFAULT_SCORES)
    result = run_stage3(args.episode, scores, args.top, not args.no_cold_open,
                        args.episode_id)
    print(f"{len(result['clips'])} clips accepted; outcomes {result['counts']} -> {result['path']}")
    if result["stopped"]:
        print(result["stopped"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
