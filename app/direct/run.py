"""Run Stage 3 architecture 2 ("direct" LLM finder + the same checker) on one episode.

    python -m app.direct.run data/episodes/<episode_id> [--episode-id ID]

Needs only Stage 1 (no scorer). Saves readable UTF-8 JSON under <episode>/stage3/direct/:
  input/chunks.json          the chunks sent to the model (times, sentence ranges) + skipped Stage 1 records
  finder/model_calls.json    every finder prompt and answer (repairs by the builder are in here too)
  finder/clips.json          the clips as found, before the checker, + per-chunk errors
  checker/model_calls.json   every checker prompt and answer
  checker/report.json        per clip: each round, its checks, and the outcome
  clips.json                 the final accepted clips, same format as architecture 1's stage3/clips.json
"""

import argparse
import sys
from pathlib import Path

from app.builder.build import Candidate, LLMBoundsPicker, make_request
from app.builder.run import load_episode
from app.checker.check import build_and_check, remove_duplicates
from app.checker.run import checker_model
from app.closed import ensure_open
from app.direct.find import SCORER_NAME, find_clips, make_chunks
from app.llm import LLMRateLimitError, call_model
from app.records import RecordingAsk, write_json


def run_direct(folder, episode_id: str | None = None, finder_ask=None, checker_ask=None) -> dict:
    folder = Path(folder)
    ensure_open(folder, "stage3-direct")
    out = folder / "stage3" / "direct"
    data = load_episode(folder)
    if not data.sentences:
        raise SystemExit(f"no usable Stage 1 sentences in {folder}")
    ep = episode_id or data.episode_id
    chunks = make_chunks(data.sentences, data.events)
    write_json(out / "input" / "chunks.json", {
        "episode_id": ep, "skipped_stage1": data.skipped,
        "chunks": [{"start": c.start, "end": c.end, "first_id": c.sentences[0].sentence_id,
                    "last_id": c.sentences[-1].sentence_id, "sentences": len(c.sentences)}
                   for c in chunks]})

    f_ask = RecordingAsk(finder_ask or call_model, "finder")
    c_ask = RecordingAsk(checker_ask or checker_model, "checker")
    found, errors = find_clips(data.sentences, data.events, ep, f_ask, chunks)
    write_json(out / "finder" / "clips.json",
               {"episode_id": ep, "clips": [c.model_dump() for c in found], "errors": errors})

    # Repairs use the builder's picker around the found clip, with the checker's reasons.
    r_ask = RecordingAsk(finder_ask or call_model, "repair")
    repair_picker = LLMBoundsPicker(r_ask)
    reports, stopped = [], None
    for rank, clip in enumerate(found, 1):
        span = Candidate(ep, clip.start, clip.end, None, SCORER_NAME)
        request = make_request(data.sentences, data.events, span)
        try:
            report = build_and_check(request, data.sentences, repair_picker, None, c_ask,
                                     clip_id=clip.clip_id, first_clip=clip, rank=rank)
        except LLMRateLimitError as exc:
            stopped = f"stopped at {clip.clip_id}: model rate limit ({exc})"
            break
        # The report describes where the clip came from: the chunk, not the repair span.
        report.window_start, report.window_end = clip.source_window.start, clip.source_window.end
        reports.append(report)
    remove_duplicates(reports)

    accepted = [r.rounds[-1].clip.model_dump() for r in reports if r.outcome == "accepted"]
    write_json(out / "finder" / "model_calls.json", f_ask.calls + r_ask.calls)
    write_json(out / "checker" / "model_calls.json", c_ask.calls)
    write_json(out / "checker" / "report.json",
               {"episode_id": ep, "stopped": stopped, "clips": [r.model_dump() for r in reports]})
    path = write_json(out / "clips.json", {"episode_id": ep, "architecture": "direct",
                                           "clips": accepted})
    counts = {}
    for r in reports:
        counts[r.outcome] = counts.get(r.outcome, 0) + 1
    return {"episode_id": ep, "clips": accepted, "counts": counts, "errors": errors,
            "stopped": stopped, "path": str(path)}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Stage 3 architecture 2: direct LLM finder + checker")
    parser.add_argument("episode")
    parser.add_argument("--episode-id", default=None)
    args = parser.parse_args(argv)
    result = run_direct(args.episode, args.episode_id)
    print(f"{len(result['clips'])} clips accepted; outcomes {result['counts']}; "
          f"{len(result['errors'])} finder problems -> {result['path']}")
    if result["stopped"]:
        print(result["stopped"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
