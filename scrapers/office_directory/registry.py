"""Generate private near-miss lists. A provider location alone cannot establish a practice."""
from __future__ import annotations

from collections import Counter, defaultdict
import datetime as dt
from itertools import zip_longest

from .identity import phone, same_building, site
from .release import report
from .sources import NEARBY, digest, dump, lines, load
from .store import encode


def providers(source, expanded=None):
    """Allow an older frozen run to use a re-extract only if all existing fields agree."""
    if expanded and expanded != source:
        for before, row in zip_longest(lines(source), lines(expanded)):
            if (not before or not row or row.keys() != before.keys() | {'fax', 'enumerated'}
                    or any(row[k] != v for k, v in before.items())):
                raise ValueError('Provider re-extract differs from the frozen NPPES collection')
            yield row
    else:
        yield from lines(source)


def records(contacts, registrations, as_of):
    indexed = defaultdict(list)
    phones = defaultdict(set)
    booked = defaultdict(list)
    for group, entries in contacts.items():
        for office in entries:
            a, n = site(office), phone(office.get('phone'))
            if n:
                indexed[n].append((group, a, office))
            if group == 'offices':
                if n:
                    phones[n].add(office['id'])
                booked[a.zip, a.house].append((a, office['id']))
    near = {}
    numbers = set()
    recent = []
    for row in registrations:
        if 'fax' not in row or 'enumerated' not in row:
            raise ValueError('This NPPES cache predates fax collection. Use --file with the matching expanded extract.')
        number, fax = phone(row.get('phone')), phone(row['fax'])
        a = site(row)
        for value in {number, fax} - {''}:
            for group, b, office in indexed.get(value, ()):
                if not same_building(a, b):
                    continue
                key = group, office['id']
                if value == number:
                    numbers.add(key)
                elif value == fax:
                    item = near.setdefault(key, dict(group=group, id=office['id'], name=office.get('name'),
                                                      address=office['address'], zip=a.zip, phone=value,
                                                      fax_npis=set(), other_phones=set()))
                    item['fax_npis'].add(row['npi'])
                    if number:
                        item['other_phones'].add(number)
        if not row.get('org') or not row['enumerated']:
            continue
        enrolled = dt.datetime.strptime(row['enumerated'], '%m/%d/%Y').date()
        if not 0 <= (as_of - enrolled).days < 365:
            continue
        neighbors = {k for b, k in booked[a.zip, a.house] if same_building(a, b)}
        same_phone = phones.get(number, set())
        evidence = ('building_and_phone' if neighbors & same_phone else 'different_contacts' if neighbors and same_phone
                    else 'building' if neighbors else 'other_building' if same_phone else 'unlinked')
        recent.append(dict(npi=row['npi'], org=row['org'], dba=row.get('dba'), site=row['site'],
                           enumerated=enrolled.isoformat(), updated=row.get('updated'), phone=number,
                           address=row['address'], suite=row.get('suite'), city=row['city'], zip=a.zip,
                           nearby=a.zip in NEARBY, taxonomy=row.get('primary_taxonomy'), overlap=evidence,
                           same_phone=' '.join(sorted(same_phone)), building=' '.join(sorted(neighbors))))
    alerts = [dict(r, also_phone=k in numbers, fax_npis=' '.join(sorted(r['fax_npis'])),
                   other_phones=' '.join(sorted(r['other_phones']))) for k, r in near.items()]
    return sorted(alerts, key=lambda r: (r['also_phone'], r['group'], r['id'])), sorted(
        recent, key=lambda r: (r['overlap'], r['nearby'], r['zip'], r['npi'], r['site']))


def write(out, expanded=None):
    bundle = load(out / 'edition.json')
    source = out / 'nppes.jsonl'
    if digest(source) != load(out / 'nppes.meta.json')['sha256']:
        raise ValueError('Check the original NPPES collection before evaluating contacts')
    contacts = {'offices': bundle['offices']}
    for label in ('research', 'discoveries'):
        if (out / (label + '.jsonl')).is_file():
            contacts[label] = lines(out / (label + '.jsonl'))
    alerts, recent = records(contacts, providers(source, expanded), dt.date.fromisoformat(bundle['asOf']))
    dest = out / 'registry'
    dest.mkdir(exist_ok=True)
    report(dest / 'fax.csv', alerts,
           'group id name address zip phone also_phone fax_npis other_phones'.split())
    report(dest / 'recent.csv', recent,
           ('npi org dba site enumerated updated phone address suite city zip nearby taxonomy '
            'overlap same_phone building').split())
    stats = dict(edition=encode(bundle)[0], asOf=bundle['asOf'], extract=digest(expanded or source),
                 fax=Counter(r['group'] for r in alerts), faxOnly=Counter(r['group'] for r in alerts if not r['also_phone']),
                 organizationSites=len(recent), organizations=len({r['npi'] for r in recent}),
                 overlap=Counter(r['overlap'] for r in recent), nearby=sum(r['nearby'] for r in recent))
    dump(dest / 'overview.json', stats)
    print('Fax conflicts', dict(stats['faxOnly']), 'organization site leads in trailing year', len(recent))
    print('Review only. Enumeration dates refer to NPIs. See', dest)
