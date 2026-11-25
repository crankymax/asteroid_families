from asteroid_sim.config import ClusterConfig
from asteroid_sim.run.backends.base import RunTask
from asteroid_sim.run.backends.pbs import DryRunBackend, read_task, walltime_str


def test_walltime_str():
    assert walltime_str(168) == '168:00:00'
    assert walltime_str(1.5) == '01:30:00'


def test_dry_run_array_script(tmp_path, capsys):
    cluster = ClusterConfig(project_code='0201-X', job_name='fam', email='', setup_lines=['module load python'],
                            max_array=3)
    tasks = [RunTask(str(tmp_path), f'{n:05}', 1e9, 48.0) for n in range(4)]
    handles = DryRunBackend(cluster, tmp_path / 'console').submit(tasks)
    out = capsys.readouterr().out
    assert handles == ['dry-run', 'dry-run']
    assert '#PBS -J 0-2' in out and '#PBS -P 0201-X' in out and 'module load python' in out
    assert '--task-index $PBS_ARRAY_INDEX' in out
    # The last chunk has one task, so it's a plain job
    assert out.count('#PBS -J') == 1 and '--task-index 0' in out
    task_files = sorted((tmp_path / 'console').glob('tasks_*.txt'))
    assert read_task(task_files[0], 2) == ('00002', 1e9, 48.0)
    assert read_task(task_files[1], 0) == ('00003', 1e9, 48.0)
