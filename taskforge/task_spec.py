"""Contracts for trusted, statically registered task definitions."""

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Observation:
    data: dict
    brief: dict
    details: list | None = None


@dataclass(frozen=True)
class Step:
    description: str
    perform: Callable[[bytes, dict], Observation]
    transport: str = "local"


@dataclass(frozen=True)
class Task:
    tools: dict[str, Step]
    paths: tuple[tuple[str, ...], ...]
    render: Callable[[dict], str]

    def __post_init__(self):
        # The checkpoint transcript is keyed by tool name, so repeated steps are ambiguous.
        if not self.paths or any(not p or len(set(p)) != len(p) for p in self.paths):
            raise ValueError("工具路径不能为空或包含重复工具。")
        terminal = {p[-1] for p in self.paths}
        earlier = {tool for p in self.paths for tool in p[:-1]}
        if terminal & earlier or (terminal | earlier) != set(self.tools) or len(set(self.paths)) != len(self.paths):
            raise ValueError("存在未注册工具、重复路径或不明确的终点。")

    def choices(self, history: list[str]) -> list[str]:
        prefix = tuple(history)
        index = len(prefix)
        return list(dict.fromkeys(
            path[index] for path in self.paths if len(path) > index and path[:index] == prefix
        ))


@dataclass(frozen=True)
class Registration:
    sample: str
    question: str
    build: Callable[[bool, bool], Task]
    chart: bool = False
    instruction: str = ""
