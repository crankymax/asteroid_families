import subprocess
import sys

import numpy as np
import pytest

from asteroid_sim import schema
from asteroid_sim.build.packing import build_project, pack, read_assignments
from asteroid_sim.build.particles import (FIRST_DRAW_ID, N_SIGMA_CLONES, generate_specs, sigma_signs)
from asteroid_sim.config import ParticlesConfig

from conftest import synthetic_subjects


def test_sigma_signs():
    assert list(sigma_signs(1)) == [1] * 6
    assert list(sigma_signs(N_SIGMA_CLONES)) == [-1] * 6
    assert list(sigma_signs(2)) == [-1, 1, 1, 1, 1, 1]
    combos = {tuple(sigma_signs(c)) for c in range(1, N_SIGMA_CLONES + 1)}
    assert len(combos) == 64
    with pytest.raises(ValueError):
        sigma_signs(0)


def test_sigma_clones_are_additive_offsets():
    subjects = synthetic_subjects()
    specs = generate_specs(subjects, ParticlesConfig(strategies=['sigma_clones']))
    assert len(specs) == 3 * 65
    assert len({s.name for s in specs}) == len(specs)
    row = subjects.iloc[0]
    nominal = np.array([row[c] for c in schema.STATE])
    sigma = np.array([row[c] for c in schema.SIGMA])
    by_id = {s.clone_id: s for s in specs if s.ast_name == row.ast_name}
    assert np.allclose(by_id[0].state, nominal, rtol=0, atol=0)
    assert np.allclose(np.array(by_id[64].state) - nominal, -sigma, rtol=1e-6, atol=0)
    assert by_id[0].kind == 'nominal' and by_id[5].kind == 'sigma'


def test_covariance_draws_reproducible_and_numbered_after_sigma():
    subjects = synthetic_subjects()
    cfg = ParticlesConfig(strategies=['sigma_clones', 'covariance_clones'], n_draws=4, seed=7)
    a, b = generate_specs(subjects, cfg), generate_specs(subjects, cfg)
    assert a == b
    draws = [s for s in a if s.kind == 'draw']
    assert len(draws) == 12 and min(s.clone_id for s in draws) == FIRST_DRAW_ID


def test_missing_sigma_gives_nominal_only():
    subjects = synthetic_subjects()
    subjects.loc[0, 'sX'] = np.nan
    with pytest.warns(UserWarning, match='no uncertainties'):
        specs = generate_specs(subjects, ParticlesConfig(strategies=['sigma_clones']))
    assert sum(s.ast_name == subjects.ast_name[0] for s in specs) == 1


def test_massive_needs_mass():
    subjects = synthetic_subjects()
    specs = generate_specs(subjects, ParticlesConfig(strategies=['nominal'], massive=True))
    assert all(s.mass > 0 and s.radius > 0 for s in specs)
    subjects.loc[0, 'diam'] = np.nan
    with pytest.raises(ValueError, match='massive'):
        generate_specs(subjects, ParticlesConfig(strategies=['nominal'], massive=True))


def test_pack_round_robin():
    sims = pack(list(range(10)), 3)
    assert [len(s) for s in sims] == [3, 3, 2, 2]
    assert sims[0] == [0, 4, 8]


def test_build_project(tiny_project):
    assignments = build_project(tiny_project)
    assert list(assignments.columns) == schema.ASSIGNMENT_COLUMNS
    assert len(assignments) == 9 and assignments.sim_no.nunique() == 3
    assert tiny_project.sim_desigs() == ['00000', '00001', '00002', 'actives']
    assert read_assignments(tiny_project).equals(assignments)
    # Check one sim in a separate process (REBOUND 5 and several sims per process don't mix)
    row = assignments[assignments.sim_no == 1].iloc[0]
    code = (f"import rebound; s = rebound.Simulation({str(tiny_project.sim_input('00001'))!r}); "
            f"print(s.particles[{int(row.initial_index)}].name, [p.name for p in s.particles[:3]], s.N_active)")
    out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True).stdout
    assert out.split()[0] == row.particle_name
    assert "['Sun', 'Mars', 'Jupiter'] 3" in out


def test_build_refuses_over_results(tiny_project):
    build_project(tiny_project)
    tiny_project.log('00000').write_bytes(b'x')
    with pytest.raises(FileExistsError):
        build_project(tiny_project)
    build_project(tiny_project, force=True)
