"""
Step 2: spread the particles over simulation files and write inputs/sim_NNNNN.bin,
inputs/sim_actives.bin and the single inputs/assignments.h5.
"""
import math
import warnings

import pandas as pd
import rebound

from .. import schema
from ..project import Project
from ..sources.subjects import read_subjects
from .actives import build_base_sim, read_actives
from .particles import ParticleSpec, generate_specs


def pack(specs: list[ParticleSpec], per_sim: int) -> list[list[ParticleSpec]]:
    """
    Deal the particles round-robin, so the clones of one asteroid are spread over different sims
    and a failed sim doesn't lose all of them.
    """
    if per_sim < 1:
        raise ValueError("particles.per_sim must be at least 1")
    n_sims = max(1, math.ceil(len(specs) / per_sim))
    sims = [[] for _ in range(n_sims)]
    for n, spec in enumerate(specs):
        sims[n % n_sims].append(spec)
    return sims


def add_particles(base_sim: rebound.Simulation, specs: list[ParticleSpec], massive: bool) -> rebound.Simulation:
    with warnings.catch_warnings():
        # copy() goes through a binary file and REBOUND warns about function pointers; none are set here
        warnings.filterwarnings('ignore', message='You have to reset function pointers')
        sim = base_sim.copy()
    for spec in specs:
        x, y, z, vx, vy, vz = spec.state
        sim.add(m=spec.mass, r=spec.radius, x=x, y=y, z=z, vx=vx, vy=vy, vz=vz, name=spec.name)
    if massive:
        # Every particle is active, so the asteroids perturb the planets and each other
        sim.N_active = sim.N
        sim.move_to_com()
    return sim


def build_project(project: Project, force: bool = False) -> pd.DataFrame:
    """
    Build every input sim from the cached subjects and actives. Returns the assignments.
    Refuses to rebuild over existing results unless force, as the logs would no longer match the inputs.
    """
    cfg = project.config
    if not force and any(project.results.glob('pvals_*.h5')):
        raise FileExistsError(f"{project.results} has run logs; move them or use force to rebuild")
    for stale in project.inputs.glob('sim_*.bin'):
        stale.unlink()
    base_sim = build_base_sim(cfg, read_actives(project))
    n_active = base_sim.N
    base_sim.save_to_file(str(project.sim_input(schema.ACTIVES_DESIG)))

    specs = generate_specs(read_subjects(project), cfg.particles)
    rows = []
    for sim_no, sim_specs in enumerate(pack(specs, cfg.particles.per_sim)):
        sim = add_particles(base_sim, sim_specs, cfg.particles.massive)
        sim.save_to_file(str(project.sim_input(schema.sim_desig(sim_no))))
        rows += [[sim_no, s.name, s.ast_name, s.clone_id, s.kind, n_active + i] for i, s in enumerate(sim_specs)]

    assignments = pd.DataFrame(rows, columns=schema.ASSIGNMENT_COLUMNS)
    assignments.to_hdf(project.assignments_file, key=schema.ASSIGNMENTS_KEY, mode='w', format='table',
                       data_columns=['sim_no', 'ast_name'])
    return assignments


def read_assignments(project: Project) -> pd.DataFrame:
    return pd.read_hdf(project.assignments_file, key=schema.ASSIGNMENTS_KEY)
