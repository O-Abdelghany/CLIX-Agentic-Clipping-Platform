"""The current CLIX pipeline in one command (LangGraph connects the steps; real work stays in
normal functions).

    python -m app.graph.pipeline data/episodes/<episode_id> [--arch scorer|direct]
        [--option trained] [--config scorer_compare/my_config.json] [--no-title] [--no-render]

Input: an episode folder with stage1/ (and stage0/source.json for the video), as the team's
Stage 0 and Stage 1 write them.

    START -> check -> [score] -> stage3 -> edit -> [render] -> END     (any problem -> END)

  score   architecture 1 only, when stage3/scorer/<option>_scores.csv is not there yet
  stage3  architecture 1: builder + checker;  architecture 2: direct finder + checker
  edit    Stage 5 edit plan (pieces, captions, title)
  render  Stage 6 9:16 videos
A stage closed with `python -m app.closed <episode> close <stage>` is not run again: its saved
output is used as it is (see app/closed.py).
Then review with: python -m app.review.server <episode> --from <arch>
(The old Stage 2 -> old Stage 3 graph is still in app/graph/graph.py.)
"""

import argparse
import json
import sys
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.closed import is_closed

CLIPS_FILES = {"scorer": "stage3/clips.json", "direct": "stage3/direct/clips.json"}


class State(TypedDict, total=False):
    episode_dir: str
    architecture: str
    scores: str | None
    clips: int
    plans: int
    rendered: int
    errors: list[str]
    skipped: list[str]
    stopped: bool


def default_steps(option: str = "trained", config: str | None = None) -> dict:
    """The real step functions. Imported lazily so a missing optional package (e.g. the scorer's
    numpy) only matters for the step that needs it."""

    def score(folder, option, config):
        from scorer_compare.cli import load_config
        from scorer_compare.score_new import score_new_episode
        return score_new_episode(str(folder), option, load_config(config))

    def stage3(folder, architecture, scores):
        if architecture == "direct":
            from app.direct.run import run_direct
            return run_direct(folder)
        from app.checker.run import run_stage3
        return run_stage3(folder, scores)

    def edit(folder, architecture, title):
        from app.edit.run import run_edit_plan
        return run_edit_plan(folder, architecture, title)

    def render(folder, architecture):
        from app.render.run import run_render
        return run_render(folder, architecture)

    return {"score": score, "stage3": stage3, "edit": edit, "render": render}


def build_graph(steps: dict, option: str = "trained", config: str | None = None,
                title: bool = True, render: bool = True):
    def fail(state, message):
        return {"errors": state.get("errors", []) + [message], "stopped": True}

    def guarded(name, body):
        """Run one node; a SystemExit or error from the step stops the run with a message."""
        def node(state: State) -> State:
            try:
                return body(state)
            except (SystemExit, Exception) as exc:  # never crash the whole job
                return fail(state, f"{name}: {exc}")
        return node

    def check(state):
        if not (Path(state["episode_dir"]) / "stage1").is_dir():
            return fail(state, f"check: no stage1/ folder in {state['episode_dir']}; run Stage 1 first")
        if state["architecture"] == "scorer" and closed(state, "stage3"):
            return {"scores": "(not needed: stage3-scorer is closed)"}
        if state["architecture"] == "scorer":
            path = Path(state["episode_dir"]) / "stage3" / "scorer" / f"{option}_scores.csv"
            return {"scores": str(path) if path.is_file() else None}
        return {"scores": None}

    def score(state):
        return {"scores": steps["score"](state["episode_dir"], option, config)}

    def saved(state, stage, rel, key):
        """A closed stage: use its saved output as it is (count its items)."""
        path = Path(state["episode_dir"]) / rel.format(arch=state["architecture"])
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        items = data.get(key, [])
        return {"clips": items, "plans": len(items), "stopped": None,
                "rendered": sum(1 for r in items if r.get("status") == "ok"),
                "failed": sum(1 for r in items if r.get("status") == "failed"),
                "skipped": f"{stage}-{state['architecture']} is closed: saved output reused"}

    def closed(state, stage):
        return is_closed(state["episode_dir"], f"{stage}-{state['architecture']}")

    def note(state, result):
        return state.get("skipped", []) + ([result["skipped"]] if result.get("skipped") else [])

    def stage3(state):
        if closed(state, "stage3"):
            result = saved(state, "stage3", CLIPS_FILES[state["architecture"]], "clips")
        else:
            result = steps["stage3"](state["episode_dir"], state["architecture"], state.get("scores"))
        errors = state.get("errors", []) + ([f"stage3: {result['stopped']}"] if result.get("stopped") else [])
        if not result["clips"]:
            return {"clips": 0, "errors": errors + ["stage3: no clips were accepted"], "stopped": True,
                    "skipped": note(state, result)}
        return {"clips": len(result["clips"]), "errors": errors, "skipped": note(state, result)}

    def edit(state):
        result = (saved(state, "stage5", "stage5/{arch}/index.json", "clips") if closed(state, "stage5")
                  else steps["edit"](state["episode_dir"], state["architecture"], title))
        errors = state.get("errors", []) + ([f"edit: {result['stopped']}"] if result.get("stopped") else [])
        return {"plans": result["plans"], "errors": errors, "stopped": result["plans"] == 0,
                "skipped": note(state, result)}

    def do_render(state):
        result = (saved(state, "stage6", "stage6/{arch}/index.json", "clips") if closed(state, "stage6")
                  else steps["render"](state["episode_dir"], state["architecture"]))
        errors = state.get("errors", [])
        if result.get("failed"):
            errors = errors + [f"render: {result['failed']} clips failed (see stage6 index.json)"]
        return {"rendered": result["rendered"], "errors": errors, "skipped": note(state, result)}

    def after(next_node):
        return lambda s: END if s.get("stopped") else next_node

    g = StateGraph(State)
    for name, body in (("check", check), ("score", score), ("stage3", stage3), ("edit", edit),
                       ("render", do_render)):
        g.add_node(name, guarded(name, body))
    g.add_edge(START, "check")
    g.add_conditional_edges("check", lambda s: END if s.get("stopped") else
                            ("score" if s["architecture"] == "scorer" and not s.get("scores") else "stage3"))
    g.add_conditional_edges("score", after("stage3"))
    g.add_conditional_edges("stage3", after("edit"))
    g.add_conditional_edges("edit", after("render") if render else (lambda s: END))
    g.add_edge("render", END)
    return g.compile()


def run_pipeline(episode_dir, architecture: str = "scorer", option: str = "trained",
                 config: str | None = None, title: bool = True, render: bool = True,
                 steps: dict | None = None) -> State:
    graph = build_graph(steps or default_steps(option, config), option, config, title, render)
    return graph.invoke({"episode_dir": str(Path(episode_dir)), "architecture": architecture,
                         "errors": [], "skipped": [], "stopped": False, "clips": 0, "plans": 0, "rendered": 0})


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="CLIX: Stage 1 output -> reviewed-ready 9:16 clips")
    parser.add_argument("episode")
    parser.add_argument("--arch", choices=["scorer", "direct"], default="scorer")
    parser.add_argument("--option", default="trained", help="scorer option for architecture 1")
    parser.add_argument("--config", default=None, help="scorer_compare config (for the saved scorer)")
    parser.add_argument("--no-title", action="store_true")
    parser.add_argument("--no-render", action="store_true")
    args = parser.parse_args(argv)
    if getattr(sys.stdout, "reconfigure", None):
        sys.stdout.reconfigure(encoding="utf-8")
    state = run_pipeline(args.episode, args.arch, args.option, args.config, not args.no_title,
                         not args.no_render)
    print(f"clips {state.get('clips', 0)}, edit plans {state.get('plans', 0)}, "
          f"videos {state.get('rendered', 0)}")
    for line in state.get("skipped", []):
        print(f"  {line}")
    for line in state.get("errors", []):
        print(f"  {line}")
    if state.get("rendered"):
        print(f"Review: python -m app.review.server {args.episode} --from {args.arch}")
    return 1 if state.get("stopped") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
