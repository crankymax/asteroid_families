"""A project directory and the paths inside it."""
from pathlib import Path

from . import schema
from .config import ProjectConfig


class Project:
    def __init__(self, directory, config: ProjectConfig | None = None):
        self.dir = Path(directory).resolve()
        self.config = config if config is not None else ProjectConfig.load(self.dir / schema.CONFIG_FILE)

    @classmethod
    def create(cls, directory, config: ProjectConfig) -> 'Project':
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        config_file = directory / schema.CONFIG_FILE
        if config_file.exists():
            raise FileExistsError(f"{config_file} already exists")
        config.save(config_file)
        project = cls(directory, config)
        project.ensure_dirs()
        return project

    def ensure_dirs(self) -> None:
        for d in (self.inputs, self.results, self.scan, self.analysis, self.console):
            d.mkdir(parents=True, exist_ok=True)

    @property
    def inputs(self) -> Path:
        return self.dir / schema.INPUTS

    @property
    def results(self) -> Path:
        return self.dir / schema.RESULTS

    @property
    def scan(self) -> Path:
        return self.dir / schema.SCAN

    @property
    def analysis(self) -> Path:
        return self.dir / schema.ANALYSIS

    @property
    def console(self) -> Path:
        return self.dir / schema.CONSOLE

    @property
    def cache(self) -> Path:
        return (self.dir / self.config.subjects.cache_dir).resolve()

    @property
    def subjects_file(self) -> Path:
        return self.inputs / schema.SUBJECTS_FILE

    @property
    def actives_file(self) -> Path:
        return self.inputs / schema.ACTIVES_FILE

    @property
    def assignments_file(self) -> Path:
        return self.inputs / schema.ASSIGNMENTS_FILE

    def sim_input(self, desig: str) -> Path:
        return self.inputs / schema.sim_input_name(desig)

    def sim_fin(self, desig: str) -> Path:
        return self.results / schema.sim_fin_name(desig)

    def log(self, desig: str) -> Path:
        return self.results / schema.log_name(desig)

    def sim_desigs(self, include_actives: bool = True) -> list[str]:
        """Designations of the sims built in inputs/, numbered sims first"""
        desigs = sorted(p.stem[4:] for p in self.inputs.glob('sim_[0-9][0-9][0-9][0-9][0-9].bin'))
        if include_actives and self.sim_input(schema.ACTIVES_DESIG).exists():
            desigs.append(schema.ACTIVES_DESIG)
        return desigs

    @property
    def parent(self) -> 'Project | None':
        if self.config.parent is None:
            return None
        return Project(self.dir / self.config.parent)

    def children(self) -> list['Project']:
        followups = self.dir / schema.FOLLOWUPS
        return [Project(d) for d in sorted(followups.glob('*')) if (d / schema.CONFIG_FILE).exists()]
