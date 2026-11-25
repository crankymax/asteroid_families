"""
The one definition of file names, table columns, log value indices and particle names.
No other module should hard-code these.
"""

# Project layout
CONFIG_FILE = 'project.json'
INPUTS = 'inputs'
RESULTS = 'results'
SCAN = 'scan'
ANALYSIS = 'analysis'
FOLLOWUPS = 'followups'
CONSOLE = 'console'
CACHE = 'cache'  # inside inputs/, for downloaded data

SUBJECTS_FILE = 'subjects.h5'
SUBJECTS_KEY = 'subjects'
EPHEMERIS_FILE = 'ephemerides.h5'
EPHEMERIS_KEY = 'ephemerides'
ACTIVES_FILE = 'actives.h5'
ACTIVES_KEY = 'actives'
ASSIGNMENTS_FILE = 'assignments.h5'
ASSIGNMENTS_KEY = 'assignments'
SUSPECT_FILE = 'suspect_logs.csv'
EVENTS_FILE = 'events.h5'
EVENTS_KEY = 'events'
ESCAPES_FILE = 'escapes.h5'
ESCAPES_KEY = 'escapes'

ACTIVES_DESIG = 'actives'


def sim_desig(sim_no) -> str:
    """'7' or 7 -> '00007'; 'actives' is kept as it is"""
    if str(sim_no) == ACTIVES_DESIG:
        return ACTIVES_DESIG
    return f'{int(sim_no):05}'


def sim_input_name(desig: str) -> str:
    return f'sim_{desig}.bin'


def sim_fin_name(desig: str) -> str:
    return f'sim_{desig}_fin.bin'


def log_name(desig: str) -> str:
    return f'pvals_{desig}.h5'


# Columns of the standard subjects table
STATE = ['X', 'Y', 'Z', 'VX', 'VY', 'VZ']
SIGMA = ['sX', 'sY', 'sZ', 'sVX', 'sVY', 'sVZ']
PROPER = ['a_P', 'e_P', 'sineI_P', 'g', 's', 'lyap_time']
SUBJECT_COLUMNS = ['ast_name', 'epoch_jd', *STATE, *SIGMA, *PROPER, 'abs_mag', 'diam', 'mass']

# Columns of the actives table: one row per active body, in particle order
ACTIVES_COLUMNS = ['name', 'm', 'r', 'x', 'y', 'z', 'vx', 'vy', 'vz']

# Columns of the assignments table
ASSIGNMENT_COLUMNS = ['sim_no', 'particle_name', 'ast_name', 'clone_id', 'kind', 'initial_index']

# Run logs: particle_values[time, row, value]
LOG_VALUES = ['x', 'y', 'z', 'vx', 'vy', 'vz', 'a', 'e', 'inc', 'omega', 'Omega']
X, Y, Z, VX, VY, VZ, SMA, ECC, INC, OMEGA, NODE = range(len(LOG_VALUES))
N_LOG_VALUES = len(LOG_VALUES)
# Every body except the Sun (particle 0) is logged
FIRST_LOGGED_PARTICLE = 1

LOG_TIMES = 'integration_time_values'
LOG_ENERGY = 'sim_energy_values'
LOG_PARTICLES = 'particle_values'
LOG_NAMES = 'particle_names'

# Particle names: "<ast_name>|<clone_id>". Active bodies use their plain name and never contain '|'.
NAME_SEP = '|'


def particle_name(ast_name: str, clone_id: int) -> str:
    if NAME_SEP in ast_name:
        raise ValueError(f"Asteroid name {ast_name!r} contains the particle name separator {NAME_SEP!r}")
    return f'{ast_name}{NAME_SEP}{int(clone_id)}'


def split_particle_name(name: str) -> tuple[str, int | None]:
    """'1303|17' -> ('1303', 17); an active body 'Jupiter' -> ('Jupiter', None)"""
    ast_name, sep, clone_id = name.rpartition(NAME_SEP)
    if not sep:
        return name, None
    return ast_name, int(clone_id)


def is_subject(name: str) -> bool:
    return NAME_SEP in name
