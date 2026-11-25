# Architecture plan

Planned structure for the Python implementation that:

1. loads the details of an asteroid family, or a list of asteroids
2. builds simulations, with or without test particles
3. runs them on a multiprocessor Mac, or later on a PBS cluster
4. scans the logs for anomalies
5. analyses the anomalies to attribute the disruption
6. runs further simulations with suitable parameters and subjects to support 5

It replaces the original flat modules in `src/` (no backward compatibility; old data is migrated
by hand) and fixes problems found in them:

- **Hand-copied per-family scripts:** each family is set up by copying a template script.
- **Settings hard-coded in several places:** the bounds, units and PBS options are each written into more than one file.
- **Two assignment file formats:** `clone_assignments.h5` and `early_assignments.h5` differ.
- **Clones can't be found in the logs:** they're unnamed.
- **No way to start follow-up runs from analysis results.**
- **Sigma clones were scaled wrongly:** `prepare_clones` used `X * (1 ± sX)`, but `sX` is an absolute
  uncertainty, so offsets were scaled by the coordinate value (velocity offsets were ~13× too small
  for 1303). Clones are now `X ± sX`.

## How it fits together

A **project** is a directory described by one config file. Every stage reads files from earlier
stages and writes its own, so each stage can be rerun, can resume after a stop, and runs the same
way locally and on a PBS cluster.

```
project.json ─► 1 subjects ─► 2 build ─► 3 run ─► 4 scan ─► 5 attribute ─► 6 follow-up
                inputs/       inputs/    results/  scan/     analysis/      followups/<id>/
                subjects.h5   sim_*.bin  pvals_*   events.h5 timelines.h5   (a child project
                actives.h5    assign-    *_fin.bin escapes.h5 attribution.h5 that goes through
                              ments.h5   archive_*                          steps 2–5 again)
                                                                  ▲               │
                                                                  └───────────────┘
```

Stage 6 doesn't need its own pipeline. A follow-up is a **child project** that goes through build,
run and scan again with different settings, and its results go back into stage 5.

## Package layout

```
pyproject.toml       pip install -e '.[dev]'
src/asteroid_sim/
  __main__.py        CLI: python -m asteroid_sim <command> <project_dir> [opts]   (also `asteroid-sim`)
  config.py          ProjectConfig dataclasses ⇄ project.json
  schema.py          one definition of columns, log value indices (SMA=6…), file names, particle names
  units.py           yr↔2π, AU, M_sol, H→diameter→mass
  project.py         Project(dir): paths, load config, find child projects
  sources/           1) subjects
    afp.py  horizons.py  mmr_atlas.py  subjects.py
  build/             2) simulations
    actives.py  particles.py  packing.py
  run/               3) execution
    integrate.py  status.py  runner.py
    backends/ base.py  local.py  pbs.py (PBSBackend, DryRunBackend)
    templates/pbs_array.sh
  scan/              4) anomalies
    runlog.py  criteria.py  scan.py
  analysis/          5) attribution        (not yet implemented)
    timeline.py  fate.py  resonances.py  secular.py  encounters.py
    attribution.py  family.py
  followup/          6) targeted runs      (not yet implemented)
    requests.py  replay.py  reconstruct.py
tests/               offline unit and end-to-end tests (pytest)
```

## 1. Subjects: a family or a list of asteroids

- **One standard table, `inputs/subjects.h5`.** Columns: `ast_name`, `epoch_jd`, X…VZ, the
  uncertainties sX…sVZ (REBOUND units), proper elements (`a_P, e_P, sineI_P, g, s, lyap_time`),
  `abs_mag`, `diam`, `mass`.
- **Sources (`subjects.source`):**
  - `afp_family` with `family_id` replaces the per-family scripts.
  - `names` / `csv` cover lists such as the early escapees. CSV rows that already have X…VZ aren't
    fetched.
  - `subjects.manual` rows cover cases like P/426.
  - AFP proper elements are attached when `subjects.proper_elements` is true.
- **Horizons is queried at `subjects.epoch_jd` in TDB** (the old code used MJD 51544 UT). The parser
  reads the column labels (`X_s`…`VZ_s`) rather than positions, and H comes from Horizons' object data
  when the catalogue has none.
- **Horizons results are cached in the project, including the planets' state (`actives.h5`).**
  Fetching resumes where it stopped, and rebuilds and tests never need the network.
- **Sizes and masses** are calculated in one place, with albedo and density taken from the config.

## 2. Build: with or without test particles

The config decides what goes into each sim:

```json
"actives":   {"bodies": ["Sun","Mars","Ceres","Jupiter",...], "masses": {"Ceres": 5.21e-10}},
"integrator":{"name": "mercurius", "dt_period_of": "Mars", "dt_fraction": 30, "root_size_au": 120},
"particles": {"strategies": ["sigma_clones"], "massive": false, "per_sim": 5, "n_draws": 0, "seed": 1},
"log":       {"steps": "auto", "archive_interval_yr": null}
```

- **`actives.build_base_sim(cfg, cached_state)`** builds the planets-only sim. Bodies are named by
  config, not by Horizons labels. Config masses override Horizons. Bodies get their physical radius
  (built-in table for the Sun, planets and Ceres) so direct collisions and merges can happen; before,
  r = 0 meant a particle could never merge with a planet.
- **Particle strategies (`particles.py`)** each return
  `ParticleSpec(name, ast_name, clone_id, kind, state, mass, radius)`:
  - `nominal`: the ephemeris itself;
  - `sigma_clones`: every ± combination of the six Horizons 1σ offsets, `X ± sX` (64 clones, plus
    the nominal);
  - `covariance_clones`: `n_draws` random draws with a fixed `seed`. Horizons gives no correlations,
    so the six components are drawn independently from the 1σ values;
  - `massive: true`: subjects get mass and radius, as in early escapees.
  - Subjects without uncertainties get only their nominal particle, with a warning.
- **Every particle gets a unique name `"<ast_name>|<clone_id>"`**, where `clone_id` is an integer
  unique per subject across strategies (see Decisions). Active bodies keep plain names with no `|`.
- **`packing.py` and one assignments format.** It deals the specs round-robin over N sims (clones
  of one asteroid land in different sims) and writes `sim_NNNNN.bin`, `sim_actives.bin` and a single
  `assignments.h5` with columns `sim_no, particle_name, ast_name, clone_id, kind, initial_index`.
  Everything downstream finds particles by `particle_name`. `build` refuses to overwrite inputs that
  already have run logs unless `--force` is given.
- **Without test particles:** `massive: true` gives `N_active = N`, as early escapees does now. The
  planets-only `actives` sim is a special case of the same thing.

## 3. Run: cluster or multiprocessor Mac

- **`run/integrate.py`** is the old `rebound_run_sim` with the same restart semantics: it stops
  before walltime, resumes, extends completed runs, logs particle names and checks them. Changes:
  - **every body except the Sun is logged** in every sim (planets too), so fate and reconstruction
    can use the planets' tracks from the same log;
  - log cadence and an optional snapshot archive (`save_to_file(interval=…)`) come from config;
  - the log and final sim are written to temporary files and renamed, so a kill during the write
    can't leave a truncated log; an interrupted save is completed or rolled back on the next start;
  - on resume, the final sim's time is checked against the log's last step;
  - logs record `rebound_version` and `rebound_githash` (needed for bitwise replay).
  - Encounter recording for follow-up runs is still to do.
- **`run/status.py`** replaces `determine_status`. It reads the log attributes and dataset shapes and
  checks `_fin.bin` exists, without loading REBOUND, and classifies each sim as
  `pending | partial | complete | corrupt`. **Corrupt (suspect) logs are renamed, not deleted**
  (`pvals_00042.suspect-<time>.h5`, the same for `_fin.bin` and any archive) and recorded in
  `results/suspect_logs.csv`; the sim then restarts from its input with a new log.
- **`run/runner.py`**: "run whatever isn't complete". It renames corrupt logs, then submits the rest;
  the local backend repeats rounds until every sim is complete or a round makes no progress.
- **A `Backend` interface** with three implementations:

```python
class Backend(Protocol):
    def submit(self, tasks: list[RunTask]) -> list[str]: ...
    def poll(self, handles) -> dict[str, str]: ...

RunTask = (project_dir, sim_desig, int_length_yr, max_walltime_h)
```

| Backend | Behaviour |
|---|---|
| `LocalBackend` | `Pool(processes=cores-1, maxtasksperchild=1)`, repeats until every sim is complete |
| `PBSBackend` | renders `templates/pbs_array.sh` from the `cluster` config (project code, queue, setup lines, email, job name); writes a task file to `console/` and submits array jobs whose index picks a line, so any subset of sims can be submitted; arrays are split at `max_array` |
| `DryRunBackend` | prints the scripts instead of submitting them |

- **Same commands everywhere:** `python -m asteroid_sim run <project> --backend local|pbs|dryrun`.
  PBS jobs call `python -m asteroid_sim run-one <project> --task-file … --task-index $PBS_ARRAY_INDEX`.
  PBS isn't a priority: it's implemented and tested through `DryRunBackend` only.

## 4. Scan for anomalies

- **`scan/runlog.py`: a `RunLog` class.**
  - It holds `times`, `track(name)`, `planet_tracks()` and `steps_logged`, building on today's
    `particle_track`.
  - It also rebuilds the full sim state at any logged step, which step 6 needs.
- **`scan/criteria.py`: rules you can swap in or out.** Each returns
  `Event(particle_name, kind, step, time, value)`:
  - `MeanBounds(param, lo, hi, window)`: a centred **running mean** of the osculating a, e or sin i,
    over `scan.window_yr`, compared with the subjects' proper-element region (`a_P`, `e_P`,
    `sineI_P`) plus `scan.margins`, or with explicit `scan.bounds`. Short-period oscillation doesn't
    count as leaving. The window is capped at the run length;
  - `Removed`: the particle disappears from the log;
  - `PlanetCrossing(planet)`: q < a_planet < Q, using the planet's track from the same log;
  - `EncounterJump`: a change in a above `scan.jump_da_au` between logged steps while the orbit
    crosses a planet's.
- **`scan/scan.py` writes two files.** `scan/events.h5` lists every event. `scan/escapes.h5` has one
  row per particle, escaped or not: exit time for each element and which left first, raw and
  running-mean min/max while still in the sim, removal time, per-planet crossing times, first jump,
  and `kind`. Both carry the bounds and window as metadata. Logs are scanned in parallel processes.
- **No `escaped_asteroids.h5` adapter**: the notebooks will be migrated to `escapes.h5`.

## 5. Attribute the disruption

Each analysis turns logs and events into evidence for each particle:

| Module | Evidence | Source |
|---|---|---|
| `timeline.py` | which of a, e or i left its range first; e rising at fixed a vs a random walk in a | main logs |
| `fate.py` | ejected / merged with which planet / still crossing at the end; closest planet at the last step | main logs (planet rows) |
| `resonances.py` | mean a vs the Gallardo atlas resonance locations and widths; resonant angles and a libration test | main logs to find candidates, dense follow-up runs to confirm |
| `secular.py` | ϖ − ϖ_planet and Ω − Ω_planet; g(t) and s(t) from frequency analysis over windows; nearby ν5, ν6, ν16 and z-type resonances | main logs if the angle is slow enough, otherwise follow-ups |
| `encounters.py` | encounters within N Hill radii; changes in a per encounter | follow-up encounter records |

The main logs record every 10⁴ yr, which is too coarse for mean-motion resonance angles
(libration ~10²–10³ yr), close encounters (days) and most family secular frequencies
(g = 86–361 ″/yr, periods of 3,600–15,000 yr). Those need dense follow-up runs to confirm.

- **`attribution.py`** combines the evidence with explicit rules and writes
  `analysis/attribution.h5`, one row per particle:
  - **mechanism:** `MMR(p:q, planet) | secular(ν6…) | scattering(planet) | chaotic_diffusion | unknown`;
  - **confidence;**
  - **the evidence fields** behind the decision;
  - **whether a follow-up is needed, and why.**
- **Every particle is compared with stable members** at similar a, e and i, so a feature only counts
  if the escapees have it and the stable ones don't.
- **`family.py`** holds the per-asteroid summaries the notebooks use (today's `escape_analysis.py`).
  The notebooks call these functions instead of carrying their own copies.

## 6. Follow-up simulations

- **`requests.py`.** Attribution creates requests:
  `FollowupRequest(subjects, window=(t0, t1), reason, cadence_yr,
  diagnostics=[resonant_angles, encounters, frequencies], start="replay"|"reconstruct", ensemble=n)`.
- **Two ways to get the starting state:**
  - **`replay.py`:** rerun the parent sim from its input file with snapshots up to t1, then check the
    result matches the existing log bitwise at the shared steps. This only works if the REBOUND build
    and the machine are the same. Any window can then be replayed exactly with dense output.
  - **`reconstruct.py`:** rebuild the sim from a logged step. All the bodies' states are logged; the
    Sun comes from the centre of mass, and masses come from the assignments. Several slightly
    perturbed copies show whether the mechanism is consistent. It's cheaper, and it's the only option
    once the original build is gone.
- **Child projects.** `followup create <project> --from attribution` writes
  `followups/<id>/project.json` pointing at the parent. That child then goes through
  build → run → scan with dense logging.
- **Feeding results back.** `attribute` rereads the parent's follow-ups and updates the mechanism and
  confidence.
- **Other uses of the same mechanism:**
  - add or remove planets or massive asteroids to test their role;
  - shift a clone across a resonance boundary;
  - rerun with a different step size to check numerical stability.

## Cross-cutting rules

- **The latest stable Python and REBOUND 5** (currently the `rbnd2` env: Python 3.13, REBOUND 5.0.1),
  with no backward compatibility. One sim per process (`spawn` start method locally).
- **Installed with `pip install -e '.[dev]'`**, so `python -m asteroid_sim` works from any directory.
- **The config is JSON**; keys starting with `_` are ignored (use `"_comment"` for notes), unknown
  keys are errors, and `schema_version` is checked.
- **Schema and units are defined once**; no module copies constants.
- **Nothing hits the network after step 1**: Horizons results and atlases are cached in the project.
- **Tests (`tests/`, run with `python -m pytest`):**
  - offline fixtures (synthetic actives and subjects, a saved Horizons response) in `tests/conftest.py`
    and `tests/fixtures`;
  - each layer has unit tests;
  - a tiny end-to-end project runs build → run (short integration) → status → scan on
    `LocalBackend`, including a check that a run stopped for walltime and resumed matches a continuous
    run bitwise, and extension of a completed run;
  - the PBS scripts are tested through `DryRunBackend`.
  - The old `test/` directory belongs to the retired modules.

## Implementation status

| Step | State |
|---|---|
| 1. `schema`, `units`, `config`, `project`, `RunLog` | done |
| 2. Subjects, particle naming, single `assignments.h5` | done |
| 3. `status` with renaming of suspect logs, Local, PBS and DryRun backends, `runner` | done |
| 4. Scan criteria, `events.h5` / `escapes.h5` | done |
| 5. `timeline` and `fate`, which only need the existing logs | to do |
| 6. Follow-up child projects, replay with the bitwise check, encounter recording | to do |
| 7. Attribution from resonances and secular frequencies, using follow-up data | to do |

The old flat modules in `src/` (`rebound_run_sim.py`, `prepare_clones.py`, …), `bash/` and `test/`
are no longer used by the package and can be deleted once nothing else needs them.

## Decisions

Settled 2026-11-24. This is a private research project on orbital disruption, not a dissertation.

1. **Environment:** no Fawkes. Target the latest stable Python and REBOUND 5 on the Mac, with no
   backward compatibility. Keep PBS support for later, but it isn't a priority.
2. **Packaging:** `pip install -e .` from `pyproject.toml`.
3. **Old code:** the old modules aren't kept compatible; no adapters. Any data needed is migrated by
   hand.
4. **Config:** JSON. A `project.json` for Luthera will be written by hand if it's needed.
5. **Old projects:** ignored for now.
6. **Particle names:** `"<ast_name>|<clone_id>"` with `|` as the separator. `clone_id` is an integer
   instead of the old `XYZVXVYVZ` string: `0` is the nominal, `1–64` the sigma clones (bit k of
   `clone_id − 1` set means −σ on component k of X, Y, Z, VX, VY, VZ; `particles.sigma_signs`
   decodes it), and `65+` the random draws. The name is the clone's identity, so `clone_id` and the
   particle name always agree. Conflicts checked:
   - an `ast_name` containing `|` is rejected when the name is built;
   - active bodies never contain `|`, so `schema.is_subject` tells them apart, even for a body like
     Ceres that could also be a subject;
   - numbering is unique per subject across strategies, so sigma clones and draws can share a project;
   - AFP's `2004YR21` and Horizons' `2004 YR21` refer to the same body; the AFP form is kept as
     `ast_name` and only converted when querying Horizons.
7. **Clone uncertainties:** the sigma clones use the six Horizons 1σ values. `covariance_clones` uses
   the same six values as independent Gaussian sigmas (Horizons doesn't give the off-diagonal
   terms). The real orbit uncertainty is strongly correlated, mostly along-track, so both the corners
   and the independent draws overstate the spread in a compared with the true uncertainty region.
   At family scales (offsets ~10⁻⁸ AU against resonance widths ~10⁻³ AU) the clones mostly act as
   probes of chaotic divergence rather than as a sample of the orbit uncertainty. The full
   covariance from the JPL SBDB API (`cov=mat`) could be added later as another strategy.
8. **Suspect logs:** renamed with a `.suspect-<time>` tag and recorded in `results/suspect_logs.csv`,
   so the run carries on with a new log and the old files can still be inspected.
9. **Escape criterion:** a running mean of the osculating elements compared with the proper-element
   region plus a margin. Caveat: the mean of the osculating e (and sin i) isn't the proper value;
   it includes the forced component, so the margins have to absorb the offset. Check the margins
   against the stable members' `e_mean_*` / `sinI_mean_*` columns in `escapes.h5` before trusting
   e and i exits.
