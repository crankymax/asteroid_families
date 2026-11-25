import numpy as np
import pandas as pd
import pytest

from asteroid_sim import schema
from asteroid_sim.scan.criteria import (EncounterJump, MeanBounds, PlanetCrossing, Removed, region_bounds,
                                        running_mean)
from asteroid_sim.scan.runlog import Track


def make_track(a, e=None, inc=None, present=None):
    n = len(a)
    values = np.zeros((n, schema.N_LOG_VALUES))
    values[:, schema.SMA] = a
    values[:, schema.ECC] = 0.1 if e is None else e
    values[:, schema.INC] = 0.1 if inc is None else inc
    present = np.ones(n, dtype=bool) if present is None else np.asarray(present)
    values[~present] = 0
    steps = np.arange(n)
    return Track('x|0', steps, steps * 10.0, values, present)


def test_oscillation_inside_mean_is_not_an_exit():
    # Osculating a swings outside the bounds every other step, but its mean stays at 3.2
    a = 3.2 + 0.2 * np.where(np.arange(40) % 2, 1, -1)
    track = make_track(a)
    assert not MeanBounds('a', 3.1, 3.3, window=4)(track)
    # The old raw-value rule would have flagged it
    assert (a > 3.3).any()


def test_drift_exits_at_mean_departure():
    a = np.concatenate([np.full(20, 3.2), np.linspace(3.2, 2.6, 20)])
    events = MeanBounds('a', 3.1, 3.3, window=3)(make_track(a))
    assert len(events) == 1 and events[0].param == 'a'
    assert 20 < events[0].step < 40 and events[0].value < 3.1


def test_sin_i_bounds():
    inc = np.concatenate([np.full(10, 0.1), np.full(10, 0.5)])
    events = MeanBounds('sinI', 0.0, 0.2, window=3)(make_track(np.full(20, 3.2), inc=inc))
    assert events and events[0].param == 'sinI'


def test_running_mean_stops_at_removal():
    present = np.array([True] * 6 + [False] * 4)
    mean = running_mean(np.arange(10.0), present, 3)
    assert np.isnan(mean[6:]).all() and not np.isnan(mean[:6]).any()


def test_removed():
    present = [True] * 5 + [False] * 5
    events = Removed()(make_track(np.full(10, 3.2), present=present))
    assert events[0].kind == 'removed' and events[0].step == 5
    assert not Removed()(make_track(np.full(10, 3.2)))


def test_planet_crossing_and_jump():
    a = np.concatenate([np.full(5, 2.0), np.full(5, 1.8), np.full(5, 1.3)])
    e = np.full(15, 0.3)  # Q = 2.6 then 2.34 then 1.69: crosses Mars (1.52) throughout
    mars = np.full(15, 1.52)
    crossing = PlanetCrossing('Mars', mars)(make_track(a, e=e))
    assert crossing[0].step == 0 and crossing[0].param == 'Mars'
    jump = EncounterJump(0.3, {'Mars': mars})(make_track(a, e=e))
    assert jump[0].step == 10 and jump[0].value == pytest.approx(-0.5)


def test_region_bounds():
    subjects = pd.DataFrame({'a_P': [3.1, 3.2], 'e_P': [0.01, 0.1], 'sineI_P': [0.1, 0.12]})
    bounds = region_bounds(subjects, {'a': 0.05, 'e': 0.05, 'sinI': 0.01}, {'sinI': [0.0, 0.3]})
    assert bounds['a'] == pytest.approx((3.05, 3.25))
    assert bounds['e'] == pytest.approx((0.0, 0.15))  # clipped at zero
    assert bounds['sinI'] == (0.0, 0.3)
    with pytest.raises(ValueError, match='scan.bounds.a'):
        region_bounds(pd.DataFrame({'a_P': [np.nan], 'e_P': [0.1], 'sineI_P': [0.1]}), {}, {})
