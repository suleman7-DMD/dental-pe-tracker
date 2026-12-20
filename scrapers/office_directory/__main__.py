"""Run with ./directory/run. Collection and builds are previews until --publish."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys

from . import audit, decisions, notes, quality, research, sources, store, workflow
from .sources import ROOT, load


def cli():
    parser = argparse.ArgumentParser(prog='./directory/run', description=__doc__)
    parser.add_argument('action', choices=['refresh', 'build', 'enrich', 'map', 'import', 'check', 'status', 'rollback',
                                          'benchmark', 'coverage', 'sample', 'score', 'next', 'apply', 'handoff',
                                          'centers', 'website', 'registry', 'permits', 'equipment', 'briefing', 'test'],
                        help='refresh downloads and resolves. build uses this run’s cache. status reads the live edition.')
    parser.add_argument('--run', type=Path, help='Resume or inspect a run folder. For score, a run or frozen audit folder.')
    parser.add_argument('--axle', type=Path, help='Optional local directory of unmodified Data Axle CSV exports.')
    parser.add_argument('--publish', action='store_true', help='Switch the live directory after validation and verify read-back.')
    parser.add_argument('--offline', action='store_true', help='Build without accessing any external service.')
    parser.add_argument('--quick', action='store_true', help='Skip collection of optional profiles during refresh.')
    parser.add_argument('--workers', type=int, default=8, help='Concurrent domains during contact checks, from 1 to 16.')
    parser.add_argument('--edition', help='Full SHA-256 revision to restore when rolling back.')
    parser.add_argument('--limit', type=int, default=5, help='Maximum number of questions to show with next.')
    parser.add_argument('--zip', help='Filter next to a single watched ZIP.')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--bucket', choices=research.BUCKETS, help='Filter next to a research category.')
    group.add_argument('--recheck', choices=('all', *quality.RECHECK), help='Inspect a contact on the published list.')
    group.add_argument('--discover', action='store_true', help='Check private location leads from practice websites.')
    group.add_argument('--notes', nargs='?', const='all', choices=('all', *notes.TAGS),
                       help='Use the profile workflow instead of changing office identities (next or apply).')
    parser.add_argument('--id', help='Look up one research item with next.')
    parser.add_argument('--size', type=int, default=audit.SAMPLE_N, help='Number of listings to randomly sample.')
    parser.add_argument('--file', type=Path, help='Decisions, coverage manifest, expanded NPPES extract or private briefing text.')
    parser.add_argument('--draft', type=Path, help='New private file for pending decisions or a briefing review.')
    parser.add_argument('--preview', action='store_true', help='Validate a review batch without saving or publishing.')
    args = parser.parse_args()
    if args.limit < 1 or args.limit > 1000:
        parser.error('--limit must be between 1 and 1000')
    if args.quick and args.action != 'refresh':
        parser.error('--quick applies to refresh')
    if args.notes and args.action not in ('next', 'apply'):
        parser.error('--notes applies to next or apply')
    if args.publish and args.action not in ('refresh', 'enrich', 'build', 'rollback', 'apply'):
        parser.error('--publish applies to refresh, enrich, build, apply or rollback')
    if args.preview and (args.action != 'apply' or args.publish):
        parser.error('--preview is for local decision validation only')
    if args.action == 'apply' and not args.file:
        parser.error('apply requires --file')
    if args.action == 'coverage' and (not args.file or not args.run):
        parser.error('coverage requires --run <original edition folder> --file <coverage manifest>')
    if args.draft and args.action not in ('next', 'briefing'):
        parser.error('--draft is for next or briefing')
    if args.offline and (args.action not in ('build', 'centers', 'permits', 'equipment') or args.publish):
        parser.error('--offline is for local builds and cached center, permit or equipment reviews')
    if args.action == 'rollback' and (not args.publish or not re.fullmatch('[0-9a-f]{64}', args.edition or '')):
        parser.error('rollback requires --edition <revision> and --publish')
    if args.action == 'import' and not args.axle:
        parser.error('import needs an --axle folder')
    if args.axle and args.action not in ('refresh', 'import'):
        parser.error('--axle applies to refresh or import')
    return args


def main():
    os.umask(0o077)
    args = cli()
    if args.action == 'test':
        import unittest

        tests = unittest.defaultTestLoader.discover(str(ROOT / 'directory' / 'tests'))
        if not tests.countTestCases() or not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful():
            raise SystemExit(1)
        return
    if args.action == 'rollback':
        store.publish(None, rollback=args.edition)
        store.verify()
        return
    if args.action == 'status':
        bundle, revision = store.read_active()
        print(json.dumps(dict(edition=revision, date=bundle['asOf'], watched=bundle['market'],
                              includingNearby=bundle['summary']), indent=2)
              if bundle else 'No active edition.')
        return
    today = dt.datetime.now(dt.timezone.utc).date()
    base = ROOT / 'data/office_directory'
    run = args.run
    if not run and args.action in ('apply', 'next', 'enrich', 'build', 'sample', 'score',
                                   'benchmark', 'map', 'handoff', 'centers', 'website', 'registry', 'permits',
                                   'equipment', 'briefing'):
        prepared = sorted(p.parent for p in base.glob('????-??-??/edition.json'))
        if prepared:
            run = prepared[-1]
    out = (run or base / today.isoformat()).expanduser().resolve()
    if args.action == 'briefing':
        from .briefings import write
        write(out, args.file.expanduser() if args.file else None, args.draft.expanduser() if args.draft else None)
        return
    if args.action == 'next':
        if args.notes:
            notes.show(out, today, args.notes, args.limit, args.zip, args.id,
                       args.draft.expanduser() if args.draft else None)
            return
        tasks = research.show(out, args.limit, args.zip, args.bucket, args.id, args.recheck, args.discover)
        if args.draft:
            decisions.draft(tasks, args.draft.expanduser(), today)
        return
    if args.action == 'check':
        store.verify(load(out / 'edition.json') if args.run else None)
        return
    if args.action == 'benchmark':
        from .benchmark import evaluate
        evaluate(out)
        return
    if args.action == 'coverage':
        from .coverage import compare
        compare(out, args.file.expanduser())
        return
    if args.action == 'handoff':
        from .handoff import write
        write(out)
        return
    if args.action == 'centers':
        from .centers import write
        write(out, offline=args.offline)
        return
    if args.action == 'website':
        from .readback import check
        check(out)
        return
    if args.action == 'registry':
        from .registry import write
        write(out, args.file.expanduser() if args.file else None)
        return
    if args.action == 'permits':
        from .permits import write
        write(out, offline=args.offline)
        return
    if args.action == 'equipment':
        from .equipment import write
        write(out, today, offline=args.offline)
        return
    if args.action == 'sample':
        audit.freeze(out, args.size)
        return
    if args.action == 'score':
        audit.grade(out, args.file)
        return
    if args.action in ('refresh', 'import'):
        out.mkdir(parents=True, exist_ok=True)
    if not out.is_dir():
        raise ValueError('Run folder missing. Use refresh or set --run.')
    print('Run folder', out)
    if args.action == 'import':
        zips = load(out / 'zips.json') if (out / 'zips.json').exists() else sources.scope()
        sources.axle(out, zips, args.axle.expanduser())
        return
    if args.action == 'refresh':
        folder = args.axle
        if folder is None:
            inbox = ROOT / 'data/data-axle/inbox'
            if inbox.exists() and any(p.suffix.lower() == '.csv' for p in inbox.rglob('*')):
                folder = inbox
        workflow.collect(out, folder.expanduser() if folder else None, args.workers)
    if args.action in ('refresh', 'map'):
        workflow.map_addresses(out)
        if args.action == 'map':
            return
    if args.action == 'enrich' or (args.action == 'refresh' and not args.quick):
        workflow.enrich(out, today, args.workers)
    with decisions.exclusive():
        current_state = None
        if args.action == 'apply':
            if args.publish:
                current_state = store.read_active()
                if current_state[1] and store.encode(load(out / 'edition.json'))[0] != current_state[1]:
                    raise ValueError('The chosen run differs from the live edition. Review changes locally first.')
            apply = notes.apply if args.notes else decisions.apply
            apply(out, args.file.expanduser(), today, preview=args.preview)
            if args.preview:
                return
        workflow.prepare(out, today, publish=args.publish, previous_state=current_state,
                         offline=args.offline or (args.action == 'apply' and not args.publish))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('Stopped. The run folder can be resumed.')
    except (ValueError, FileNotFoundError, FileExistsError) as exc:
        sys.exit('Directory run stopped. ' + str(exc))
