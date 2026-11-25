import json

import numpy as np
import pytest

from asteroid_sim import schema
from asteroid_sim.config import ProjectConfig
from asteroid_sim.project import Project
from asteroid_sim.units import diameter_m, mass_msol, yr_to_sim, sim_to_yr


def test_particle_names_round_trip():
    assert schema.particle_name('1303', 17) == '1303|17'
    assert schema.split_particle_name('2004 YR21|0') == ('2004 YR21', 0)
    assert schema.split_particle_name('Jupiter') == ('Jupiter', None)
    assert schema.is_subject('1303|0') and not schema.is_subject('Mars')
    with pytest.raises(ValueError):
        schema.particle_name('bad|name', 1)


def test_sim_desig():
    assert schema.sim_desig(7) == '00007'
    assert schema.sim_desig('42') == '00042'
    assert schema.sim_desig('actives') == 'actives'


def test_units():
    assert diameter_m(15.0, 0.25) == pytest.approx(2658.0)
    # 1 km sphere at 1 g/cm³
    assert mass_msol(1000.0, 1.0) == pytest.approx((4 / 3) * np.pi * 0.5e3 ** 3 * 1e3 / 1.98847e30)
    assert sim_to_yr(yr_to_sim(123.0)) == pytest.approx(123.0)


def test_config_round_trip(tmp_path):
    cfg = ProjectConfig(name='x')
    cfg.actives.masses = {'Ceres': 5.21e-10}
    cfg.particles.strategies = ['sigma_clones', 'covariance_clones']
    path = tmp_path / 'project.json'
    cfg.save(path)
    assert ProjectConfig.load(path) == cfg


def test_config_comments_ignored_and_typos_rejected(tmp_path):
    data = {'name': 'x', '_comment': 'notes', 'run': {'int_length_yr': 5, '_why': 'short'}}
    cfg = ProjectConfig.from_dict(data)
    assert cfg.run.int_length_yr == 5.0 and isinstance(cfg.run.int_length_yr, float)
    with pytest.raises(ValueError, match='int_lenght'):
        ProjectConfig.from_dict({'name': 'x', 'run': {'int_lenght_yr': 5}})
    with pytest.raises(ValueError, match='schema_version'):
        ProjectConfig.from_dict({'name': 'x', 'schema_version': 99})


def test_project_create_and_paths(tmp_path):
    project = Project.create(tmp_path / 'p', ProjectConfig(name='p'))
    assert json.loads((project.dir / 'project.json').read_text())['name'] == 'p'
    assert project.log('00001').name == 'pvals_00001.h5'
    assert project.sim_fin('actives').name == 'sim_actives_fin.bin'
    assert project.inputs.is_dir() and project.results.is_dir()
    with pytest.raises(FileExistsError):
        Project.create(tmp_path / 'p', ProjectConfig(name='p'))
