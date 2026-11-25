"""
The active bodies (Sun and planets). Their Horizons states are fetched once into inputs/actives.h5,
and every base sim is built from that table, so rebuilds never need the network.
"""
import pandas as pd
import rebound

from .. import schema
from ..config import ProjectConfig
from ..project import Project

# Mean radii (km), used for direct collisions when actives.radii_km doesn't give one
RADII_KM = {'Sun': 695700.0, 'Mercury': 2439.7, 'Venus': 6051.8, 'Earth': 6371.0, 'Mars': 3389.5,
            'Jupiter': 69911.0, 'Saturn': 58232.0, 'Uranus': 25362.0, 'Neptune': 24622.0, 'Ceres': 469.7}
KM_PER_AU = 1.495978707e8


def fetch_actives(project: Project) -> pd.DataFrame:
    """Fetch the active bodies from Horizons through REBOUND and cache them"""
    cfg = project.config
    sim = rebound.Simulation()
    for body in cfg.actives.bodies:
        sim.add(cfg.actives.horizons_ids.get(body, body), date=f'JD{cfg.subjects.epoch_jd}')
    rows = []
    for body, p in zip(cfg.actives.bodies, sim.particles):
        rows.append({'name': body, 'm': p.m, 'r': p.r, 'x': p.x, 'y': p.y, 'z': p.z,
                     'vx': p.vx, 'vy': p.vy, 'vz': p.vz})
    df = pd.DataFrame(rows, columns=schema.ACTIVES_COLUMNS)
    project.inputs.mkdir(parents=True, exist_ok=True)
    df.to_hdf(project.actives_file, key=schema.ACTIVES_KEY, mode='w')
    return df


def read_actives(project: Project) -> pd.DataFrame:
    return pd.read_hdf(project.actives_file, key=schema.ACTIVES_KEY)


def build_base_sim(cfg: ProjectConfig, actives: pd.DataFrame) -> rebound.Simulation:
    """The planets-only simulation, with bodies named by the config, masses and radii applied"""
    if list(actives.name) != list(cfg.actives.bodies):
        raise ValueError(f"inputs/actives.h5 has {list(actives.name)} but the config lists {cfg.actives.bodies}; "
                         "rerun the subjects step to refetch the actives")
    sim = rebound.Simulation()
    for body in actives.itertuples():
        mass = cfg.actives.masses.get(body.name, body.m)
        if mass <= 0:
            raise ValueError(f"Active body {body.name} has no mass; set it in actives.masses")
        radius = body.r if body.r > 0 else RADII_KM.get(body.name, 0.0) / KM_PER_AU
        sim.add(m=mass, r=radius, x=body.x, y=body.y, z=body.z, vx=body.vx, vy=body.vy, vz=body.vz, name=body.name)

    icfg = cfg.integrator
    sim.integrator = icfg.name
    sim.collision = icfg.collision
    sim.collision_resolve = icfg.collision_resolve
    sim.boundary = icfg.boundary
    # root_size is the full width of the box
    sim.root_size = icfg.root_size_au
    sim.track_energy_offset = 1
    sim.N_active = sim.N
    sim.testparticle_type = 1
    sim.move_to_com()
    sim.dt = sim.particles[icfg.dt_period_of].P / icfg.dt_fraction
    return sim
