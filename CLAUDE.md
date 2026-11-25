# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

A private research project: simulate asteroid families (from the Asteroid Families Portal, AFP) or lists of asteroids with REBOUND, find particles that leave the family's orbital region, and work out what disrupted them. The design, the settled decisions and the implementation status are in `docs/architecture.md`; read it before structural changes.

The code is the `asteroid_sim` package in `src/asteroid_sim/`, installed editable:

```
~/miniforge3/envs/rbnd2/bin/python -m pip install -e '.[dev]'
```

Environment: conda env `rbnd2` (`~/miniforge3/envs/rbnd2`, REBOUND 5, Python 3.13). Target the latest stable Python and REBOUND 5 only; no backward compatibility (no REBOUND 3/4 APIs such as particle hashes, `configure_box`, `save()` or `calculate_energy()`). REBOUND 5 can't read `.bin` files written by older versions. Runs are local (multiprocessor Mac); PBS support exists but isn't a priority.

The old flat modules (`src/*.py`, `bash/`, `test/`) were deleted on 2026-11-25 and are only in git history. The notebooks in `jupyter_notebooks/` still expect the old `escaped_asteroids.h5` and need porting to `scan/escapes.h5`.

## Pipeline

A project is a directory with a `project.json` (`config.py` dataclasses; keys starting with `_` are comments, unknown keys are errors). Each step reads earlier files and writes its own:

```
python -m asteroid_sim init <dir> [--family-id 1303 | --names 1303 2004YR21]
python -m asteroid_sim subjects <dir>   # 1) inputs/subjects.h5, actives.h5, ephemerides.h5 (only step using the network)
python -m asteroid_sim build <dir>      # 2) inputs/sim_NNNNN.bin, sim_actives.bin, assignments.h5
python -m asteroid_sim status <dir>     #    pending | partial | complete | corrupt
python -m asteroid_sim run <dir> [--backend local|pbs|dryrun]   # 3) results/pvals_*.h5, sim_*_fin.bin
python -m asteroid_sim scan <dir>       # 4) scan/events.h5, scan/escapes.h5
```

Steps 5 (attribution) and 6 (follow-up child projects) aren't implemented yet.

## Conventions that matter

- `schema.py` is the one definition of file names, columns, log value indices and particle names; `units.py` of unit conversions. Don't copy constants into other modules.
- Particle names are `"<ast_name>|<clone_id>"`. `clone_id` 0 = nominal, 1–64 = sigma clones (`particles.sigma_signs` decodes the ± pattern), 65+ = random draws. Active bodies use plain names with no `|`. Downstream code finds particles by name, never by row.
- Sigma clones are `X ± sX` (absolute 1σ from Horizons).
- Time: REBOUND G=1 units, years × 2π. Config and output tables use years (`*_yr`).

## Run/restart semantics (`run/integrate.py`)

- Sim designations are zero-padded to 5 digits (`00042`); `actives` is the planets-only sim.
- Every body except the Sun is logged in every sim. Log `results/pvals_<desig>.h5`: datasets `integration_time_values`, `sim_energy_values`, `particle_values[time, row, 11]` (x,y,z,vx,vy,vz,a,e,inc,omega,Omega), `particle_names[time, row]` (bytes, empty when the row is empty); attrs `simulation`, `int_length` (yr), `start_index`, `clock_time`, `sim_time_yr`, `rebound_version`, `rebound_githash`.
- Rows shift when a particle is removed (open boundary or merge), so match rows by `particle_names` (`scan.runlog.RunLog.track`).
- Walltime-aware: stops with a safety margin and saves; rerunning resumes from `start_index`. `start_index == 0` means completed, and only a completed run can be extended to a longer `int_length`.
- Log and final sim are written to `.tmp` files and renamed; `status.recover_interrupted_save` completes or rolls back an interrupted save.
- Corrupt logs are renamed `*.suspect-<time>.*` and recorded in `results/suspect_logs.csv`, never deleted; the sim restarts from its input.
- REBOUND 5 can corrupt particle names when one Python process loads more than one simulation file. Names are checked after loading. Run each sim in its own process (`LocalBackend` uses a `spawn` Pool with `maxtasksperchild=1`); in tests, load sim files in a subprocess.

## Tests

```
~/miniforge3/envs/rbnd2/bin/python -m pytest
```

Tests in `tests/` are offline: `tests/conftest.py` builds a tiny project from synthetic actives and subjects, and `tests/fixtures/horizons_1303.txt` is a saved Horizons response. The end-to-end tests run short integrations through `LocalBackend` (a couple of seconds). PBS scripts are tested through `DryRunBackend`.
