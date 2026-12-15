"""LangGraph: connects the stages. The real work stays in normal functions.

    python -m app.graph.pipeline episodes/<episode_id>

Graph: START -> stage2 -> END.
Stage 3 was removed on 2026-12-15 because its design is changing. The new Stage 3 will be
added as a node after stage2 (skipped when the Stage 1 files failed their checks).
"""

import sys
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.llm import call_model
from app.stage2.run import run_stage2


class PipelineState(TypedDict, total=False):
    episode_dir: str
    stage2_errors: list[str]
    stopped: bool


def build_graph(ask=call_model):
    def stage2(state: PipelineState) -> PipelineState:
        folder, errors = run_stage2(state["episode_dir"], ask=ask)
        stopped = any(e.step in ("stage1 checks", "quota") for e in errors)
        return {"stage2_errors": [f"{e.step}: {e.message}" for e in errors], "stopped": stopped}

    graph = StateGraph(PipelineState)
    graph.add_node("stage2", stage2)
    graph.add_edge(START, "stage2")
    graph.add_edge("stage2", END)
    return graph.compile()


def run_pipeline(episode_dir, ask=call_model) -> PipelineState:
    return build_graph(ask).invoke({"episode_dir": str(Path(episode_dir)), "stopped": False})


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m app.graph.pipeline <episode folder>")
        return 2
    if getattr(sys.stdout, "reconfigure", None):
        sys.stdout.reconfigure(encoding="utf-8")
    state = run_pipeline(argv[0])
    print(f"Stage 2 problems: {len(state.get('stage2_errors', []))}")
    for line in state.get("stage2_errors", []):
        print(f"  {line}")
    if state.get("stopped"):
        print("Stopped: fix the Stage 1 files, or wait for the free quota to reset.")
        return 1
    print(f"Results: {Path(argv[0]) / 'stage2' / 'index.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
