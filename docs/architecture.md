# Architecture plan

Planned structure for the Python implementation that:

1. loads the details of an asteroid family, or a list of asteroids
2. builds simulations, with or without test particles
3. runs them on the cluster (Fawkes, PBS) or a multiprocessor Mac
4. scans the logs for anomalies
5. analyses the anomalies to attribute the disruption
6. runs further simulations with suitable parameters and subjects to support 5

It keeps what already works and fixes problems found in the current code:

- **Hand-copied per-family scripts:** each family is set up by copying a template script.
- **Settings hard-coded in several places:** the bounds, units and PBS options are each written into more than one file.
- **Two assignment file formats:** `clone_assignments.h5` and `early_assignments.h5` differ.
- **Clones can't be found in the logs:** they're unnamed.
- **No way to start follow-up runs from analysis results.**

## How it fits together

A **project** is a directory described by one config file. Every stage reads files from earlier
stages and writes its own, so each stage can be rerun, can resume after a stop, and runs the same
way on the Mac and on Fawkes.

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
src/asteroid_sim/
  __main__.py        CLI: python -m asteroid_sim <command> <project_dir> [opts]
  config.py          ProjectConfig dataclasses ⇄ project.json
  schema.py          one definition of columns, log value indices (SMA=6…), file names
  units.py           yr↔2π, AU, M_sol, H→diameter→mass (from early_escapees)
  project.py         Project(dir): paths, load config, find child projects
  sources/           1) subjects
    afp.py  horizons.py  mmr_atlas.py   (current parse_afp_family / horizons_api)
    subjects.py
  build/             2) simulations
    actives.py  particles.py  packing.py
  run/               3) execution
    integrate.py  status.py
    backends/ base.py  local.py  pbs.py  dryrun.py
    templates/pbs_array.sh
  scan/              4) anomalies
    runlog.py  criteria.py  scan.py
  analysis/          5) attribution
    timeline.py  fate.py  resonances.py  secular.py  encounters.py
    attribution.py  family.py
  followup/          6) targeted runs
    requests.py  replay.py  reconstruct.py
```

## 1. Subjects: a family or a list of asteroids

- **One standard table, `inputs/subjects.h5`.** Columns: `ast_name`, epoch, X…VZ, the uncertainties
  sX…sVZ, proper elements (`a_P, e_P, sineI_P, g, s, lyap_time`), `abs_mag`, `diam`, `mass`.
- **Loaders:**
  - `from_afp_family(family_id)` replaces the per-family scripts (`luthera_ast.py`, `semele_fam.py`
    and `euterpe_fam.py`).
  - `from_names(names)` / `from_csv(path)` covers the early-escapees list.
  - `add_manual(row)` covers cases like P/426, which is currently hard-coded in `luthera_ast.py`.
- **Horizons results are cached in the project, including the planets' state (`actives.h5`).**
  Rebuilds and tests then never need the network; the offline test fixture becomes standard behaviour.
- **Sizes and masses** are calculated in one place, with albedo and density taken from the config.

## 2. Build: with or without test particles

The config decides what goes into each sim:

```json
"actives":   {"bodies": ["Sun","Mars","Jupiter",...], "masses": {"Ceres": 5.21e-10}, "date": "JD2451544.5"},
"integrator":{"name": "mercurius", "dt_period_of": "Mars", "dt_fraction": 30, "root_size_au": 120},
"particles": {"strategy": "sigma_clones", "massive": false, "per_sim": 5},
"log":       {"steps": "auto", "archive_interval_yr": null}
```

- **`actives.build_base_sim(cfg, cached_state)`** builds the planets-only sim. Bodies are named by
  config, not by Horizons labels.
- **Particle strategies (`particles.py`)** each return
  `ParticleSpec(name, ast_name, clone_id, kind, state, mass, radius)`:
  - `nominal`: the ephemeris itself;
  - `sigma_clones`: the current ±σ vectors;
  - `covariance_clones`: random draws;
  - `massive`: asteroids with mass and radius, as in early escapees.
- **Every particle gets a unique name**, e.g. `"507863|XYZVXVYVZ"` or `"1303|c017"`. This fixes the
  clone-naming problem.
- **`packing.py` and one assignments format.** It spreads the specs over N sims and writes
  `sim_NNNNN.bin` plus a single `assignments.h5` with columns
  `sim_no, particle_name, ast_name, clone_id, kind, initial_index`. This replaces both
  `clone_assignments.h5` and `early_assignments.h5`, and everything downstream finds particles by
  `particle_name`.
- **Without test particles:** `massive: true` gives `N_active = N`, as early escapees does now. The
  planets-only `actives` sim is a special case of the same thing.

## 3. Run: cluster or multiprocessor Mac

- **`run/integrate.py`** is the current `rebound_run_sim`, kept as is: it stops before walltime,
  resumes, logs particle names and checks them. Three additions, all from config: log cadence, an
  optional snapshot archive (`save_to_file(interval=…)`), and optional encounter recording for
  follow-up runs.
- **`run/status.py`** replaces `determine_status`. It reads the log attributes (`start_index`,
  `int_length`) and `_fin.bin`, and classifies each sim as `pending | partial | complete | corrupt`.
  Submitting work then just means "run whatever isn't complete", with no hand-written rerun files.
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
| `PBSBackend` | renders `templates/pbs_array.sh` from config (project code, queue, module line, email, job name); submits array jobs with `qsub` |
| `DryRunBackend` | prints the scripts, replacing the `test/qsub` stub |

- **Same commands on both machines:** `python -m asteroid_sim run <project> --backend local|pbs`.
  The cluster-specific values currently hard-coded in `bash/*` and `manage_runs.py` move into a
  `cluster` section of the config.

## 4. Scan for anomalies

- **`scan/runlog.py`: a `RunLog` class.**
  - It holds `times`, `track(name)`, `planet_tracks()` and `steps_logged`, building on today's
    `particle_track`.
  - It also rebuilds the full sim state at any logged step, which step 6 needs.
- **`scan/criteria.py`: rules you can swap in or out.** Each returns
  `Event(particle_name, kind, step, time, value)`:
  - `Bounds(param, lo, hi)`: the bounds come from the family's proper-element region plus a margin in
    the config, rather than the values hard-coded at the top of `orbital_log_scan.py`;
  - `Removed`: the particle disappears from the log;
  - `PlanetCrossing(planet)`: q or Q crosses that planet's orbit;
  - `EncounterJump`: a sudden change in a while the orbit crosses a planet's.
- **`scan/scan.py` writes two files.** `scan/events.h5` lists every event. `scan/escapes.h5` has one
  row per particle: first departure for each parameter, min/max while still in the sim, removal time
  and orbit-crossing times. Logs are scanned in parallel through the same backends.
- **The notebooks keep working:** an adapter still writes `escaped_asteroids.h5` until they're
  migrated.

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

- **Python 3.9 and REBOUND 5**, with one sim per process.
- **The config uses JSON (stdlib), not YAML or TOML**, to avoid installing anything on the cluster.
- **Schema and units are defined once**; no module copies constants.
- **Nothing hits the network after step 1**: Horizons results and atlases are cached in the project.
- **Tests:**
  - the synthetic fixture becomes `tests/fixtures`;
  - each layer gets its own unit tests;
  - a tiny end-to-end project runs build → run (short integration) → scan → attribute on
    `LocalBackend`;
  - the PBS scripts are tested through `DryRunBackend`;
  - real-data tests are skipped when their data is missing.

## Migration order (each step leaves existing projects working)

1. `schema`, `units`, `config` and `RunLog`. Move code, no change in behaviour.
2. Particle naming and the single `assignments.h5`, with a reader for the old formats. This fixes
   scanning of clone projects for new runs.
3. `status` plus the Local, PBS and DryRun backends, retiring `manage_runs`, `determine_status` and
   `bash/*`.
4. Scan criteria, `events.h5`/`escapes.h5`, and the `escaped_asteroids.h5` adapter.
5. `timeline` and `fate`, which only need the existing logs.
6. Follow-up child projects, with replay plus the bitwise check, and encounter recording.
7. Attribution from resonances and secular frequencies, using follow-up data.

## Open decisions

- **Packaging:** `pip install -e .` on Fawkes, so job scripts can use `python -m asteroid_sim` from
  anywhere, or keep bare imports with `PYTHONPATH=src`.
- **Old projects** such as `luthera_ast`: keep them readable through adapters (but unnamed clones
  still can't be followed), or rebuild and rerun them with named clones.
- **Config format:** JSON, or YAML/TOML if comments in the config are worth the extra dependency.
