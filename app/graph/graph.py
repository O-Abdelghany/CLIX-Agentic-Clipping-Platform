"""OLD pipeline (old Stage 2 -> old Stage 3). The current one is app/graph/pipeline.py.

LangGraph: connects the stages. The real work stays in normal functions.

    python -m app.graph.graph data/episodes/<episode_id>

Graph: START -> stage2 -> (stop if the Stage 1 files failed their checks) -> stage3 -> END.
Stage 4 (independent clip check, feedback loop to Stage 3 via app.stage3.run.revise_clips)
will be added as a node after stage3.
"""

import sys
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.llm import call_model
from app.stage2.run import run_stage2
from app.stage3.run import run_stage3


class PipelineState(TypedDict, total=False):
    episode_dir: str
    stage2_errors: list[str]
    stage3_errors: list[str]
    stopped: bool
    clip_count: int


def build_graph(ask=call_model):
    def stage2(state: PipelineState) -> PipelineState:
        folder, errors = run_stage2(state["episode_dir"], ask=ask)
        stopped = any(e.step in ("stage1 checks", "quota") for e in errors)
        return {"stage2_errors": [f"{e.step}: {e.message}" for e in errors], "stopped": stopped}

    def stage3(state: PipelineState) -> PipelineState:
        _, clips, errors = run_stage3(state["episode_dir"], ask=ask)
        return {"stage3_errors": [f"{e.step}: {e.message}" for e in errors], "clip_count": len(clips)}

    graph = StateGraph(PipelineState)
    graph.add_node("stage2", stage2)
    graph.add_node("stage3", stage3)
    graph.add_edge(START, "stage2")
    graph.add_conditional_edges("stage2", lambda s: END if s.get("stopped") else "stage3")
    graph.add_edge("stage3", END)
    return graph.compile()


def run_pipeline(episode_dir, ask=call_model) -> PipelineState:
    return build_graph(ask).invoke({"episode_dir": str(Path(episode_dir)), "stopped": False,
                                    "clip_count": 0})


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m app.graph.graph <episode folder>")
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
    print(f"Stage 3: {state.get('clip_count', 0)} clip(s) scored; "
          f"{len(state.get('stage3_errors', []))} candidate(s) rejected or failed.")
    print(f"Results: {Path(argv[0]) / 'stage3' / 'index.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
