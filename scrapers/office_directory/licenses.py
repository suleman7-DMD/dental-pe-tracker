"""Local-only quality control for provider signals, never a public license or closure assertion.

Illinois IDFPR's Professional Licensing dataset (ODbL) is used here to review the clinical
signal from CMS. License addresses, discipline, and other personal fields are not requested.
The release never contains license numbers, statuses or license-derived clinician profiles.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict

import requests

from .identity import compact
from .sources import UA, digest, dump, emit, lines, now

REGISTRY = 'https://data.illinois.gov/resource/pzzh-kp68.json'
CREDIT = 'https://data.illinois.gov/Business-and-Workforce/Professional-Licensing/pzzh-kp68'
DENTIST = 'LICENSED DENTIST'
SPECIALIST = 'LICENSED SPECIALIST IN DENTISTRY'


def key(value):
    """Match full Illinois numbers, with punctuation or missing leading zeros only."""
    if not value or not re.fullmatch(r'[.\d -]+', value):
        return ''
    digits = re.sub(r'\D', '', value)
    return digits.zfill(9) if 7 <= len(digits) <= 9 else ''


def name(row):
    # One source may include the middle name in the first-name column.
    first = compact(row.get('first')).partition(' ')[0]
    return tuple(re.sub('[^A-Z]', '', text.upper()) for text in (first, compact(row.get('last'))))


def practitioners():
    """One public read. Aggregate locally because license numbers can have multiple events."""
    response = requests.get(REGISTRY, headers={'User-Agent': UA}, params={
        '$select': 'distinct license_number,description,first_name,last_name,license_status,expiration_date',
        '$where': f"license_type='DENTAL' AND description in ('{DENTIST}','{SPECIALIST}')",
        '$limit': 50000,
    }, timeout=95)
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list) or not 15000 < len(rows) < 50000:
        raise ValueError('Incomplete IDFPR data')
    return rows


def classify(providers, registry, as_of):
    """Require corroboration of name and number. Leave ambiguous, stale or absent data unknown."""
    entries = defaultdict(set)
    specialists = set()
    general = defaultdict(set)
    for record in registry:
        identifier = key(record.get('license_number'))
        who = name(dict(first=record.get('first_name'), last=record.get('last_name')))
        if not identifier or not all(who) or len(who[0]) < 2:
            continue
        try:
            expires = dt.datetime.strptime(record['expiration_date'], '%m/%d/%Y').date()
        except (TypeError, ValueError, KeyError):
            continue
        status = record['license_status'].upper()
        # An active record near a renewal boundary can be stale. Do not guess.
        if status == 'ACTIVE' and expires < as_of:
            continue
        active = status == 'ACTIVE'
        is_spec = record['description'] == SPECIALIST
        entries[identifier].add((who, active, is_spec))
        if active and is_spec:
            specialists.add(who)
        if active and not is_spec:
            general[who].add(identifier)
    results = {}
    for p in providers:
        if p.get('org') or p['npi'] in results:
            continue
        who = name(p)
        found = set()
        for number in p.get('il_licenses', []):
            candidates = entries.get(key(number), set())
            if len(candidates) != 1:
                continue
            person, active, spec = next(iter(candidates))
            if person != who:
                continue
            if active:
                found.add('specialist' if spec else 'active')
            elif not spec:
                found.add('recheck')
        if 'specialist' in found:
            value = 'specialist'
        elif 'active' in found:
            # Same-name specialty license is a review prompt only. Identical names can be different people.
            value = 'check_scope' if who in specialists and len(general[who]) == 1 else 'active'
        elif found and who not in specialists and not general[who]:
            value = 'recheck'
        else:
            continue
        results[p['npi']] = value
    return results


def collect(out):
    registry = practitioners()
    ref = out / 'nppes.jsonl'
    results = classify(lines(ref), registry, dt.date.today())
    counts = dict(Counter(results.values()))
    if len(results) < 3000 or counts.get('active', 0) < 2000:
        raise ValueError('Low license linkage. Refresh the NPPES extract and check IDFPR schema.')
    file = out / 'idfpr.jsonl'
    with file.with_suffix('.partial').open('w') as f:
        for npi, signal in sorted(results.items()):
            emit(f, dict(npi=npi, signal=signal))
    file.with_suffix('.partial').replace(file)
    dump(out / 'idfpr.meta.json', dict(source=CREDIT, license='ODbL', completed=now(), rows=len(results),
                                       counts=counts, nppes=digest(ref), sha256=digest(file)))
    print('IDFPR provider cross-check:', counts)
