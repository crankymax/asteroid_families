"""
Project configuration: dataclasses that round-trip to project.json.

Keys starting with '_' are ignored, so "_comment" fields can be used as notes.
Unknown keys raise, so a typo doesn't silently fall back to a default.
"""
import dataclasses
import json
import types
import typing
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA_VERSION = 1


@dataclass
class SubjectsConfig:
    # afp_family | names | csv
    source: str = 'afp_family'
    family_id: str | None = None
    names: list[str] = field(default_factory=list)
    csv: str | None = None
    # Extra subjects given as full rows (ast_name, X..VZ, sX..sVZ in AU and AU/day, optional abs_mag)
    manual: list[dict] = field(default_factory=list)
    # Attach AFP proper elements (needed for the scan bounds)
    proper_elements: bool = True
    epoch_jd: float = 2451544.5
    albedo: float = 0.0387
    density_gcm3: float = 3.2
    # Where downloaded catalogues are kept; relative to the project, shareable between projects
    cache_dir: str = 'inputs/cache'


@dataclass
class ActivesConfig:
    bodies: list[str] = field(default_factory=lambda: ['Sun', 'Mars', 'Jupiter', 'Saturn', 'Uranus', 'Neptune'])
    # Masses in solar masses for bodies Horizons gives no mass for, e.g. {"Ceres": 5.21e-10}
    masses: dict[str, float] = field(default_factory=dict)
    # Horizons identifiers when they differ from the body name, e.g. {"Ceres": "1;"}
    horizons_ids: dict[str, str] = field(default_factory=dict)


@dataclass
class IntegratorConfig:
    name: str = 'mercurius'
    dt_period_of: str = 'Mars'
    dt_fraction: float = 30
    # Full width of the box; particles outside are removed (open boundary)
    root_size_au: float = 120.0
    collision: str = 'direct'
    collision_resolve: str = 'merge'
    boundary: str = 'open'


@dataclass
class ParticlesConfig:
    # Any of: nominal, sigma_clones, covariance_clones
    strategies: list[str] = field(default_factory=lambda: ['sigma_clones'])
    # Subjects get mass and radius, and every particle is active
    massive: bool = False
    per_sim: int = 5
    # covariance_clones: number of random draws per subject and the seed
    n_draws: int = 0
    seed: int = 1


@dataclass
class LogConfig:
    # 'auto' or the number of logged steps over the integration
    steps: str | int = 'auto'
    archive_interval_yr: float | None = None


@dataclass
class RunConfig:
    int_length_yr: float = 1.0e9
    max_walltime_h: float = 168.0
    # Local processes; None means cores - 1
    processes: int | None = None


@dataclass
class ScanConfig:
    # Running mean window for the element bounds
    window_yr: float = 1.0e6
    # Margin added to the proper-element region of the subjects
    margins: dict[str, float] = field(default_factory=lambda: {'a': 0.05, 'e': 0.05, 'sinI': 0.03})
    # Explicit bounds override the proper-element region, e.g. {"a": [2.1, 3.3]}
    bounds: dict[str, list[float]] = field(default_factory=dict)
    # Report q < a_planet < Q crossings for these planets
    crossing_planets: list[str] = field(default_factory=lambda: ['Mars', 'Jupiter'])
    # Change in a (AU) between logged steps that counts as an encounter jump while crossing
    jump_da_au: float = 0.05
    processes: int | None = None


@dataclass
class ClusterConfig:
    project_code: str = ''
    queue: str = 'default'
    job_name: str = 'asteroid_sim'
    ncpus: int = 1
    mem: str = '4gb'
    walltime_h: float = 168.0
    email: str = ''
    # Lines run before python, e.g. ["module load python/3.13"]
    setup_lines: list[str] = field(default_factory=list)
    python: str = 'python'
    submit_cmd: str = 'qsub'
    # Largest PBS array; bigger submissions are split
    max_array: int = 1000


@dataclass
class ProjectConfig:
    name: str
    schema_version: int = SCHEMA_VERSION
    # Parent project directory for follow-up (child) projects, relative to this project
    parent: str | None = None
    subjects: SubjectsConfig = field(default_factory=SubjectsConfig)
    actives: ActivesConfig = field(default_factory=ActivesConfig)
    integrator: IntegratorConfig = field(default_factory=IntegratorConfig)
    particles: ParticlesConfig = field(default_factory=ParticlesConfig)
    log: LogConfig = field(default_factory=LogConfig)
    run: RunConfig = field(default_factory=RunConfig)
    scan: ScanConfig = field(default_factory=ScanConfig)
    cluster: ClusterConfig = field(default_factory=ClusterConfig)

    @classmethod
    def from_dict(cls, data: dict) -> 'ProjectConfig':
        cfg = _build(cls, data, 'project')
        if cfg.schema_version != SCHEMA_VERSION:
            raise ValueError(f"project.json schema_version {cfg.schema_version}, expected {SCHEMA_VERSION}")
        return cfg

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def load(cls, path: Path) -> 'ProjectConfig':
        with open(path) as f:
            return cls.from_dict(json.load(f))

    def save(self, path: Path) -> None:
        with open(path, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
            f.write('\n')


def _build(cls, data: dict, where: str):
    if not isinstance(data, dict):
        raise ValueError(f"{where} must be a JSON object")
    hints = typing.get_type_hints(cls)
    names = {f.name for f in dataclasses.fields(cls)}
    unknown = [k for k in data if not k.startswith('_') and k not in names]
    if unknown:
        raise ValueError(f"Unknown key(s) in {where}: {', '.join(unknown)}")
    kwargs = {}
    for key, value in data.items():
        if key.startswith('_'):
            continue
        hint = hints[key]
        if dataclasses.is_dataclass(hint):
            value = _build(hint, value, f'{where}.{key}')
        elif hint is float or (_is_optional(hint) and float in typing.get_args(hint)):
            value = float(value) if value is not None else None
        kwargs[key] = value
    return cls(**kwargs)


def _is_optional(hint) -> bool:
    return isinstance(hint, types.UnionType) and type(None) in typing.get_args(hint)
