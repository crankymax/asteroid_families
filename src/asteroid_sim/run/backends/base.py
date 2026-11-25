from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RunTask:
    project_dir: str
    desig: str
    int_length_yr: float
    max_walltime_h: float


class Backend(Protocol):
    def submit(self, tasks: list[RunTask]) -> list[str]:
        """Start the tasks. Returns a handle for each submission."""
        ...

    def poll(self, handles: list[str]) -> dict[str, str]:
        """State of each handle: 'running' or 'finished'"""
        ...
