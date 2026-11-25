"""
Step 1: build the standard subjects table, inputs/subjects.h5, from an AFP family, a list of names
or a CSV file, plus any manual rows. This is the only step that uses the network.
"""
import numpy as np
import pandas as pd

from .. import schema
from ..project import Project
from ..units import diameter_m, mass_msol
from . import afp
from .horizons import fetch_ephemerides, to_sim_units


def from_afp_family(project: Project) -> pd.DataFrame:
    cfg = project.config.subjects
    if not cfg.family_id:
        raise ValueError("subjects.family_id is required for source 'afp_family'")
    return afp.family(project.cache, cfg.family_id)


def from_names(names) -> pd.DataFrame:
    return pd.DataFrame({'ast_name': [str(n).strip() for n in names if str(n).strip()]})


def from_csv(path) -> pd.DataFrame:
    """A CSV with an ast_name column. Rows with X..VZ are used as given (AU, AU/day) and not fetched."""
    df = pd.read_csv(path, dtype={'ast_name': str})
    if 'ast_name' not in df:
        raise ValueError(f"{path} has no ast_name column")
    return df


def manual_rows(rows: list[dict], epoch_jd: float) -> pd.DataFrame:
    """Subjects given in full in the config, e.g. P/426. States in AU and AU/day."""
    if not rows:
        return pd.DataFrame(columns=['ast_name', 'epoch_jd', *schema.STATE, *schema.SIGMA])
    df = pd.DataFrame(rows)
    missing = [c for c in ['ast_name', *schema.STATE] if c not in df]
    if missing:
        raise ValueError(f"subjects.manual rows need {missing}")
    for c in schema.SIGMA:
        if c not in df:
            df[c] = np.nan
    df['epoch_jd'] = epoch_jd
    df['ast_name'] = df['ast_name'].astype(str)
    return to_sim_units(df)


def standardise(df: pd.DataFrame, albedo: float, density_gcm3: float) -> pd.DataFrame:
    """Add sizes and masses and return the standard columns, in the standard order"""
    df = df.copy()
    for c in schema.SUBJECT_COLUMNS:
        if c not in df:
            df[c] = np.nan
    has_h = df['abs_mag'].notna()
    df.loc[has_h & df['diam'].isna(), 'diam'] = diameter_m(df.loc[has_h, 'abs_mag'], albedo)
    df.loc[df['mass'].isna(), 'mass'] = mass_msol(df['diam'], density_gcm3)
    df = df[schema.SUBJECT_COLUMNS].reset_index(drop=True)
    df['ast_name'] = df['ast_name'].astype(str)
    numeric = schema.SUBJECT_COLUMNS[1:]
    df[numeric] = df[numeric].astype(float)
    duplicated = df.ast_name[df.ast_name.duplicated()]
    if not duplicated.empty:
        raise ValueError(f"Duplicate subjects: {sorted(set(duplicated))}")
    return df


def build_subjects(project: Project, fetch=fetch_ephemerides) -> pd.DataFrame:
    """Write inputs/subjects.h5. fetch can be replaced for offline tests."""
    cfg = project.config.subjects
    match cfg.source:
        case 'afp_family':
            listed = from_afp_family(project)
        case 'names':
            listed = from_names(cfg.names)
        case 'csv':
            listed = from_csv(project.dir / cfg.csv)
        case _:
            raise ValueError(f"Unknown subjects.source {cfg.source!r}")

    # Proper elements for the scan bounds (the AFP family source already has them)
    if cfg.proper_elements and 'a_P' not in listed:
        listed = listed.merge(afp.proper_elements(project.cache), how='left', on='ast_name')

    # Rows that came with a state don't need Horizons
    given = listed[listed[schema.STATE].notna().all(axis=1)] if set(schema.STATE) <= set(listed) else listed.iloc[:0]
    to_fetch = listed[~listed.ast_name.isin(given.ast_name)]
    if not given.empty:
        given = given.copy()
        for c in schema.SIGMA:
            if c not in given:
                given[c] = np.nan
        given['epoch_jd'] = cfg.epoch_jd
        given = to_sim_units(given)

    project.inputs.mkdir(parents=True, exist_ok=True)
    eph = fetch(list(to_fetch.ast_name), cfg.epoch_jd, project.inputs / schema.EPHEMERIS_FILE)
    fetched = to_fetch.drop(columns=[c for c in [*schema.STATE, *schema.SIGMA, 'epoch_jd'] if c in to_fetch])
    fetched = fetched.merge(eph, how='inner', on='ast_name')

    # Horizons' H when the catalogue didn't give one
    if 'abs_mag' not in fetched:
        fetched['abs_mag'] = np.nan
    fetched['abs_mag'] = fetched['abs_mag'].fillna(fetched.pop('horizons_H'))

    manual = manual_rows(cfg.manual, cfg.epoch_jd)
    frames = [f for f in (given, fetched, manual) if not f.empty]
    if not frames:
        raise ValueError("No subjects with state vectors")
    subjects = standardise(pd.concat(frames, ignore_index=True), cfg.albedo, cfg.density_gcm3)
    subjects.to_hdf(project.subjects_file, key=schema.SUBJECTS_KEY, mode='w', format='table')
    return subjects


def read_subjects(project: Project) -> pd.DataFrame:
    return pd.read_hdf(project.subjects_file, key=schema.SUBJECTS_KEY)
