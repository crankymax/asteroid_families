"""
Command line: python -m asteroid_sim <command> <project_dir> [options]

    init      write a project.json to edit
    subjects  1) fetch the subjects and active bodies (the only step that uses the network)
    build     2) write the input sims and assignments
    status       report pending / partial / complete / corrupt sims
    run       3) run every incomplete sim (corrupt logs are renamed and restarted)
    run-one      run one sim; used by the PBS job scripts
    scan      4) scan the logs and write scan/events.h5 and scan/escapes.h5
"""
import argparse
import sys
from pathlib import Path

from . import schema
from .config import ProjectConfig
from .project import Project


def cmd_init(args) -> None:
    cfg = ProjectConfig(name=Path(args.project_dir).resolve().name)
    if args.family_id:
        cfg.subjects.source, cfg.subjects.family_id = 'afp_family', args.family_id
    elif args.names:
        cfg.subjects.source, cfg.subjects.names = 'names', args.names
    project = Project.create(args.project_dir, cfg)
    print(f"Wrote {project.dir / 'project.json'}")


def cmd_subjects(args) -> None:
    from .build.actives import fetch_actives
    from .sources.subjects import build_subjects
    project = Project(args.project_dir)
    project.ensure_dirs()
    subjects = build_subjects(project)
    actives = fetch_actives(project)
    print(f"{len(subjects)} subjects, {len(actives)} active bodies")


def cmd_build(args) -> None:
    from .build.packing import build_project
    assignments = build_project(Project(args.project_dir), force=args.force)
    print(f"{assignments.sim_no.nunique()} sims, {len(assignments)} particles")


def cmd_status(args) -> None:
    from .run.status import project_status, summary
    statuses = project_status(Project(args.project_dir), args.int_length)
    for s in statuses:
        if args.verbose or s.state != 'complete':
            print(f"{s.desig:>8} {s.state:<9} {s.progress:6.1%} {s.reason}")
    print(summary(statuses))


def cmd_run(args) -> None:
    from .run.backends.local import LocalBackend
    from .run.backends.pbs import DryRunBackend, PBSBackend
    from .run.runner import run_project
    from .run.status import summary
    project = Project(args.project_dir)
    project.ensure_dirs()
    match args.backend:
        case 'local':
            backend = LocalBackend(args.processes or project.config.run.processes)
        case 'pbs':
            backend = PBSBackend(project.config.cluster, project.console)
        case 'dryrun':
            backend = DryRunBackend(project.config.cluster, project.console)
    only = [schema.sim_desig(s) for s in args.sims] if args.sims else None
    statuses = run_project(project, backend, args.int_length, args.walltime, only)
    print(summary(statuses))


def cmd_run_one(args) -> int:
    from .run.backends.pbs import read_task
    from .run.integrate import run_sim
    project = Project(args.project_dir)
    if args.task_file:
        desig, int_length, walltime = read_task(Path(args.task_file), args.task_index)
    else:
        desig, int_length, walltime = args.sim, args.int_length, args.walltime
    if desig is None:
        raise SystemExit("Give a sim designation or --task-file and --task-index")
    return 0 if run_sim(project, desig, int_length, walltime) else 1


def cmd_scan(args) -> None:
    from .scan.scan import scan_project
    escapes = scan_project(Project(args.project_dir), args.processes)
    escaped = int(escapes['escaped'].sum()) if len(escapes) else 0
    print(f"{escaped} of {len(escapes)} particles escaped")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog='asteroid_sim', description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)

    def command(name, func, help_text):
        c = sub.add_parser(name, help=help_text)
        c.add_argument('project_dir')
        c.set_defaults(func=func)
        return c

    c = command('init', cmd_init, 'write a project.json to edit')
    c.add_argument('--family-id')
    c.add_argument('--names', nargs='+')
    command('subjects', cmd_subjects, 'fetch subjects and active bodies')
    c = command('build', cmd_build, 'write the input sims')
    c.add_argument('--force', action='store_true', help='rebuild even though run logs exist')
    c = command('status', cmd_status, 'report sim status')
    c.add_argument('--int-length', type=float, help='target integration length in years')
    c.add_argument('-v', '--verbose', action='store_true', help='list complete sims too')
    c = command('run', cmd_run, 'run every incomplete sim')
    c.add_argument('--backend', choices=['local', 'pbs', 'dryrun'], default='local')
    c.add_argument('--int-length', type=float, help='years, default from project.json')
    c.add_argument('--walltime', type=float, help='hours, default from project.json')
    c.add_argument('--processes', type=int)
    c.add_argument('--sims', nargs='+', help='only these sims, e.g. 00003 actives')
    c = command('run-one', cmd_run_one, 'run one sim')
    c.add_argument('sim', nargs='?')
    c.add_argument('--int-length', type=float)
    c.add_argument('--walltime', type=float)
    c.add_argument('--task-file')
    c.add_argument('--task-index', type=int, default=0)
    c = command('scan', cmd_scan, 'scan the logs')
    c.add_argument('--processes', type=int)
    return p


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    result = args.func(args)
    return result if isinstance(result, int) else 0


if __name__ == '__main__':
    sys.exit(main())
