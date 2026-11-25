"""
Submit sims to a PBS scheduler as array jobs. Each submission writes a task file in console/, and the
array index picks a line from it, so any set of sims (e.g. only the unfinished ones) can be submitted.
"""
import subprocess
from datetime import datetime
from importlib import resources
from pathlib import Path

from ...config import ClusterConfig
from .base import RunTask


def walltime_str(hours: float) -> str:
    seconds = int(round(hours * 3600))
    return f'{seconds // 3600:02}:{seconds % 3600 // 60:02}:{seconds % 60:02}'


def write_task_file(console_dir: Path, tasks: list[RunTask], tag: str) -> Path:
    console_dir.mkdir(parents=True, exist_ok=True)
    path = console_dir / f'tasks_{tag}.txt'
    with open(path, 'w') as f:
        for t in tasks:
            f.write(f'{t.desig} {t.int_length_yr!r} {t.max_walltime_h!r}\n')
    return path


def read_task(task_file: Path, index: int) -> tuple[str, float, float]:
    with open(task_file) as f:
        desig, int_length, walltime = f.read().splitlines()[index].split()
    return desig, float(int_length), float(walltime)


def render_script(cluster: ClusterConfig, project_dir: str, task_file: Path, n_tasks: int, walltime_h: float) -> str:
    template = resources.files('asteroid_sim.run').joinpath('templates/pbs_array.sh').read_text()
    # PBS arrays need more than one index, so a single task is a plain job
    array = n_tasks > 1
    email = f'#PBS -m bea\n#PBS -M {cluster.email}\n' if cluster.email else ''
    return template.format(
        job_name=cluster.job_name, queue=cluster.queue, ncpus=cluster.ncpus, mem=cluster.mem,
        walltime=walltime_str(walltime_h),
        project_line=f'#PBS -P {cluster.project_code}\n' if cluster.project_code else '',
        array_line=f'#PBS -J 0-{n_tasks - 1}\n' if array else '',
        email_lines=email, console_dir=Path(project_dir) / 'console',
        setup_lines='\n'.join(cluster.setup_lines), python=cluster.python, project_dir=project_dir,
        task_file=task_file, task_index='$PBS_ARRAY_INDEX' if array else '0')


class PBSBackend:
    def __init__(self, cluster: ClusterConfig, console_dir: Path):
        self.cluster = cluster
        self.console_dir = Path(console_dir)

    def submit(self, tasks: list[RunTask]) -> list[str]:
        handles = []
        stamp = datetime.now().strftime('%Y%m%dT%H%M%S')
        size = self.cluster.max_array
        for n, start in enumerate(range(0, len(tasks), size)):
            chunk = tasks[start:start + size]
            task_file = write_task_file(self.console_dir, chunk, f'{stamp}_{n}')
            walltime_h = max(t.max_walltime_h for t in chunk)
            script = render_script(self.cluster, chunk[0].project_dir, task_file, len(chunk), walltime_h)
            handles.append(self._send(script))
        return handles

    def _send(self, script: str) -> str:
        result = subprocess.run(self.cluster.submit_cmd, shell=True, input=script, capture_output=True,
                                text=True, check=True)
        return result.stdout.strip()

    def poll(self, handles: list[str]) -> dict[str, str]:
        states = {}
        for h in handles:
            result = subprocess.run(['qstat', h], capture_output=True, text=True)
            states[h] = 'running' if result.returncode == 0 else 'finished'
        return states


class DryRunBackend(PBSBackend):
    """Prints the PBS scripts instead of submitting them"""

    def _send(self, script: str) -> str:
        print(script)
        return 'dry-run'

    def poll(self, handles: list[str]) -> dict[str, str]:
        return {h: 'finished' for h in handles}
