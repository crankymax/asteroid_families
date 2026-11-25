"""
Step 4: scan every run log and write scan/events.h5 (every event) and scan/escapes.h5
(one row per subject particle, escaped or not, so escapees can be compared with stable members).
"""
import math
import os
from dataclasses import asdict
from multiprocessing import get_context

import numpy as np
import pandas as pd

from .. import schema
from ..build.packing import read_assignments
from ..project import Project
from ..sources.subjects import read_subjects
from .criteria import PARAMS, EncounterJump, MeanBounds, PlanetCrossing, Removed, element, region_bounds
from .runlog import RunLog

EVENT_COLUMNS = ['particle_name', 'kind', 'param', 'step', 'time_yr', 'value']


def window_steps(log: RunLog, window_yr: float) -> int:
    if log.steps_logged < 2:
        return 1
    step_yr = float(np.median(np.diff(log.times_yr[log.logged])))
    # A window longer than the run would leave no mean at all
    return min(max(3, math.ceil(window_yr / step_yr)), log.steps_logged)


def scan_log(project_dir: str, desig: str, bounds: dict, window_yr: float, planets: list[str],
             jump_da_au: float) -> tuple[list[dict], list[dict]]:
    """Scan one sim's log. Returns (events, escape rows)."""
    log = RunLog(Project(project_dir).log(desig))
    events, rows = [], []
    subjects = log.subject_names()
    if not subjects:
        return events, rows
    window = window_steps(log, window_yr)
    present_planets = set(log.particle_names())
    planet_a = {p: log.track(p).values[:, schema.SMA] for p in planets if p in present_planets}
    bound_rules = [MeanBounds(p, *bounds[p], window) for p in PARAMS]
    other_rules = [Removed(), *(PlanetCrossing(p, a) for p, a in planet_a.items()), EncounterJump(jump_da_au, planet_a)]
    last_yr = float(log.times_yr[log.logged[-1]])

    for name in subjects:
        track = log.track(name)
        ast_name, clone_id = schema.split_particle_name(name)
        row = {'particle_name': name, 'ast_name': ast_name, 'clone_id': clone_id, 'sim_no': int(desig),
               'last_yr': last_yr, 'steps_present': int(track.present.sum())}
        particle_events = []
        for rule in bound_rules:
            mean = rule.mean(track)
            values = element(track, rule.param)[track.present]
            row[f'{rule.param}_min'], row[f'{rule.param}_max'] = values.min(), values.max()
            row[f'{rule.param}_mean_min'], row[f'{rule.param}_mean_max'] = np.nanmin(mean), np.nanmax(mean)
            found = rule(track, mean)
            row[f'{rule.param}_exit_yr'] = found[0].time_yr if found else np.nan
            particle_events += found
        for rule in other_rules:
            particle_events += rule(track)
        removed = [e for e in particle_events if e.kind == 'removed']
        row['removed_yr'] = removed[0].time_yr if removed else np.nan
        for p in planets:
            crossing = [e for e in particle_events if e.kind == 'crossing' and e.param == p]
            row[f'cross_{p}_yr'] = crossing[0].time_yr if crossing else np.nan
        jumps = [e for e in particle_events if e.kind == 'jump']
        row['jump_yr'] = jumps[0].time_yr if jumps else np.nan
        exits = [e for e in particle_events if e.kind == 'bounds']
        first = min(exits, key=lambda e: e.time_yr) if exits else None
        row['first_exit_param'] = first.param if first else ''
        row['first_exit_yr'] = first.time_yr if first else np.nan
        row['escaped'] = bool(exits or removed)
        rows.append(row)
        events += [asdict(e) for e in particle_events]
    return events, rows


def _scan_task(args):
    return scan_log(*args)


def scan_project(project: Project, processes: int | None = None) -> pd.DataFrame:
    cfg = project.config.scan
    bounds = region_bounds(read_subjects(project), cfg.margins, cfg.bounds)
    desigs = [d for d in project.sim_desigs(include_actives=False) if project.log(d).exists()]
    missing = len(project.sim_desigs(include_actives=False)) - len(desigs)
    if missing:
        print(f"{missing} sim(s) have no log yet and aren't scanned")
    args = [(str(project.dir), d, bounds, cfg.window_yr, cfg.crossing_planets, cfg.jump_da_au) for d in desigs]
    if cfg.window_yr > project.config.run.int_length_yr:
        print(f"scan.window_yr ({cfg.window_yr:.3g}) is longer than the run; the whole run is averaged")
    processes = processes or cfg.processes or max(1, (os.cpu_count() or 2) - 1)
    if processes > 1 and len(args) > 1:
        with get_context('spawn').Pool(min(processes, len(args))) as pool:
            results = pool.map(_scan_task, args)
    else:
        results = [_scan_task(a) for a in args]

    events = pd.DataFrame([e for ev, _ in results for e in ev], columns=EVENT_COLUMNS)
    escapes = pd.DataFrame([r for _, rows in results for r in rows])
    if not escapes.empty:
        kinds = read_assignments(project)[['particle_name', 'kind']]
        escapes = escapes.merge(kinds, how='left', on='particle_name')

    project.scan.mkdir(parents=True, exist_ok=True)
    metadata = {'bounds': {k: list(v) for k, v in bounds.items()}, 'window_yr': cfg.window_yr,
                'int_length_yr': project.config.run.int_length_yr, 'sims_scanned': len(desigs),
                'particles': len(escapes), 'escaped': int(escapes['escaped'].sum()) if not escapes.empty else 0}
    with pd.HDFStore(project.scan / schema.EVENTS_FILE, mode='w') as store:
        store.put(schema.EVENTS_KEY, events)
        store.get_storer(schema.EVENTS_KEY).attrs.metadata = metadata
    with pd.HDFStore(project.scan / schema.ESCAPES_FILE, mode='w') as store:
        store.put(schema.ESCAPES_KEY, escapes)
        store.get_storer(schema.ESCAPES_KEY).attrs.metadata = metadata
    return escapes


def read_escapes(project: Project) -> tuple[pd.DataFrame, dict]:
    with pd.HDFStore(project.scan / schema.ESCAPES_FILE, mode='r') as store:
        return store.get(schema.ESCAPES_KEY), store.get_storer(schema.ESCAPES_KEY).attrs.metadata


def read_events(project: Project) -> pd.DataFrame:
    return pd.read_hdf(project.scan / schema.EVENTS_FILE, key=schema.EVENTS_KEY)
