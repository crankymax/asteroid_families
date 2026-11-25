"""
JPL Horizons state vectors with their 1σ uncertainties. Results are cached in the project,
so only missing asteroids are fetched.
"""
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from .. import schema
from ..units import AU_PER_DAY_TO_SIM

HORIZONS_URL = 'https://ssd.jpl.nasa.gov/api/horizons.api'
# Horizons column label -> subjects column
LABELS = {'X': 'X', 'Y': 'Y', 'Z': 'Z', 'VX': 'VX', 'VY': 'VY', 'VZ': 'VZ',
          'X_s': 'sX', 'Y_s': 'sY', 'Z_s': 'sZ', 'VX_s': 'sVX', 'VY_s': 'sVY', 'VZ_s': 'sVZ'}
VELOCITY_COLUMNS = ['VX', 'VY', 'VZ', 'sVX', 'sVY', 'sVZ']
EPHEMERIS_COLUMNS = ['ast_name', 'epoch_jd', *schema.STATE, *schema.SIGMA, 'horizons_H']
ABS_MAG = re.compile(r'(?<![A-Za-z_])H=\s*(-?[0-9.]+)')


def horizons_name(ast_name: str) -> str:
    """AFP writes multi-opposition designations without the space Horizons needs: '2004YR21' -> '2004 YR21'"""
    if not ast_name.isdigit() and len(ast_name) > 4 and ast_name[:4].isdigit() and ast_name[4] != ' ':
        return f'{ast_name[:4]} {ast_name[4:]}'
    return ast_name


def request_vectors(command: str, epoch_jd: float, timeout: float = 60) -> str:
    params = {'format': 'json', 'COMMAND': f"'{command}'", 'MAKE_EPHEM': 'YES', 'EPHEM_TYPE': 'VECTORS',
              'CENTER': '500@0', 'TLIST_TYPE': 'JD', 'TIME_TYPE': 'TDB', 'TLIST': f'{epoch_jd}',
              'VEC_TABLE': '2X', 'REF_SYSTEM': 'ICRF', 'REF_PLANE': 'ECLIPTIC', 'VEC_CORR': 'NONE',
              'OUT_UNITS': 'AU-D', 'VEC_LABELS': 'YES', 'VEC_DELTA_T': 'NO', 'CSV_FORMAT': 'YES',
              'OBJ_DATA': 'YES'}
    r = requests.get(HORIZONS_URL, params=params, timeout=timeout)
    r.raise_for_status()
    return r.json()['result']


def parse_vectors(result: str) -> dict[str, float] | None:
    """
    Parse a Horizons CSV vector table with uncertainties.
    :return: {X..VZ, sX..sVZ} in AU and AU/day (NaN where Horizons gives n.a.), or None if there's no table
    """
    lines = result.splitlines()
    try:
        soe = lines.index('$$SOE')
    except ValueError:
        return None
    header = next((ln for ln in reversed(lines[:soe]) if 'JDTDB' in ln), None)
    if header is None:
        return None
    labels = [h.strip() for h in header.split(',')]
    values = [v.strip() for v in lines[soe + 1].split(',')]
    # The header writes 'JDTDB  Calendar Date (TDB)' as one field but the data has two, so align from the right
    labels = [''] * (len(values) - len(labels)) + labels
    row = dict(zip(labels, values))
    parsed = {}
    for label, column in LABELS.items():
        text = row.get(label)
        if text is None:
            return None
        try:
            parsed[column] = float(text)
        except ValueError:
            parsed[column] = math.nan
    return parsed


def parse_abs_mag(result: str) -> float:
    """Absolute magnitude H from the object data block, NaN if there isn't one"""
    found = ABS_MAG.search(result.split('$$SOE')[0])
    return float(found.group(1)) if found else math.nan


def to_sim_units(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df[VELOCITY_COLUMNS] = df[VELOCITY_COLUMNS] * AU_PER_DAY_TO_SIM
    return df


def fetch_ephemerides(names, epoch_jd: float, cache_file: Path, request=request_vectors) -> pd.DataFrame:
    """
    State vectors and uncertainties in REBOUND units (AU, AU/(yr/2π)) for the named asteroids.
    Names already in cache_file at this epoch aren't fetched again.
    :return: ephemerides for the names that Horizons could resolve
    """
    cache = _read_cache(cache_file, epoch_jd)
    missing = [n for n in dict.fromkeys(names) if n not in set(cache.ast_name)]
    fetched, not_found = [], []
    for n, ast_name in enumerate(missing):
        result = request(f'{horizons_name(ast_name)};', epoch_jd)
        values = parse_vectors(result)
        if values is None or any(math.isnan(values[c]) for c in schema.STATE):
            not_found.append(ast_name)
        else:
            fetched.append({'ast_name': ast_name, 'epoch_jd': epoch_jd, **values, 'horizons_H': parse_abs_mag(result)})
        # Save as we go so an interrupted download resumes
        if fetched and (n % 50 == 49 or n == len(missing) - 1):
            cache = pd.concat([cache, to_sim_units(pd.DataFrame(fetched, columns=EPHEMERIS_COLUMNS))],
                              ignore_index=True)
            fetched = []
            cache.to_hdf(cache_file, key=schema.EPHEMERIS_KEY, mode='w')
    if not_found:
        print(f"No Horizons vectors for {len(not_found)} asteroid(s): {not_found[:20]}")
    wanted = cache[cache.ast_name.isin(set(names))]
    return wanted.reset_index(drop=True)


def _read_cache(cache_file: Path, epoch_jd: float) -> pd.DataFrame:
    if Path(cache_file).exists():
        cache = pd.read_hdf(cache_file, key=schema.EPHEMERIS_KEY).reindex(columns=EPHEMERIS_COLUMNS)
        return cache[np.isclose(cache.epoch_jd, epoch_jd)].reset_index(drop=True)
    return pd.DataFrame({c: pd.Series(dtype=str if c == 'ast_name' else float) for c in EPHEMERIS_COLUMNS})
