"""
Classify each sim as pending | partial | complete | corrupt from its log and final sim file, without
loading REBOUND. Corrupt (suspect) logs are renamed, not deleted, so the sim restarts from its input
file with a new log and the old files stay available for inspection.
"""
import csv
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import h5py as h5

from .. import schema
from ..project import Project

PENDING = 'pending'
PARTIAL = 'partial'
COMPLETE = 'complete'
CORRUPT = 'corrupt'


@dataclass
class SimStatus:
    desig: str
    state: str
    reason: str = ''
    progress: float = 0.0  # fraction of the target integration logged


def recover_interrupted_save(project: Project, desig: str) -> None:
    """
    integrate.save_state writes sim_fin.tmp, then pvals.tmp, then replaces the sim, then the log.
    If the sim's temporary file is still there the old pair is intact; if only the log's is there,
    the new sim is in place and the new log was written completely, so finish the replace.
    """
    fin, log = project.sim_fin(desig), project.log(desig)
    tmp_fin, tmp_log = fin.with_suffix('.bin.tmp'), log.with_suffix('.h5.tmp')
    if tmp_fin.exists():
        tmp_fin.unlink()
        tmp_log.unlink(missing_ok=True)
    elif tmp_log.exists():
        os.replace(tmp_log, log)


def classify(project: Project, desig: str, target_yr: float) -> SimStatus:
    recover_interrupted_save(project, desig)
    log, fin = project.log(desig), project.sim_fin(desig)
    if not log.exists():
        return SimStatus(desig, PENDING, 'no log')
    try:
        with h5.File(log, 'r') as f:
            int_length = float(f.attrs['int_length'])
            start_index = int(f.attrs['start_index'])
            n_times = f[schema.LOG_TIMES].shape[0]
            values_shape = f[schema.LOG_PARTICLES].shape
            names_shape = f[schema.LOG_NAMES].shape
            energy_shape = f[schema.LOG_ENERGY].shape
    except (OSError, KeyError) as err:
        return SimStatus(desig, CORRUPT, f'unreadable log: {err}')

    if values_shape[:2] != names_shape or values_shape[0] != n_times or energy_shape != (n_times,):
        return SimStatus(desig, CORRUPT, 'log datasets have inconsistent shapes')
    if not 0 <= start_index <= n_times:
        return SimStatus(desig, CORRUPT, f'start_index {start_index} outside 0..{n_times}')
    if not fin.exists() or fin.stat().st_size == 0:
        return SimStatus(desig, CORRUPT, 'log without a final sim file')

    if start_index != 0:
        return SimStatus(desig, PARTIAL, 'stopped before the end', start_index / n_times * int_length / target_yr)
    if int_length < target_yr:
        return SimStatus(desig, PARTIAL, f'completed {int_length:.3e} yr, target {target_yr:.3e} yr',
                         int_length / target_yr)
    return SimStatus(desig, COMPLETE, '', 1.0)


def project_status(project: Project, target_yr: float | None = None) -> list[SimStatus]:
    target_yr = project.config.run.int_length_yr if target_yr is None else target_yr
    return [classify(project, d, target_yr) for d in project.sim_desigs()]


def quarantine(project: Project, status: SimStatus) -> list[Path]:
    """Rename a suspect sim's results so it restarts, and record why in results/suspect_logs.csv"""
    stamp = datetime.now().strftime('%Y%m%dT%H%M%S')
    desig = status.desig
    renamed = []
    for path in (project.log(desig), project.sim_fin(desig), project.results / f'archive_{desig}.bin'):
        if path.exists():
            target = path.with_name(f'{path.stem}.suspect-{stamp}{path.suffix}')
            os.replace(path, target)
            renamed.append(target)
    record = project.results / schema.SUSPECT_FILE
    new_file = not record.exists()
    with open(record, 'a', newline='') as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(['time', 'sim', 'reason', 'renamed'])
        writer.writerow([stamp, desig, status.reason, ' '.join(p.name for p in renamed)])
    return renamed


def quarantine_corrupt(project: Project, statuses: list[SimStatus]) -> list[SimStatus]:
    """Rename every corrupt sim's results; they're pending afterwards"""
    fixed = []
    for s in statuses:
        if s.state == CORRUPT:
            quarantine(project, s)
            fixed.append(SimStatus(s.desig, PENDING, f'restarting, was corrupt: {s.reason}'))
        else:
            fixed.append(s)
    return fixed


def summary(statuses: list[SimStatus]) -> dict[str, int]:
    counts = {PENDING: 0, PARTIAL: 0, COMPLETE: 0, CORRUPT: 0}
    for s in statuses:
        counts[s.state] += 1
    return counts
