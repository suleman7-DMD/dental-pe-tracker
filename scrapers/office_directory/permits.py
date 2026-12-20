"""Chicago dental building work. Generate discovery leads without inferring occupancy."""
from __future__ import annotations

from collections import defaultdict
import csv
import datetime as dt
import re

import requests

from .identity import parse, same_building, site
from .release import report
from .sites import PERMIT_PREFIX, permit_url
from .sources import UA, digest, dump, load
from .store import encode

API = PERMIT_PREFIX.partition('?')[0]
TERMS = ('DENTAL', 'DENTIST', 'ORTHODONT', 'ORAL SURG', 'ENDODONT', 'PERIODONT')
DENTAL = re.compile(r'\b(?:' + '|'.join(TERMS) + ')', re.I)
COLUMNS = ('id,permit_,permit_type,issue_date,street_number,street_direction,street_name,work_description,'
           'permit_status,permit_milestone')
MAX_ROWS = 25000


def collect(start, end):
    condition = ' OR '.join(f"upper(work_description) LIKE '%{t}%'" for t in TERMS)
    until = end + dt.timedelta(days=1)
    params = {'$select': COLUMNS, '$order': 'issue_date DESC, id DESC', '$limit': MAX_ROWS,
              '$where': f"issue_date >= '{start}' AND issue_date < '{until}' AND ({condition})"}
    res = requests.get(API, params=params, headers={'User-Agent': UA}, timeout=(10, 120))
    res.raise_for_status()
    data = res.json()
    if not isinstance(data, list) or not 0 < len(data) < MAX_ROWS:
        raise ValueError('Missing or potentially truncated permit extract')
    return data


def permits_by_place(rows, start, end):
    """One group per parsed address, keeping all matching permits, including possible conversions."""
    groups = defaultdict(list)
    for p in rows:
        issued = dt.date.fromisoformat(p['issue_date'][:10])
        if not start <= issued <= end or not DENTAL.search(p['work_description']):
            continue
        permit_url(p['permit_'])
        address = ' '.join(p[k] for k in ('street_number', 'street_direction', 'street_name') if p.get(k))
        # The city query has no postal codes. Use a constant only for grouping permit spellings.
        a = parse('60601', address)
        groups[a.building if a.valid else ('unparsed', address)].append((p, address))
    for items in groups.values():
        yield sorted(items, key=lambda x: (x[0]['issue_date'], str(x[0]['id'])), reverse=True)


def buildings(rows, key):
    index = defaultdict(list)
    for r in rows:
        if r['city'].strip().casefold() == 'chicago':
            a = site(r)
            if a.valid:
                index[a.house].append((a, r[key]))
    return index


def matches(address, index):
    house = parse('60601', address).house
    return ' '.join(sorted({k for a, k in index.get(house, ())
                           if same_building(a, parse(a.zip, address))}))


def compare(groups, offices, registrations):
    booked = buildings(offices, 'id')
    registered = buildings(registrations, 'npi')
    records = []
    for items in groups:
        newest, place = items[0]
        for item, address in items:
            records.append(dict(latest=newest['permit_'], address=address, permit=item['permit_'],
                                issued=item['issue_date'][:10], kind=item['permit_type'],
                                status=item.get('permit_status'), milestone=item.get('permit_milestone'),
                                office_ids=matches(place, booked), npis=matches(place, registered),
                                description=item['work_description'], source=permit_url(item['permit_'])))
    return sorted(records, key=lambda r: (r['issued'], r['permit']), reverse=True)


def write(out, offline=False):
    bundle = load(out / 'edition.json')
    edition = encode(bundle)[0]
    end = dt.date.fromisoformat(bundle['asOf'])
    start = dt.date(end.year - 3, 1, 1)
    reg = out / 'registry'
    recent = reg / 'recent.csv'
    include = (recent.exists() and (reg / 'overview.json').exists()
               and load(reg / 'overview.json').get('edition') == edition)
    registrations = []
    if include:
        with recent.open(encoding='utf-8-sig', newline='') as f:
            registrations = list(csv.DictReader(f))
    else:
        print('No current registry report. Skipping the optional NPI comparison.')
    dest = out / 'permits'
    dest.mkdir(parents=True, exist_ok=True)
    source = dest / 'chicago.json'
    if offline:
        cache = load(source)
        if cache['start'] != str(start) or cache['end'] != str(end):
            raise ValueError('Cached Chicago permit dates differ from this edition')
    else:
        cache = dict(start=str(start), end=str(end), checked=dt.datetime.now(dt.timezone.utc).isoformat(),
                     rows=collect(start, end))
    data = compare(permits_by_place(cache['rows'], start, end), bundle['offices'], registrations)
    latest = [r for r in data if r['latest'] == r['permit']]
    if not latest or len({r['permit'] for r in data}) != len(data):
        raise ValueError('Missing or repeated Chicago permit numbers')
    if not offline:
        dump(source, cache)
    fields = 'latest address permit issued kind status milestone office_ids npis description source'.split()
    report(dest / 'all.csv', data, fields)
    report(dest / 'addresses.csv', sorted(latest, key=lambda r: (bool(r['office_ids']), not r['npis'])), fields)
    unmatched = [r for r in latest if not r['office_ids']]
    stats = dict(edition=edition, start=str(start), end=str(end), checked=cache['checked'],
                 extract=digest(source), registry=digest(recent) if include else None,
                 permits=len(data), addresses=len(latest), unmatched=len(unmatched),
                 unmatchedWithRegistration=sum(bool(r['npis']) for r in unmatched) if include else None)
    dump(dest / 'overview.json', stats)
    print(len(data), 'permits at', len(latest), 'addresses,', len(unmatched), 'without a building match')
    print('Discovery only. Check whether a practice sees adults there before including it.', dest)
