"""Gallardo's atlas of two-body mean motion resonances, cached locally."""
from pathlib import Path
from urllib import request

import pandas as pd

ATLAS_URL = 'http://www.fisica.edu.uy/~gallardo/atlas/2020/atlas2020.html'
COLSPECS = [(0, 2), (5, 7), (8, 10), (10, 20), (20, 26), (28, 32), (32, 36), (38, 40),
            (41, 52), (53, 64), (65, 76), (77, 92), (93, 103)]
NAMES = ['planet', 'ratio1', 'ratio2', 'sma', 'ecc', 'inc', 'w', 'ln', 'R', 'strength', 'width', 'sigma', 'periods']
DTYPES = {'planet': str, 'ratio1': int, 'ratio2': int, 'sma': float, 'ecc': float, 'inc': float, 'w': float,
          'ln': float, 'R': float, 'strength': float, 'width': float, 'sigma': str, 'periods': float}


def mmr_atlas(cache: Path) -> pd.DataFrame:
    cache = Path(cache)
    h5_file = cache / 'mmr_atlas.h5'
    if h5_file.exists():
        return pd.read_hdf(h5_file, key='mmr_atlas')
    html = cache / 'mmr_2b_atlas.html'
    if not html.exists():
        cache.mkdir(parents=True, exist_ok=True)
        request.urlretrieve(ATLAS_URL, html)
    df = pd.read_fwf(html, skiprows=22, skipfooter=5, names=NAMES, colspecs=COLSPECS, dtype=DTYPES)
    df.to_hdf(h5_file, key='mmr_atlas', mode='w')
    return df
