"""
Offline fixtures: a tiny project with synthetic actives and subjects, so nothing hits the network.
"""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import rebound

from asteroid_sim import schema
from asteroid_sim.config import ProjectConfig
from asteroid_sim.project import Project
from asteroid_sim.sources.subjects import standardise

FIXTURES = Path(__file__).parent / 'fixtures'


def synthetic_actives() -> pd.DataFrame:
    sim = rebound.Simulation()
    sim.add(m=1.0, name='Sun')
    sim.add(m=3.227e-7, a=1.524, e=0.093, inc=0.032, name='Mars')
    sim.add(m=9.548e-4, a=5.203, e=0.048, inc=0.023, name='Jupiter')
    sim.move_to_com()
    return pd.DataFrame([{'name': p.name, 'm': p.m, 'r': 0.0, 'x': p.x, 'y': p.y, 'z': p.z,
                          'vx': p.vx, 'vy': p.vy, 'vz': p.vz} for p in sim.particles],
                        columns=schema.ACTIVES_COLUMNS)


# name: (a, e, inc, Omega, omega, f)
SUBJECT_ORBITS = {
    'stable': (3.20, 0.10, 0.10, 0.3, 1.0, 0.5),
    'marscrosser': (1.90, 0.40, 0.10, 1.3, 2.0, 2.5),
    '2004YR21': (3.18, 0.11, 0.11, 2.3, 0.4, 4.0),
}


def synthetic_subjects() -> pd.DataFrame:
    sim = rebound.Simulation()
    sim.add(m=1.0)
    rows = []
    for name, (a, e, inc, node, peri, f) in SUBJECT_ORBITS.items():
        sim.add(a=a, e=e, inc=inc, Omega=node, omega=peri, f=f)
        p = sim.particles[-1]
        rows.append({'ast_name': name, 'epoch_jd': 2451544.5, 'X': p.x, 'Y': p.y, 'Z': p.z,
                     'VX': p.vx, 'VY': p.vy, 'VZ': p.vz,
                     'sX': 1e-8, 'sY': 2e-8, 'sZ': 3e-8, 'sVX': 1e-9, 'sVY': 2e-9, 'sVZ': 3e-9,
                     # All catalogued as family members near the stable orbit
                     'a_P': 3.2, 'e_P': 0.10 if name != '2004YR21' else 0.11, 'sineI_P': 0.10,
                     'abs_mag': 12.0})
    return standardise(pd.DataFrame(rows), albedo=0.05, density_gcm3=2.0)


def tiny_config(name='tiny') -> ProjectConfig:
    cfg = ProjectConfig(name=name)
    cfg.subjects.source = 'names'
    cfg.actives.bodies = ['Sun', 'Mars', 'Jupiter']
    cfg.particles.strategies = ['nominal', 'covariance_clones']
    cfg.particles.n_draws = 2
    cfg.particles.per_sim = 3
    cfg.log.steps = 20
    cfg.run.int_length_yr = 2000.0
    cfg.run.processes = 2
    cfg.scan.window_yr = 300.0
    cfg.scan.margins = {'a': 0.1, 'e': 0.05, 'sinI': 0.05}
    return cfg


@pytest.fixture
def tiny_project(tmp_path) -> Project:
    """A project with subjects and actives in place, ready to build"""
    project = Project.create(tmp_path / 'tiny', tiny_config())
    synthetic_subjects().to_hdf(project.subjects_file, key=schema.SUBJECTS_KEY, mode='w', format='table')
    synthetic_actives().to_hdf(project.actives_file, key=schema.ACTIVES_KEY, mode='w')
    return project


def write_log(project: Project, desig: str, n_steps=10, start_index=0, int_length=1000.0, names=('a|0', 'b|0'),
              fin=True) -> Path:
    """A minimal valid log (and final sim file) for status tests"""
    import h5py as h5
    path = project.log(desig)
    with h5.File(path, 'w') as f:
        f.attrs['simulation'] = desig
        f.attrs['int_length'] = int_length
        f.attrs['start_index'] = start_index
        f.attrs['clock_time'] = 1.0
        f.create_dataset(schema.LOG_TIMES, data=np.linspace(1, int_length * 2 * np.pi, n_steps))
        f.create_dataset(schema.LOG_ENERGY, data=np.zeros(n_steps))
        f.create_dataset(schema.LOG_PARTICLES, data=np.zeros((n_steps, len(names), schema.N_LOG_VALUES)))
        f.create_dataset(schema.LOG_NAMES, data=np.array([[n.encode() for n in names]] * n_steps))
    if fin:
        project.sim_fin(desig).write_bytes(b'not empty')
    return path
