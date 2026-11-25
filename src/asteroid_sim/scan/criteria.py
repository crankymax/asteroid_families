"""
Anomaly criteria. Each looks at one particle's track and returns Events.

The element bounds use a running mean of the osculating elements, compared with the subjects'
proper-element region plus a margin, so short-period oscillation doesn't count as leaving the family.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .. import schema
from .runlog import Track

PARAMS = {'a': 'a_P', 'e': 'e_P', 'sinI': 'sineI_P'}


@dataclass(frozen=True)
class Event:
    particle_name: str
    kind: str        # bounds | removed | crossing | jump
    param: str       # a, e or sinI for bounds; the planet for crossing; '' otherwise
    step: int
    time_yr: float
    value: float


def element(track: Track, param: str) -> np.ndarray:
    match param:
        case 'a':
            return track.values[:, schema.SMA]
        case 'e':
            return track.values[:, schema.ECC]
        case 'sinI':
            return np.sin(track.values[:, schema.INC])
    raise ValueError(f"Unknown element {param!r}")


def running_mean(values: np.ndarray, present: np.ndarray, window: int) -> np.ndarray:
    """Centred running mean over the steps the particle is present; NaN once it's gone"""
    out = np.full(len(values), np.nan)
    n = int(present.sum())  # particles don't come back, so present is a prefix
    if n:
        out[:n] = pd.Series(values[:n]).rolling(window, center=True, min_periods=window // 2 + 1).mean().to_numpy()
    return out


def region_bounds(subjects: pd.DataFrame, margins: dict[str, float],
                  overrides: dict[str, list[float]]) -> dict[str, tuple[float, float]]:
    """The subjects' proper-element region plus margins, unless the config gives explicit bounds"""
    bounds = {}
    for param, column in PARAMS.items():
        if param in overrides:
            lo, hi = overrides[param]
        else:
            proper = subjects[column].dropna() if column in subjects else pd.Series(dtype=float)
            if proper.empty:
                raise ValueError(f"No proper {param} for the subjects; set scan.bounds.{param} in project.json")
            margin = margins.get(param, 0.0)
            lo, hi = proper.min() - margin, proper.max() + margin
        if param != 'a':
            lo = max(lo, 0.0)
        bounds[param] = (float(lo), float(hi))
    return bounds


@dataclass(frozen=True)
class MeanBounds:
    param: str
    lo: float
    hi: float
    window: int  # steps

    def mean(self, track: Track) -> np.ndarray:
        return running_mean(element(track, self.param), track.present, self.window)

    def __call__(self, track: Track, mean: np.ndarray | None = None) -> list[Event]:
        mean = self.mean(track) if mean is None else mean
        outside = np.flatnonzero((mean < self.lo) | (mean > self.hi))
        if not len(outside):
            return []
        i = outside[0]
        return [Event(track.name, 'bounds', self.param, int(track.steps[i]), float(track.times_yr[i]), float(mean[i]))]


@dataclass(frozen=True)
class Removed:
    def __call__(self, track: Track) -> list[Event]:
        i = track.removed_index
        if i is None:
            return []
        return [Event(track.name, 'removed', '', int(track.steps[i]), float(track.times_yr[i]), np.nan)]


def crossing_mask(track: Track, planet_a: np.ndarray) -> np.ndarray:
    """q < a_planet < Q at each step the particle is present"""
    a, e = track.values[:, schema.SMA], track.values[:, schema.ECC]
    q, big_q = a * (1 - e), a * (1 + e)
    return track.present & (a > 0) & (q < planet_a) & (planet_a < big_q)


@dataclass(frozen=True)
class PlanetCrossing:
    planet: str
    planet_a: np.ndarray  # planet's a at the same logged steps

    def __call__(self, track: Track) -> list[Event]:
        crossing = np.flatnonzero(crossing_mask(track, self.planet_a))
        if not len(crossing):
            return []
        i = crossing[0]
        return [Event(track.name, 'crossing', self.planet, int(track.steps[i]), float(track.times_yr[i]),
                      float(self.planet_a[i]))]


@dataclass(frozen=True)
class EncounterJump:
    """A change in a larger than threshold between logged steps while the orbit crosses a planet's"""
    threshold_au: float
    planet_a: dict[str, np.ndarray]

    def __call__(self, track: Track) -> list[Event]:
        if not self.planet_a or len(track.steps) < 2:
            return []
        crossing = np.zeros(len(track.steps), dtype=bool)
        for a_p in self.planet_a.values():
            crossing |= crossing_mask(track, a_p)
        a = track.values[:, schema.SMA]
        both = track.present[1:] & track.present[:-1]
        jumps = np.flatnonzero(both & (crossing[1:] | crossing[:-1]) & (np.abs(np.diff(a)) > self.threshold_au))
        if not len(jumps):
            return []
        i = jumps[0] + 1
        return [Event(track.name, 'jump', '', int(track.steps[i]), float(track.times_yr[i]), float(a[i] - a[i - 1]))]
