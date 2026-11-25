"""Asteroid Families Portal (AFP) family members and synthetic proper elements, cached locally."""
from pathlib import Path
from urllib import request

import pandas as pd

AFP_URL = 'http://asteroids.matf.bg.ac.rs/fam'
FILES = {'afp.fam.members.txt': f'{AFP_URL}/families/afp.fam.members',
         'afp.num.pro.txt': f'{AFP_URL}/proper/may2022/afp.num.pro',
         'afp.mult.pro.txt': f'{AFP_URL}/proper/may2022/afp.mult.pro'}

MEMBER_COLSPECS = [(0, 11), (14, 20), (23, 34), (37, 48), (51, 62), (64, 72)]
MEMBER_NAMES = ['ast_name', 'abs_mag', 'a_P', 'e_P', 'sineI_P', 'family_id']
MEMBER_DTYPES = {'ast_name': str, 'abs_mag': float, 'a_P': float, 'e_P': float, 'sineI_P': float, 'family_id': str}

PROPER_COLSPECS = [(0, 11), (12, 18), (20, 30), (31, 41), (42, 52), (53, 64), (65, 77), (78, 90),
                   (91, 101), (102, 108)]
PROPER_NAMES = ['ast_name', 'abs_mag', 'a_P', 'e_P', 'sineI_P', 'n', 'g', 's', 'lyap_time', 'my_int_time']
PROPER_DTYPES = {'ast_name': str, 'abs_mag': float, 'a_P': float, 'e_P': float, 'sineI_P': float,
                 'n': float, 'g': float, 's': float, 'lyap_time': float, 'my_int_time': float}


def _download(cache: Path, file_name: str) -> Path:
    local = cache / file_name
    if not local.exists():
        cache.mkdir(parents=True, exist_ok=True)
        request.urlretrieve(FILES[file_name], local)
    return local


def family_members(cache: Path) -> pd.DataFrame:
    """Every AFP family member: ast_name, abs_mag, a_P, e_P, sineI_P, family_id"""
    cache = Path(cache)
    h5_file = cache / 'afp_families.h5'
    if h5_file.exists():
        return pd.read_hdf(h5_file, key='afp_families')
    df = pd.read_fwf(_download(cache, 'afp.fam.members.txt'), skiprows=1, colspecs=MEMBER_COLSPECS,
                     names=MEMBER_NAMES, dtype=MEMBER_DTYPES)
    df.to_hdf(h5_file, key='afp_families', mode='w')
    return df


def proper_elements(cache: Path) -> pd.DataFrame:
    """Synthetic proper elements for numbered and multi-opposition asteroids"""
    cache = Path(cache)
    h5_file = cache / 'afp_proper_elements.h5'
    if h5_file.exists():
        return pd.read_hdf(h5_file, key='afp_proper_elements')
    frames = [pd.read_fwf(_download(cache, f), names=PROPER_NAMES, colspecs=PROPER_COLSPECS, dtype=PROPER_DTYPES)
              for f in ('afp.num.pro.txt', 'afp.mult.pro.txt')]
    df = pd.concat(frames, ignore_index=True)
    df.to_hdf(h5_file, key='afp_proper_elements', mode='w')
    return df


def family(cache: Path, family_id: str) -> pd.DataFrame:
    """Members of one family with their proper elements"""
    members = family_members(cache)
    members = members[members.family_id == str(family_id)]
    if members.empty:
        raise ValueError(f"AFP has no family {family_id}")
    return members[['ast_name']].merge(proper_elements(cache), how='left', on='ast_name')
