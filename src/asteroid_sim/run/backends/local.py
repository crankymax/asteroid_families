"""Run sims on this machine, one process per sim."""
import os
import traceback
from multiprocessing import get_context

from .base import RunTask


def run_task(task: RunTask) -> tuple[str, bool, str]:
    """Runs in a worker process. Returns (desig, completed, error)."""
    from ...project import Project
    from ..integrate import run_sim
    try:
        return task.desig, run_sim(Project(task.project_dir), task.desig, task.int_length_yr, task.max_walltime_h), ''
    except Exception:
        return task.desig, False, traceback.format_exc()


class LocalBackend:
    """
    multiprocessing Pool with maxtasksperchild=1: REBOUND 5 can corrupt particle names when one
    process loads more than one simulation file. submit blocks until the tasks have run.
    """

    def __init__(self, processes: int | None = None):
        self.processes = processes or max(1, (os.cpu_count() or 2) - 1)
        self.results: dict[str, tuple[bool, str]] = {}

    def submit(self, tasks: list[RunTask]) -> list[str]:
        if not tasks:
            return []
        # spawn: a fresh interpreter per sim, with nothing inherited from this process's REBOUND state
        with get_context('spawn').Pool(processes=min(self.processes, len(tasks)), maxtasksperchild=1) as pool:
            for desig, completed, error in pool.imap_unordered(run_task, tasks):
                self.results[desig] = (completed, error)
                if error:
                    print(f"Sim {desig} failed:\n{error}", flush=True)
        return [t.desig for t in tasks]

    def poll(self, handles: list[str]) -> dict[str, str]:
        return {h: 'finished' for h in handles}
