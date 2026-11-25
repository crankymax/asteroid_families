"""
Particle strategies. Each subject gets one or more particles named "<ast_name>|<clone_id>".

clone_id numbering, unique per subject across strategies:
    0                nominal: the ephemeris itself
    1 .. 64          sigma_clones: every ± combination of the six 1σ offsets
    65 .. 64+n_draws covariance_clones: random draws from the 1σ uncertainties
"""
import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .. import schema
from ..config import ParticlesConfig
from ..units import radius_au

NOMINAL_ID = 0
N_SIGMA_CLONES = 2 ** len(schema.STATE)
FIRST_DRAW_ID = 1 + N_SIGMA_CLONES

KIND_NOMINAL = 'nominal'
KIND_SIGMA = 'sigma'
KIND_DRAW = 'draw'


@dataclass(frozen=True)
class ParticleSpec:
    name: str
    ast_name: str
    clone_id: int
    kind: str
    state: tuple[float, float, float, float, float, float]
    mass: float = 0.0
    radius: float = 0.0


def sigma_signs(clone_id: int) -> np.ndarray:
    """Signs applied to (X, Y, Z, VX, VY, VZ) for a sigma clone: bit k of clone_id - 1 set means -σ"""
    if not 1 <= clone_id <= N_SIGMA_CLONES:
        raise ValueError(f"clone_id {clone_id} isn't a sigma clone (1..{N_SIGMA_CLONES})")
    bits = clone_id - 1
    return np.array([-1.0 if bits >> k & 1 else 1.0 for k in range(len(schema.STATE))])


def clone_kind(clone_id: int) -> str:
    if clone_id == NOMINAL_ID:
        return KIND_NOMINAL
    if clone_id < FIRST_DRAW_ID:
        return KIND_SIGMA
    return KIND_DRAW


def _spec(row, clone_id, state, massive) -> ParticleSpec:
    mass = float(row.mass) if massive else 0.0
    radius = float(radius_au(row.diam)) if massive else 0.0
    if massive and not (mass > 0 and radius > 0):
        raise ValueError(f"Subject {row.ast_name} has no mass or diameter, it can't be massive")
    return ParticleSpec(schema.particle_name(row.ast_name, clone_id), row.ast_name, clone_id,
                        clone_kind(clone_id), tuple(float(v) for v in state), mass, radius)


def subject_specs(row, cfg: ParticlesConfig, rng: np.random.Generator) -> list[ParticleSpec]:
    """Particles for one subject (a row of the subjects table)"""
    unknown = set(cfg.strategies) - {'nominal', 'sigma_clones', 'covariance_clones'}
    if unknown:
        raise ValueError(f"Unknown particle strategies {sorted(unknown)}")
    nominal = np.array([getattr(row, c) for c in schema.STATE], dtype=float)
    sigma = np.array([getattr(row, c) for c in schema.SIGMA], dtype=float)
    specs = [_spec(row, NOMINAL_ID, nominal, cfg.massive)]
    clones_wanted = 'sigma_clones' in cfg.strategies or ('covariance_clones' in cfg.strategies and cfg.n_draws)
    if clones_wanted and not np.isfinite(sigma).all():
        warnings.warn(f"Subject {row.ast_name} has no uncertainties, only its nominal particle is used")
        return specs
    if 'sigma_clones' in cfg.strategies:
        specs += [_spec(row, cid, nominal + sigma_signs(cid) * sigma, cfg.massive)
                  for cid in range(1, N_SIGMA_CLONES + 1)]
    if 'covariance_clones' in cfg.strategies:
        # Horizons gives no correlations, so the six components are drawn independently
        draws = nominal + rng.standard_normal((cfg.n_draws, len(nominal))) * sigma
        specs += [_spec(row, FIRST_DRAW_ID + n, state, cfg.massive) for n, state in enumerate(draws)]
    return specs


def generate_specs(subjects: pd.DataFrame, cfg: ParticlesConfig) -> list[ParticleSpec]:
    rng = np.random.default_rng(cfg.seed)
    specs = []
    for row in subjects.itertuples(index=False):
        specs += subject_specs(row, cfg, rng)
    return specs
