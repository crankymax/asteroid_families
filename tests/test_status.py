import csv

import pytest

from asteroid_sim.build.packing import build_project
from asteroid_sim.run import status as st

from conftest import write_log


def test_classification(tiny_project):
    build_project(tiny_project)
    p = tiny_project
    write_log(p, '00000', start_index=0, int_length=2000.0)
    write_log(p, '00001', start_index=4, int_length=2000.0)
    p.log('00002').write_bytes(b'garbage')
    p.sim_fin('00002').write_bytes(b'x')
    write_log(p, 'actives', start_index=0, int_length=1000.0)
    states = {s.desig: s.state for s in st.project_status(p, 2000.0)}
    assert states == {'00000': st.COMPLETE, '00001': st.PARTIAL, '00002': st.CORRUPT, 'actives': st.PARTIAL}


def test_log_without_fin_is_corrupt(tiny_project):
    build_project(tiny_project)
    write_log(tiny_project, '00000', fin=False)
    assert st.classify(tiny_project, '00000', 1000.0).state == st.CORRUPT
    assert st.classify(tiny_project, '00001', 1000.0).state == st.PENDING


def test_quarantine_renames_and_records(tiny_project):
    build_project(tiny_project)
    p = tiny_project
    p.log('00002').write_bytes(b'garbage')
    p.sim_fin('00002').write_bytes(b'x')
    statuses = st.quarantine_corrupt(p, st.project_status(p))
    assert {s.desig: s.state for s in statuses}['00002'] == st.PENDING
    assert not p.log('00002').exists() and not p.sim_fin('00002').exists()
    assert len(list(p.results.glob('pvals_00002.suspect-*.h5'))) == 1
    assert len(list(p.results.glob('sim_00002_fin.suspect-*.bin'))) == 1
    rows = list(csv.DictReader(open(p.results / 'suspect_logs.csv')))
    assert rows[0]['sim'] == '00002' and 'unreadable' in rows[0]['reason']
    # Renamed logs aren't picked up again
    assert st.classify(p, '00002', 1000.0).state == st.PENDING


def test_recover_interrupted_save(tiny_project):
    p = tiny_project
    write_log(p, '00000', start_index=3)
    # Killed after the sim was replaced but before the log was: the complete new log is in .tmp
    new_log = p.log('00000').with_suffix('.h5.tmp')
    p.log('00000').rename(new_log)
    write_log(p, '00000', start_index=2, fin=False)
    st.recover_interrupted_save(p, '00000')
    assert not new_log.exists()
    assert st.classify(p, '00000', 1000.0).progress == pytest.approx(0.3)
    # Killed while writing: both temporary files are dropped and the old pair kept
    p.sim_fin('00000').with_suffix('.bin.tmp').write_bytes(b'partial')
    p.log('00000').with_suffix('.h5.tmp').write_bytes(b'partial')
    st.recover_interrupted_save(p, '00000')
    assert not list(p.results.glob('*.tmp'))
    assert st.classify(p, '00000', 1000.0).state == st.PARTIAL
