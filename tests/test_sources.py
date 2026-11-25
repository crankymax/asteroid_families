import math

import pandas as pd
import pytest

from asteroid_sim import schema
from asteroid_sim.sources import horizons
from asteroid_sim.sources.subjects import build_subjects, manual_rows
from asteroid_sim.units import AU_PER_DAY_TO_SIM

from conftest import FIXTURES


def test_parse_vectors_by_header():
    values = horizons.parse_vectors((FIXTURES / 'horizons_1303.txt').read_text())
    assert values['X'] == pytest.approx(3.359407193319638)
    assert values['VZ'] == pytest.approx(4.607252720629804e-04)
    assert values['sX'] == pytest.approx(1.17473950e-08)
    assert values['sVZ'] == pytest.approx(6.72251383e-11)


def test_parse_vectors_without_table():
    assert horizons.parse_vectors('No matches found.') is None


def test_horizons_name():
    assert horizons.horizons_name('2004YR21') == '2004 YR21'
    assert horizons.horizons_name('2004 YR21') == '2004 YR21'
    assert horizons.horizons_name('1303') == '1303'


def test_fetch_uses_cache(tmp_path):
    text = (FIXTURES / 'horizons_1303.txt').read_text()
    calls = []

    def fake_request(command, epoch):
        calls.append(command)
        return text if command.startswith('1303') else 'No matches found.'

    cache = tmp_path / 'eph.h5'
    eph = horizons.fetch_ephemerides(['1303', 'nonesuch'], 2451544.5, cache, request=fake_request)
    assert list(eph.ast_name) == ['1303']
    assert eph.VX[0] == pytest.approx(1.316427668169846e-03 * AU_PER_DAY_TO_SIM)
    assert eph.sVX[0] == pytest.approx(1.91418891e-10 * AU_PER_DAY_TO_SIM)
    horizons.fetch_ephemerides(['1303'], 2451544.5, cache, request=fake_request)
    assert calls == ['1303;', 'nonesuch;']


def test_manual_rows_converted():
    rows = manual_rows([{'ast_name': 'P_426', 'X': 1, 'Y': 2, 'Z': 3, 'VX': 1e-3, 'VY': 0, 'VZ': 0}], 2451544.5)
    assert rows.VX[0] == pytest.approx(1e-3 * AU_PER_DAY_TO_SIM)
    assert math.isnan(rows.sX[0])


def test_build_subjects_from_names_offline(tiny_project):
    tiny_project.config.subjects.names = ['1303']
    tiny_project.config.subjects.proper_elements = False
    tiny_project.config.subjects.manual = [{'ast_name': 'P_426', 'X': 2.33, 'Y': -1.8, 'Z': 0.63,
                                            'VX': 4.4e-3, 'VY': 8.9e-3, 'VZ': 1.9e-3, 'abs_mag': 18.0}]
    text = (FIXTURES / 'horizons_1303.txt').read_text()
    fetch = lambda names, epoch, cache: horizons.fetch_ephemerides(names, epoch, cache, request=lambda c, e: text)
    subjects = build_subjects(tiny_project, fetch=fetch)
    assert list(subjects.columns) == schema.SUBJECT_COLUMNS
    assert list(subjects.ast_name) == ['1303', 'P_426']
    assert subjects.diam[1] > 0 and subjects.mass[1] > 0
    assert subjects.abs_mag[0] == 9.46 and subjects.diam[0] > 0
    assert pd.read_hdf(tiny_project.subjects_file).shape == subjects.shape


def test_parse_abs_mag():
    assert horizons.parse_abs_mag((FIXTURES / 'horizons_1303.txt').read_text()) == 9.46
    assert math.isnan(horizons.parse_abs_mag('nothing here'))
