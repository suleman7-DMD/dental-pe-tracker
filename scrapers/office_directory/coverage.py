"""Match a sealed, externally assembled ZIP study against its original edition."""
from __future__ import annotations

from collections import Counter
import datetime as dt
import hashlib
import json
from pathlib import Path
import re

from .audit import rate
from .decisions import IDENTIFIER, fingerprint, require_text
from .identity import compatible, phone, same_building, site
from .notes import valid_date
from .sites import public_url
from .sources import digest, dump, lines, load
from .store import encode


def draw(watched, seed, size):
    """No office counts or patient contacts are inputs to the ZIP draw."""
    if not require_text(seed, 150) or not 1 <= size <= len(watched):
        raise ValueError('Specify a seed and a sample within the watched frame')
    return sorted(watched, key=lambda z: hashlib.sha256(f'{seed}|{z}'.encode()).hexdigest())[:size]


def links(row):
    urls = row.get('links')
    return (isinstance(urls, list) and bool(urls) and all(isinstance(u, str) and public_url(u)
            and 'solsticebenefits.com' not in u.lower() for u in urls))


def validate_inputs(protocol, references, watched, today):
    sample = protocol['sample']
    if (protocol['scope'] != len(watched) or sample != draw(watched, protocol['seed'], len(sample))
            or not re.fullmatch('[a-f0-9]{64}', protocol['edition'])):
        raise ValueError('Check the frozen revision and sampled ZIPs')
    if not references:
        raise ValueError('Reference set is empty')
    keys = set()
    locations = {}
    for r in references:
        key = r.get('reference')
        if not isinstance(key, str) or not IDENTIFIER.fullmatch(key) or key in keys:
            raise ValueError('Each sampled practice needs a distinct reference')
        keys.add(key)
        if (r.get('zip') not in sample or not valid_date(r.get('lookedUp'), today)
                or r.get('evidence') not in ('practice', 'indexed_practice') or not links(r)
                or not all(require_text(r.get(f), 180) for f in ('office', 'city', 'address'))):
            raise ValueError(f'Check name, ZIP, date or practice evidence for {key}')
        a = site(r)
        if not a.valid or a.conflict or not isinstance(r.get('alsoCall', []), list):
            raise ValueError(f'Check the physical address and alternate lines for {key}')
        numbers = [r.get('phone'), *r.get('alsoCall', [])]
        if not all(phone(n) and n == phone(n) for n in numbers) or len(numbers) != len(set(numbers)):
            raise ValueError(f'Use distinct ten-digit contact numbers for {key}')
        for number in numbers:
            for other in locations.get(number, ()):
                if compatible(a, other, matched_phone=True):
                    raise ValueError(f'Repeated patient contact at the same location for {key}')
            locations.setdefault(number, []).append(a)


def seal(folder, watched, today):
    """Write once. Never read an edition or look up a candidate in this step."""
    protocol = load(folder / 'protocol.json')
    rows = list(lines(folder / 'reference.jsonl'))
    validate_inputs(protocol, rows, watched, today)
    manifest = dict(edition=protocol['edition'], protocol=fingerprint(protocol),
                    reference=digest(folder / 'reference.jsonl'), count=len(rows))
    with (folder / 'manifest.json').open('x') as f:
        json.dump(manifest, f, indent=2)
        f.write('\n')
    return manifest


def candidates(reference, offices):
    """A shared phone, building or suite alone never establishes a match."""
    a = site(reference)
    numbers = {reference['phone'], *reference.get('alsoCall', [])}
    choices = dict(primary=[], alternate=[], building=[], phone=[])
    for o in offices:
        b, n = site(o), phone(o['phone'])
        if n in numbers:
            choices['phone'].append(o['id'])
        if same_building(a, b, matched_phone=n in numbers):
            choices['building'].append(o['id'])
            if n in numbers and compatible(a, b, matched_phone=True):
                choices['primary' if n == reference['phone'] else 'alternate'].append(o['id'])
    return choices


def score(protocol, references, offices, decisions, today):
    """Use a one-to-one reviewed crosswalk and count every sealed row, including unknowns."""
    by_id = {o['id']: o for o in offices}
    pairs = {}
    taken = set()
    for row in decisions:
        key, result, match = row['reference'], row['result'], row.get('match')
        if key in pairs or result not in ('present', 'omitted', 'unresolved', 'reference_error'):
            raise ValueError('Unexpected result or repeated reference')
        if (not valid_date(row.get('checked'), today) or not require_text(row.get('note'), 650)
                or ('links' in row and not links(row))):
            raise ValueError(f'Check the review date, explanation or sources for {key}')
        if result == 'present':
            if not isinstance(match, str) or match not in by_id or match in taken:
                raise ValueError('Each confirmed match needs one distinct office in the frozen edition')
            taken.add(match)
        elif match is not None:
            raise ValueError('Only present references can name a match')
        pairs[key] = row
    if len(pairs) != len(references) or pairs.keys() != {r['reference'] for r in references}:
        raise ValueError('Review every reference in the frozen list exactly once')

    details = {z: Counter() for z in protocol['sample']}
    for office in offices:
        if office['zip'] in details:
            tally = details[office['zip']]
            tally['directory'] += 1
            if office['id'] not in taken:
                tally['directoryOnly'] += 1
    for r in references:
        row = pairs[r['reference']]
        c = candidates(r, offices)
        tally = details[r['zip']]
        tally['reference'] += 1
        tally['primary'] += bool(c['primary'])
        tally['alternateOnly'] += bool(c['alternate'] and not c['primary'])
        tally['atBuilding'] += bool(c['building'])
        tally[row['result']] += 1
        if row['result'] == 'present' and row['match'] not in c['primary'] + c['alternate']:
            if not links(row):
                raise ValueError(f"Source the contact discrepancy for {r['reference']}")
            tally['reviewOnly'] += 1
    total = sum(details.values(), Counter())
    fields = ('reference', 'primary', 'alternateOnly', 'atBuilding', 'present', 'reviewOnly',
              'omitted', 'unresolved', 'reference_error', 'directory', 'directoryOnly')

    def counts(group):
        return {f: group[f] for f in fields}

    return dict(edition=protocol['edition'], totals=counts(total),
                byZip={z: counts(group) for z, group in details.items()},
                primaryOverlap=rate(total['primary'], len(references), interval=False),
                adjudicatedOverlap=rate(total['present'], len(references), interval=False),
                scope='Only the preselected ZIPs and the observed outside practices. '
                      'A directory-only office may simply be absent from these searches. '
                      'These counts do not measure market recall or accuracy.')


def check_reverse(sample, offices, decisions, reverse, today):
    """Keep searches by saved contact separate from the pre-match reference."""
    matches = {r['match'] for r in decisions if r['result'] == 'present'}
    inside = {r['id']: r for r in offices if r['zip'] in sample}
    missing = inside.keys() - matches
    reviewed = set()
    evidence = Counter()
    for row in reverse:
        key = row.get('id')
        source = row.get('contactEvidence')
        if not isinstance(key, str) or key not in missing or key in reviewed:
            raise ValueError('Review only distinct directory-only contacts from the frozen ZIPs')
        office = inside[key]
        if (row.get('zip') != office['zip'] or row.get('savedWebsite') is not bool(office.get('website'))
                or source not in ('practice', 'practice_index', 'other_index')
                or not valid_date(row.get('checked'), today) or not links(row)):
            raise ValueError(f'Check the reverse comparison for {key}')
        evidence[source] += 1
        reviewed.add(key)
    if reviewed != missing:
        raise ValueError('Review every directory-only office in the sampled ZIPs')

    def group(has_website):
        keys = {k for k, o in inside.items() if bool(o.get('website')) == has_website}
        return dict(directory=len(keys), present=len(keys & matches), directoryOnly=len(keys & missing))

    return dict(withWebsite=group(True), withoutWebsite=group(False),
                directoryOnlyEvidence=dict(sorted(evidence.items())))


def compare(out: Path, manifest_path: Path):
    folder = manifest_path.parent
    manifest = load(manifest_path)
    protocol = load(folder / 'protocol.json')
    refs = list(lines(folder / 'reference.jsonl'))
    if (manifest['protocol'] != fingerprint(protocol) or manifest['count'] != len(refs)
            or manifest['reference'] != digest(folder / 'reference.jsonl')):
        raise ValueError('Coverage protocol or reference changed after sealing')
    bundle = load(out / 'edition.json')
    if not encode(bundle)[0] == protocol['edition'] == manifest['edition']:
        raise ValueError('Use the original frozen edition for the coverage comparison')
    watched = {z['zip'] for z in bundle['zips'] if not z.get('nearby')}
    today = dt.datetime.now(dt.timezone.utc).date()
    validate_inputs(protocol, refs, watched, today)
    offices = [r for r in bundle['offices'] if r['zip'] in watched]
    decisions = list(lines(folder / 'crosswalk.jsonl'))
    result = score(protocol, refs, offices, decisions, today)
    reverse = folder / 'reverse.jsonl'
    if reverse.exists():
        result['reverse'] = check_reverse(protocol['sample'], offices, decisions, lines(reverse), today)
    dump(out / 'coverage.json', result)
    print(json.dumps(result['totals'], indent=2))
    return result
