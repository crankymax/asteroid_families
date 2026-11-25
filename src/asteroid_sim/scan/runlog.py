"""Read a run log and follow particles through it by name."""
from dataclasses import dataclass
from pathlib import Path

import h5py as h5
import numpy as np
import pandas as pd

from .. import schema
from ..units import sim_to_yr


@dataclass
class Track:
    name: str
    steps: np.ndarray      # logged step indices
    times_yr: np.ndarray   # time of each step
    values: np.ndarray     # values[step, LOG_VALUES], zeros once the particle is gone
    present: np.ndarray    # True while the particle is in the sim

    @property
    def removed_index(self) -> int | None:
        """Index into steps of the first step without the particle, None if it's there to the end"""
        gone = np.flatnonzero(~self.present)
        return int(gone[0]) if len(gone) else None


class RunLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        with h5.File(self.path, 'r') as f:
            self.attrs = dict(f.attrs)
            self.times = f[schema.LOG_TIMES][()]
            self.energy = f[schema.LOG_ENERGY][()]
            self.values = f[schema.LOG_PARTICLES][()]
            self.names = f[schema.LOG_NAMES][()]
        # Steps the run has reached have at least one named row (or nothing left at all after the start)
        self.logged = np.flatnonzero((self.names != b'').any(axis=1))
        self._rows: dict[bytes, np.ndarray] | None = None

    @property
    def desig(self) -> str:
        return str(self.attrs['simulation'])

    @property
    def steps_logged(self) -> int:
        return len(self.logged)

    @property
    def times_yr(self) -> np.ndarray:
        return sim_to_yr(self.times)

    def particle_names(self) -> list[str]:
        """Every particle in the log, in first-seen row order"""
        if not self.steps_logged:
            return []
        return [n.decode() for n in self.names[self.logged[0]] if n]

    def subject_names(self) -> list[str]:
        return [n for n in self.particle_names() if schema.is_subject(n)]

    def track(self, name: str) -> Track:
        """Values of one particle at each logged step. Rows shift when a particle is removed, so match by name."""
        match = self.names[self.logged] == name.encode()
        if not match.any():
            raise KeyError(f"Particle {name} isn't in {self.path.name}")
        present = match.any(axis=1)
        rows = match.argmax(axis=1)
        values = np.zeros((len(self.logged), self.values.shape[2]))
        values[present] = self.values[self.logged[present], rows[present]]
        return Track(name, self.logged, self.times_yr[self.logged], values, present)

    def planet_tracks(self, names: list[str] | None = None) -> dict[str, Track]:
        names = names if names is not None else [n for n in self.particle_names() if not schema.is_subject(n)]
        return {n: self.track(n) for n in names}

    def state_at(self, step: int) -> pd.DataFrame:
        """Every logged body at one step (the Sun isn't logged; rebuild it from the centre of mass)"""
        names = self.names[step]
        rows = np.flatnonzero(names != b'')
        df = pd.DataFrame(self.values[step, rows], columns=schema.LOG_VALUES)
        df.insert(0, 'name', [n.decode() for n in names[rows]])
        return df
