from typing import Annotated, Optional
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict, NotRequired


class State(TypedDict):
    messages: Annotated[list, add_messages]
    route_to: Optional[str]
    pitch_analysis: NotRequired[dict]
