"""Freeze a uniform office sample, blind to grades. Score every draw, including unresolved cases."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from . import store
from .release import validate
from .sites import public_url
from .sources import dump, emit, lines, load

KEY = 'chicagoland-gp-audit-v1'
SAMPLE_N = 200
FIELDS = ('identity', 'address', 'phone', 'general', 'active')
RUBRIC = {
    'identity': 'The patient-facing practice or currently affiliated general dentist can be identified here.',
    'address': 'ZIP and street match. A published suite may be absent in the check, never contradicted.',
    'phone': 'The public number connects to this office or its published booking desk.',
    'general': 'Routine general care for adults is offered. Specialty-only and child-only locations fail.',
    'active': 'Current practice or network evidence supports operation at this location, with no later conflict.',
    'evidence': 'Use a practice or health-system source, or at least two distinct independent public sources. '
                'Records-only means evidence is indirect. Use unknown if the evidence falls short. '
                'A search miss, crawl failure or missing detail alone is never a contradiction.',
    'scoring': 'Pass requires yes on all five. Any explicit no is a discrepancy. The rest are inconclusive. '
               'Primary rate is passes divided by every sampled office. This tests public support, '
               'not actual phone pickup, patient availability, ownership, map precision or population recall.',
}


def draw(bundle, count=SAMPLE_N):
    edition = store.encode(bundle)[0]
    watched = {z['zip'] for z in bundle['zips'] if not z.get('nearby')}
    rows = [o for o in bundle['offices'] if o['zip'] in watched]
    if not 1 <= count <= len(rows):
        raise ValueError('Sample size is outside the watched population')

    def rank(o):
        return hashlib.sha256(f"{KEY}|{edition}|{o['id']}".encode()).hexdigest()

    sample = [{k: o[k] for k in ('id', 'name', 'address', 'city', 'zip', 'phone', 'website')}
              for o in sorted(rows, key=rank)[:count]]
    return edition, sample


def freeze(out, count=SAMPLE_N):
    bundle = load(out / 'edition.json')
    validate(bundle)
    edition, sample = draw(bundle, count)
    if load(out / 'run.json')['edition'] != edition:
        raise ValueError('Run manifest does not describe this edition')
    folder = out / 'audits' / edition
    folder.mkdir(parents=True, exist_ok=True)
    manifest = dict(edition=edition, asOf=bundle['asOf'], method=KEY, population=bundle['market']['total'],
                    sample=[r['id'] for r in sample], rubric=RUBRIC)
    if (folder / 'manifest.json').exists():
        if load(folder / 'manifest.json') != manifest or list(lines(folder / 'sample.jsonl')) != sample:
            raise ValueError('Existing audit is different. Never replace a frozen sample.')
    else:
        dump(folder / 'edition.json', bundle)
        with (folder / 'sample.jsonl').open('x') as f:
            for r in sample:
                emit(f, r)
        dump(folder / 'manifest.json', manifest)
    print(f'Frozen {len(sample)} of {manifest["population"]} watched-market offices in {folder}')
    return folder


def wilson(passes, total):
    if total == 0:
        return None
    z = 1.959963984540054
    p = passes / total
    d = 1 + z*z / total
    center = (p + z*z / (2*total)) / d
    half = z * math.sqrt((p * (1 - p) + z*z / (4*total)) / total) / d
    return [round(max(0., center - half), 4), round(min(1., center + half), 4)]


def rate(passes, total, *, interval=True):
    result = dict(matches=passes, total=total, fraction=round(passes / total, 4) if total else None)
    if interval:
        result['wilson95'] = wilson(passes, total)
    return result


def outcome(r):
    if any(r.get(f) not in ('yes', 'no', 'unknown') for f in FIELDS):
        raise ValueError(f'Incomplete field check for {r.get("id")}')
    if any(r[f] == 'no' for f in FIELDS):
        return 'discrepancy'
    if all(r[f] == 'yes' for f in FIELDS):
        return 'pass'
    return 'inconclusive'


def score(manifest, decisions):
    ids = set(manifest['sample'])
    if not ids or len(ids) != len(manifest['sample']) or manifest['method'] != KEY or manifest['rubric'] != RUBRIC:
        raise ValueError('Invalid sample or rubric')
    checked = {}
    counts = Counter()
    for r in decisions:
        key = r['id']
        verdict = outcome(r)
        if key not in ids or key in checked:
            raise ValueError('Decision outside draw or duplicate ' + key)
        if not (dt.date.fromisoformat(manifest['asOf']) <= dt.date.fromisoformat(r['date'])
                <= dt.datetime.now(dt.timezone.utc).date()):
            raise ValueError('Invalid review date ' + key)
        links = r.get('links', [])
        if not r.get('note') or any(not public_url(url) for url in links):
            raise ValueError('Missing audit trail ' + key)
        mode = r['evidence']
        if mode not in ('practice', 'records', 'insufficient') or (mode == 'insufficient' and verdict != 'inconclusive'):
            raise ValueError('Invalid evidence type ' + key)
        domains = {(urlsplit(url).hostname or '').removeprefix('www.') for url in links}
        if len(domains) < {'practice': 1, 'records': 2, 'insufficient': 0}[mode]:
            raise ValueError('Insufficient distinct sources ' + key)
        checked[key] = r
        counts[verdict] += 1
    if ids != set(checked):
        raise ValueError(f'Incomplete audit. {len(ids) - len(checked)} offices remain. No score issued.')
    total = len(ids)
    return dict(edition=manifest['edition'], population=manifest['population'], audited=total,
                allFields=rate(counts['pass'], total), discrepancies=counts['discrepancy'],
                inconclusive=counts['inconclusive'], conclusiveOnly=rate(counts['pass'], total - counts['inconclusive']),
                byField={f: dict(Counter(r[f] for r in checked.values())) for f in FIELDS},
                byEvidence={kind: dict(Counter(outcome(r) for r in checked.values() if r['evidence'] == kind))
                            for kind in ('practice', 'records', 'insufficient')})


def grade(folder: Path, decisions=None):
    # Accept either an explicit frozen snapshot or the run used by 'sample'.
    # A run can have several historical audits. Never select one by timestamp.
    expected = None
    if not (folder / 'manifest.json').is_file() and (folder / 'run.json').is_file():
        expected = store.encode(load(folder / 'edition.json'))[0]
        if load(folder / 'run.json')['edition'] != expected:
            raise ValueError('Run manifest does not describe this edition')
        folder = folder / 'audits' / expected
        if not all((folder / name).is_file() for name in ('manifest.json', 'edition.json', 'sample.jsonl')):
            raise ValueError('No complete audit for this edition. Use sample first or specify '
                             'an earlier frozen audit with --run <run>/audits/<edition>.')
    manifest = load(folder / 'manifest.json')
    if expected is not None and manifest['edition'] != expected:
        raise ValueError('Audit describes a different edition')
    if (folder / 'edition.json').is_file():
        bundle = load(folder / 'edition.json')
        key, rows = draw(bundle, len(manifest['sample']))
        if (key != manifest['edition'] or [r['id'] for r in rows] != manifest['sample']
                or bundle['asOf'] != manifest['asOf'] or bundle['market']['total'] != manifest['population']
                or list(lines(folder / 'sample.jsonl')) != rows):
            raise ValueError('Frozen sample no longer matches the edition')
    result = score(manifest, lines(decisions or folder / 'decisions.jsonl'))
    print(json.dumps(result, indent=2))
    return result
