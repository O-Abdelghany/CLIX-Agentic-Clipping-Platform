"""Run all of Stage 2 on one episode folder.

    python -m app.stage2.run episodes/<episode_id>

Steps: load and check the Stage 1 files -> Pass 1 skeleton (window mode) -> Pass 2 detail
per segment (+ edge repair, energy, reaction strength) -> Pass 3 links -> write stage2/.
Problems never crash the run: they are saved in stage2/errors.json and printed.
"""

import json
import sys
from pathlib import Path

from app.llm import LLMRateLimitError, call_model, unload_ollama
from app.schemas.stage2 import StageError
from app.stage2.detail import run_pass2
from app.stage2.link import run_pass3
from app.stage2.prep import load_stage1
from app.stage2.skeleton import run_pass1
from app.stage2.store import write_stage2


def run_stage2(episode_dir, ask=call_model) -> tuple[Path, list[StageError]]:
    episode_dir = Path(episode_dir)
    out = episode_dir / "stage2"
    data, report = load_stage1(episode_dir)
    if not report.ok:
        errors = [StageError(step="stage1 checks", message=f"check {p.check} [{p.item_id}]: {p.message}")
                  for p in report.errors]
        out.mkdir(parents=True, exist_ok=True)
        (out / "errors.json").write_text(
            json.dumps([e.model_dump() for e in errors], ensure_ascii=False, indent=1), encoding="utf-8")
        return out, errors
    try:
        skeleton, entities, errors = run_pass1(data, ask=ask)
        details, errors2 = run_pass2(data, skeleton, entities, ask=ask)
        links, details, errors3, pass3_model = run_pass3(data, skeleton, entities, details, ask=ask)
    except LLMRateLimitError as exc:
        # Out of free quota: stop instead of sending more requests that will fail.
        errors = [StageError(step="quota", message=f"stopped: {exc}. Run again when the quota resets.")]
        out.mkdir(parents=True, exist_ok=True)
        (out / "errors.json").write_text(
            json.dumps([e.model_dump() for e in errors], ensure_ascii=False, indent=1), encoding="utf-8")
        return out, errors
    finally:
        # Free the GPU for Stage 1 of the next video. Only the real model loads anything into Ollama.
        if ask is call_model:
            unload_ollama()
    errors = errors + errors2 + errors3
    write_stage2(episode_dir, skeleton, entities, links, details, errors, pass3_model)
    return out, errors


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m app.stage2.run <episode folder>")
        return 2
    if getattr(sys.stdout, "reconfigure", None):
        sys.stdout.reconfigure(encoding="utf-8")
    folder, errors = run_stage2(argv[0])
    print(f"Stage 2 written to {folder} with {len(errors)} problem(s).")
    index = folder / "index.json"
    if index.is_file():
        used = json.loads(index.read_text(encoding="utf-8")).get("models_used", [])
        print(f"Models used: {', '.join(used) or 'none'}")
    for e in errors:
        print(f"  {e.step}: {e.message}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
