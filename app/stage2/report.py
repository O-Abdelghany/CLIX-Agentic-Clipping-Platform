"""The check report: a list of problems, each tagged with its Stage 1 checklist number."""

from dataclasses import dataclass, field
from typing import Literal

Level = Literal["error", "warning"]


@dataclass
class Problem:
    check: int  # Stage 1 loader: checklist row (1-11). Pass validators: the pass number (1-3).
    level: Level  # "error" stops Stage 2; "warning" is reported only
    item_id: str | None  # sentence/turn/event ID or file name, when known
    message: str


@dataclass
class CheckReport:
    problems: list[Problem] = field(default_factory=list)

    def add(self, check: int, level: Level, message: str, item_id: str | None = None) -> None:
        self.problems.append(Problem(check, level, item_id, message))

    @property
    def errors(self) -> list[Problem]:
        return [p for p in self.problems if p.level == "error"]

    @property
    def warnings(self) -> list[Problem]:
        return [p for p in self.problems if p.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        lines = [f"{len(self.errors)} error(s), {len(self.warnings)} warning(s)"]
        for p in sorted(self.problems, key=lambda p: (p.level != "error", p.check)):
            where = f" [{p.item_id}]" if p.item_id else ""
            lines.append(f"  {p.level.upper():7} check {p.check:2}{where}: {p.message}")
        return "\n".join(lines)
