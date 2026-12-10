"""
Step 3: integrate one simulation and log every body except the Sun.

Walltime-aware: the run stops early with a safety margin and saves, and rerunning resumes from the log's
start_index. start_index == 0 in a saved log means completed, and only a completed run can be extended
to a longer int_length.

REBOUND 5 can corrupt particle names when one process loads more than one simulation file, so run each
sim in its own process. The names are checked after loading.
"""
import os
import time
import warnings
from datetime import timedelta
from math import floor, log10
from pathlib import Path

import h5py as h5
import numpy as np
import rebound

from .. import schema
from ..config import IntegratorConfig
from ..project import Project
from ..units import sim_to_yr, yr_to_sim
from .status import recover_interrupted_save


def load_sim(path: Path, icfg: IntegratorConfig) -> rebound.Simulation:
    """
    Load a sim for integration. REBOUND doesn't save function pointers, and collision_resolve is one:
    a loaded sim raises rebound.Collision instead of merging, so it's set again from the config.
    """
    with warnings.catch_warnings():
        # REBOUND warns on every load; collision_resolve is the only function pointer this package sets
        warnings.filterwarnings('ignore', message='You have to reset function pointers')
        sim = rebound.Simulation(str(path))
    sim.collision_resolve = icfg.collision_resolve
    return sim


def log_steps(int_length_yr: float, steps) -> int:
    """Number of logged steps: from the config, or 'auto' from the magnitude of the integration length"""
    if steps != 'auto':
        return int(steps)
    exp = floor(log10(int_length_yr))
    if exp >= 6:
        return int(int_length_yr / 10 ** (exp - 4))
    return max(int(int_length_yr / 1.0e3), 1)


def run_sim(project: Project, desig: str, int_length_yr: float | None = None,
            max_walltime_h: float | None = None) -> bool:
    """
    Integrate one sim, resuming from its log if there is one.
    :return: True when the integration has completed
    """
    cfg = project.config
    int_length_yr = cfg.run.int_length_yr if int_length_yr is None else int_length_yr
    max_walltime_h = cfg.run.max_walltime_h if max_walltime_h is None else max_walltime_h
    desig = schema.sim_desig(desig)
    start = time.time()
    print(f"+{project.dir.name} {desig} {int_length_yr:.1e}", flush=True)

    state = load_state(project, desig, int_length_yr)
    stop_index = integrate(state, max_walltime_h, archive=_archive_args(project, desig))
    state['clock_time'] += time.time() - start
    save_state(project, desig, state, stop_index)

    print(f"-{project.dir.name} {desig} {int_length_yr:.1e} stop_index:{stop_index} "
          f"duration:{timedelta(seconds=time.time() - start)}", flush=True)
    return stop_index == -1


def _archive_args(project: Project, desig: str):
    interval = project.config.log.archive_interval_yr
    if interval is None:
        return None
    return str(project.results / f'archive_{desig}.bin'), yr_to_sim(interval)


def load_state(project: Project, desig: str, int_length_yr: float) -> dict:
    recover_interrupted_save(project, desig)
    log_file = project.log(desig)
    if log_file.exists():
        return _resume_state(project, desig, log_file, int_length_yr)
    sim = load_sim(project.sim_input(desig), project.config.integrator)
    check_particle_names(sim)
    n_rows = sim.N - schema.FIRST_LOGGED_PARTICLE
    n_steps = log_steps(int_length_yr, project.config.log.steps)
    name_len = max([len(p.name.encode()) for p in sim.particles if p.name] + [1])
    return {'sim': sim, 'int_length': int_length_yr, 'start_index': 0, 'clock_time': 0.0,
            'times': np.linspace(yr_to_sim(int_length_yr) / n_steps, yr_to_sim(int_length_yr), n_steps),
            'energy': np.zeros(n_steps),
            'values': np.zeros((n_steps, n_rows, schema.N_LOG_VALUES)),
            'names': np.zeros((n_steps, n_rows), dtype=f'S{name_len}')}


def _resume_state(project: Project, desig: str, log_file: Path, int_length_yr: float) -> dict:
    print(f"Restarting simulation {desig}")
    with h5.File(log_file, 'r') as log:
        state = {'int_length': float(log.attrs['int_length']), 'start_index': int(log.attrs['start_index']),
                 'clock_time': float(log.attrs['clock_time']), 'times': log[schema.LOG_TIMES][()],
                 'energy': log[schema.LOG_ENERGY][()], 'values': log[schema.LOG_PARTICLES][()],
                 'names': log[schema.LOG_NAMES][()]}
    if state['int_length'] != int_length_yr:
        if state['start_index'] != 0:
            raise RuntimeError(f"Sim {desig} hasn't finished, it can't be extended to {int_length_yr:.3e} yr")
        if int_length_yr < state['int_length']:
            raise RuntimeError(f"Sim {desig} already ran {state['int_length']:.3e} yr")
        _extend(state, int_length_yr)
    sim = load_sim(project.sim_fin(desig), project.config.integrator)
    # The saved sim matches the last logged step (index -1 when the run completed)
    last_names = [n.decode() for n in state['names'][state['start_index'] - 1]]
    check_particle_names(sim, last_names)
    # exact_finish_time=0 overshoots each logged time by less than a step
    last_time = state['times'][state['start_index'] - 1]
    if not last_time <= sim.t < last_time + 2 * abs(sim.dt) + 1e-9 * abs(last_time):
        raise RuntimeError(f"Sim {desig}: the final sim (t={sim.t}) doesn't match the log's last step ({last_time})")
    state['sim'] = sim
    return state


def _extend(state: dict, int_length_yr: float) -> None:
    old_times = state['times']
    step = old_times[1] - old_times[0] if len(old_times) > 1 else old_times[0]
    new_times = np.arange(old_times[-1] + step, yr_to_sim(int_length_yr) + step / 2, step)
    n_new = len(new_times)
    state['start_index'] = len(old_times)
    state['times'] = np.concatenate([old_times, new_times])
    state['energy'] = np.concatenate([state['energy'], np.zeros(n_new)])
    rows = state['values'].shape[1]
    state['values'] = np.concatenate([state['values'], np.zeros((n_new, rows, schema.N_LOG_VALUES))])
    state['names'] = np.concatenate([state['names'], np.zeros((n_new, rows), dtype=state['names'].dtype)])
    state['int_length'] = int_length_yr


def check_particle_names(sim: rebound.Simulation, logged_names: list[str] | None = None) -> None:
    """Stop rather than log values against the wrong particle"""
    names = [p.name or '' for p in sim.particles[schema.FIRST_LOGGED_PARTICLE:]]
    corrupt = '' in names or len(set(names)) != len(names)
    if logged_names is not None:
        # Rows after the remaining particles are empty in the log
        corrupt |= names + [''] * (len(logged_names) - len(names)) != logged_names
    if corrupt:
        raise RuntimeError("Particle names in the simulation file are corrupted. REBOUND 5 can do this when a "
                           "process loads more than one simulation, run each simulation in its own process.")


def integrate(state: dict, max_walltime_h: float, archive=None) -> int:
    """
    Integrate from start_index, logging each step.
    :return: the last logged step if stopped for walltime, -1 when completed
    """
    sim, times, values, names, energy = state['sim'], state['times'], state['values'], state['names'], state['energy']
    cutoff = max_walltime_h * 3600
    # Leave time to write the log and the sim (a 7 day run was once lost while writing)
    margin = 1800 if cutoff > 3600 else cutoff * 0.05
    wall_start = time.time()
    if archive is not None:
        sim.save_to_file(archive[0], interval=archive[1])

    with warnings.catch_warnings(record=True):
        warnings.simplefilter('always')
        for ti in range(state['start_index'], len(times)):
            sim.integrate(times[ti], exact_finish_time=0)
            energy[ti] = sim.energy()
            for i, p in enumerate(sim.particles[schema.FIRST_LOGGED_PARTICLE:]):
                # Rows shift when a particle is removed, so record who is in each row
                names[ti, i] = p.name.encode() if p.name else b''
                orbit = p.orbit()
                values[ti, i] = (p.x, p.y, p.z, p.vx, p.vy, p.vz, orbit.a, orbit.e, orbit.inc, orbit.omega,
                                 orbit.Omega)
            if time.time() - wall_start > cutoff - margin:
                return ti
    return -1


def save_state(project: Project, desig: str, state: dict, stop_index: int) -> None:
    """Write the sim and the log. Both go to temporary files first, so an interrupted write leaves the old pair."""
    fin = project.sim_fin(desig)
    log_file = project.log(desig)
    tmp_fin = fin.with_suffix('.bin.tmp')
    tmp_log = log_file.with_suffix('.h5.tmp')
    state['sim'].save_to_file(str(tmp_fin), delete_file=True)
    with h5.File(tmp_log, 'w') as log:
        log.attrs['simulation'] = desig
        log.attrs['int_length'] = state['int_length']
        log.attrs['start_index'] = stop_index + 1  # The next step is where we start
        log.attrs['clock_time'] = state['clock_time']
        log.attrs['sim_time_yr'] = sim_to_yr(state['sim'].t)
        log.attrs['rebound_version'] = rebound.__version__
        log.attrs['rebound_githash'] = getattr(rebound, '__githash__', '')
        log.create_dataset(schema.LOG_TIMES, data=state['times'])
        log.create_dataset(schema.LOG_ENERGY, data=state['energy'])
        log.create_dataset(schema.LOG_PARTICLES, data=state['values'])
        log.create_dataset(schema.LOG_NAMES, data=state['names'])
    os.replace(tmp_fin, fin)
    os.replace(tmp_log, log_file)
