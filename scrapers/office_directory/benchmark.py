"""Compare dated editions with a plan network kept out of discovery, matching and map construction."""
from __future__ import annotations

from collections import Counter, defaultdict
import datetime as dt
import json
import re

from . import sources, store
from .audit import rate
from .identity import GP_NETWORK, Site, comparison_street, compatible, phone, same_building, site
from .release import validate
from .sources import digest, dump, lines, load

HOLDOUT = 'solstice'


def contacts(raw, watched, year, fanout=12):
    """One unit per phone + postal building. Count a switchboard once per building, even with many dentists."""
    eligible = []
    provider_sites = defaultdict(set)
    report = Counter()
    for r in raw:
        report['rows'] += 1
        if r['zip'] not in watched or str(year) not in r['years'] or not set(r['specialties']) & GP_NETWORK:
            continue
        report['generalRows'] += 1
        a, n, npi = site(r), phone(r['phone']), r['npi']
        if not n or not a.valid or a.conflict or not re.fullmatch('[12][0-9]{9}', npi):
            report['invalid'] += 1
            continue
        key = (a.zip, a.house, comparison_street(a))
        provider_sites[npi].add(key)
        eligible.append((key, n, npi, a.unit))
    groups = defaultdict(lambda: (set(), set()))
    for key, n, npi, unit in eligible:
        if fanout and len(provider_sites[npi]) > fanout:
            report['excessFanout'] += 1
            continue
        npis, units = groups[(*key, n)]
        npis.add(npi)
        if unit:
            units.add(unit)
    report['contacts'] = len(groups)
    report['zips'] = len({z for z, *_ in groups})
    report['multipleSuites'] = sum(len(units) > 1 for _, units in groups.values())
    return groups, dict(report)


def compare(groups, rows):
    houses = defaultdict(list)
    for r in rows:
        a = site(r)
        if a.valid and not a.conflict:
            houses[a.zip, a.house].append((a, phone(r.get('phone'))))
    paired = buildings = 0
    for (z, house, street, n), (_, units) in groups.items():
        references = [Site(z, house, street, unit) for unit in sorted(units or {''})]
        block = houses[z, house]
        match = any(n == number and any(compatible(a, b, matched_phone=True) for b in references)
                    for a, number in block)
        paired += match
        # A substantially weaker comparison. An unrelated tenant can satisfy it.
        buildings += match or any(same_building(a, references[0]) for a, _ in block)
    return dict(addressAndPhone=rate(paired, len(groups), interval=False),
                atBuilding=rate(buildings, len(groups), interval=False))


def evaluate(out):
    edition = load(out / 'edition.json')
    validate(edition)
    revision = store.encode(edition)[0]
    if revision != load(out / 'run.json')['edition'] or HOLDOUT in edition['sources']:
        raise ValueError('Benchmark needs an unchanged preview with the reference network held out')
    watched = {z['zip'] for z in edition['zips'] if not z.get('nearby')}
    baseline = load(out / 'baseline.json')
    if watched != {z['zip'] for z in baseline['zips']}:
        raise ValueError('Mismatched ZIP scopes')
    year = dt.date.fromisoformat(edition['asOf']).year
    sources.network(out, watched, HOLDOUT, year)
    meta = load(out / (HOLDOUT + '.meta.json'))
    path = out / (HOLDOUT + '.jsonl')
    if meta['sha256'] != digest(path):
        raise ValueError('Reference network checksum mismatch')
    groups, counts = contacts(lines(path), watched, year)
    if not groups:
        raise ValueError('No valid general contacts for this year')
    all_contacts, _ = contacts(lines(path), watched, year, fanout=None)
    panel = {k: v for k, v in groups.items() if len(v[0]) >= 2}
    old = baseline['visible']
    resolved = [r for r in old if (r.get('web_check') or {}).get('effect') in ('open_verified', 'open_corrected')]
    active = [r for r in edition['offices'] if r['zip'] in watched]
    sets = {'legacyVisible': old, 'legacyWebPositive': resolved, 'edition': active}

    def measure(ref):
        return {name: compare(ref, rows) for name, rows in sets.items()}

    result = dict(edition=revision, asOf=edition['asOf'], planYear=year, market=len(watched),
                  source=meta['source'], retrieved=meta['completed'][:10], sha256=meta['sha256'],
                  reference=counts, sizes={k: len(v) for k, v in sets.items()},
                  primary=measure(groups), multipleGPs=measure(panel), unrestrictedFanout=measure(all_contacts),
                  note='Overlap with a held-out plan directory. Plan contacts can be stale, incomplete or '
                       'shared across providers. Building matches can include different tenants. '
                       'These are not estimates of market recall, accuracy or current network participation.')
    dump(out / 'benchmark.json', result)
    print(json.dumps(result, indent=2))
    return result
