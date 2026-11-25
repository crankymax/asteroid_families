"""Run whatever isn't complete: corrupt logs are renamed and restarted, partial runs resume or extend."""
from ..project import Project
from . import status as st
from .backends.base import RunTask
from .backends.local import LocalBackend


def pending_tasks(project: Project, int_length_yr: float, max_walltime_h: float,
                  only: list[str] | None = None) -> list[RunTask]:
    statuses = st.quarantine_corrupt(project, st.project_status(project, int_length_yr))
    return [RunTask(str(project.dir), s.desig, int_length_yr, max_walltime_h)
            for s in statuses if s.state != st.COMPLETE and (only is None or s.desig in only)]


def run_project(project: Project, backend, int_length_yr: float | None = None, max_walltime_h: float | None = None,
                only: list[str] | None = None, max_rounds: int = 100) -> list[st.SimStatus]:
    """
    Submit every incomplete sim. A LocalBackend repeats until all are complete (runs stop at the walltime
    and resume in the next round) or a round makes no progress; other backends submit once.
    """
    int_length_yr = project.config.run.int_length_yr if int_length_yr is None else int_length_yr
    max_walltime_h = project.config.run.max_walltime_h if max_walltime_h is None else max_walltime_h
    previous = None
    for _ in range(max_rounds):
        tasks = pending_tasks(project, int_length_yr, max_walltime_h, only)
        if not tasks:
            break
        progress = [s.progress for s in st.project_status(project, int_length_yr)]
        if progress == previous:
            print("No progress in the last round, stopping")
            break
        previous = progress
        backend.submit(tasks)
        if not isinstance(backend, LocalBackend):
            break
    return st.project_status(project, int_length_yr)
