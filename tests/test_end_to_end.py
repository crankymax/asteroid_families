"""build -> run (short, LocalBackend) -> status -> scan on the tiny offline project"""
import h5py as h5
import numpy as np
import pytest

from asteroid_sim import schema
from asteroid_sim.__main__ import main
from asteroid_sim.build.packing import build_project, read_assignments
from asteroid_sim.run import status as st
from asteroid_sim.run.backends.local import LocalBackend, run_task
from asteroid_sim.run.backends.base import RunTask
from asteroid_sim.run.runner import run_project
from asteroid_sim.scan.runlog import RunLog
from asteroid_sim.scan.scan import read_escapes, read_events, scan_project


@pytest.fixture
def ran_project(tiny_project):
    build_project(tiny_project)
    statuses = run_project(tiny_project, LocalBackend(2))
    assert all(s.state == st.COMPLETE for s in statuses), statuses
    return tiny_project


def test_logs_have_every_body_named(ran_project):
    assignments = read_assignments(ran_project)
    log = RunLog(ran_project.log('00000'))
    assert log.steps_logged == 20
    assert log.particle_names()[:2] == ['Mars', 'Jupiter']
    assert set(log.subject_names()) == set(assignments[assignments.sim_no == 0].particle_name)
    assert log.attrs['rebound_version'].startswith('5')
    assert RunLog(ran_project.log('actives')).particle_names() == ['Mars', 'Jupiter']


def test_scan(ran_project):
    escapes = scan_project(ran_project, processes=2)
    meta = read_escapes(ran_project)[1]
    assert meta['bounds']['a'] == pytest.approx([3.1, 3.3])
    assert len(escapes) == 9
    by_ast = escapes.groupby('ast_name').escaped.all()
    assert by_ast['marscrosser'] and not by_ast['stable']
    mars = escapes[escapes.ast_name == 'marscrosser']
    assert (mars.first_exit_param == 'a').all() and mars['cross_Mars_yr'].notna().all()
    assert set(escapes.kind) == {'nominal', 'draw'}
    events = read_events(ran_project)
    assert set(events.particle_name) >= set(mars.particle_name)


def test_resume_matches_continuous_run(tiny_project, tmp_path):
    build_project(tiny_project)
    full = RunTask(str(tiny_project.dir), '00001', 2000.0, 100.0)
    # A tiny walltime stops the run after its first logged step
    short = RunTask(str(tiny_project.dir), '00001', 2000.0, 1e-9)
    assert run_task(short) == ('00001', False, '')
    assert st.classify(tiny_project, '00001', 2000.0).state == st.PARTIAL
    LocalBackend(1).submit([full])
    with h5.File(tiny_project.log('00001')) as f:
        resumed = f[schema.LOG_PARTICLES][()]
        assert f.attrs['start_index'] == 0

    for f in tiny_project.results.glob('*00001*'):
        f.unlink()
    LocalBackend(1).submit([full])
    with h5.File(tiny_project.log('00001')) as f:
        continuous = f[schema.LOG_PARTICLES][()]
    np.testing.assert_array_equal(resumed, continuous)


def test_extend_completed_run(tiny_project):
    build_project(tiny_project)
    LocalBackend(1).submit([RunTask(str(tiny_project.dir), '00000', 1000.0, 100.0)])
    assert st.classify(tiny_project, '00000', 2000.0).state == st.PARTIAL
    run_project(tiny_project, LocalBackend(1), 2000.0, only=['00000'])
    log = RunLog(tiny_project.log('00000'))
    assert log.attrs['int_length'] == 2000.0 and log.steps_logged == 40
    assert log.times_yr[-1] == pytest.approx(2000.0)


def test_cli_status_and_dryrun(tiny_project, capsys):
    assert main(['build', str(tiny_project.dir)]) == 0
    assert main(['status', str(tiny_project.dir)]) == 0
    assert "'pending': 4" in capsys.readouterr().out
    assert main(['run', str(tiny_project.dir), '--backend', 'dryrun']) == 0
    out = capsys.readouterr().out
    assert '#PBS -J 0-3' in out and 'run-one' in out


def test_collision_merges_after_loading(tiny_project):
    """REBOUND doesn't save collision_resolve, so a sim loaded from file must have it set again"""
    from asteroid_sim.build.actives import build_base_sim, read_actives
    build_project(tiny_project)
    sim = build_base_sim(tiny_project.config, read_actives(tiny_project))
    jup = sim.particles['Jupiter']
    # Three Jupiter radii out, falling straight in
    sim.add(x=jup.x + 3 * jup.r, y=jup.y, z=jup.z, vx=jup.vx - 0.01, vy=jup.vy, vz=jup.vz, name='impactor|0')
    sim.save_to_file(str(tiny_project.sim_input('00000')), delete_file=True)

    backend = LocalBackend(1)
    backend.submit([RunTask(str(tiny_project.dir), '00000', 2000.0, 100.0)])
    assert backend.results['00000'] == (True, '')
    assert 'impactor|0' not in RunLog(tiny_project.log('00000')).particle_names()
