"""Prepare the public edition and private reconciliation reports. Validation is mandatory on publish."""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
from collections import Counter, defaultdict

from . import discovery, notices, postal, profiles, quality, research
from .decisions import check_neighbors
from .evidence import Evidence, current
from .geo import in_region
from .identity import phone, same_building, site
from .resolve import Resolver, city_name, independent_neighbors, separate_booking_pages
from .sites import CHECKS, checked_files, normalize, public_url, withheld
from .sources import MARKET_SIZE, NEARBY, digest, dump, lines, load

SCHEMA = 1
REQUIRED = ('iema', 'nppes', 'idfpr', 'bcbsil', 'dominion', 'leads')
MAX_SNAPSHOT_AGE = 45
GEO_SOURCES = {'cook_county', 'national_address', 'national_variant', 'census_range',
               'lake_county', 'kane_county', 'will_county', 'dupage_county', 'county_variant',
               'business_estimate', 'county_point', 'site_estimate', 'national_unit', 'map_variant',
               'city_estimate', 'parcel_estimate', 'building_estimate'}
GRADES = {'direct', 'supported', 'reviewed'}
OPEN_REASONS = {'additional_site', 'stale_listing', 'gp_unresolved', 'mixed_specialties', 'possible_move', 'suite_uncertain',
                'suite_occupied', 'phone_alias', 'prior_removal', 'building', 'operating_status', 'listed_only',
                'needs_review', 'prior_phone_conflict', 'conflict', 'no_web_evidence', 'gp_scope', 'expired'}


def verify_collection(out, as_of):
    """Catch publication from a stopped refresh or a modified cache, even if older rows remain."""
    path = out / 'sites.meta.json'
    if path.is_file():
        meta = load(path)
        files = {p.name: digest(p) for p in checked_files(out)}
        if (set(CHECKS) <= files.keys()
                and all(current(meta.get(k), as_of, MAX_SNAPSHOT_AGE) for k in ('first', 'last', 'completed'))
                and meta.get('files') == files and 0 < meta.get('returning', 0) <= meta.get('attempted', 0)):
            return
    raise ValueError('Missing or incomplete website checks. Use refresh to complete the run.')


def integrity(out, as_of):
    stats = {}
    for name in REQUIRED:
        meta = load(out / f'{name}.meta.json')
        if not current(meta['completed'], as_of, MAX_SNAPSHOT_AGE):
            raise ValueError(f'Stale or future {name} source; create a fresh run')
        if meta['sha256'] != digest(out / f'{name}.jsonl'):
            raise ValueError(f'{name} source file changed')
        stats[name] = meta['rows']
    if load(out / 'idfpr.meta.json')['nppes'] != digest(out / 'nppes.jsonl'):
        raise ValueError('Refresh the IDFPR cross-check for this NPPES extract')
    if not (stats['iema'] >= 2500 and stats['nppes'] >= 9000 and stats['idfpr'] >= 3000 and stats['bcbsil'] >= 10000
            and stats['dominion'] >= 3000 and stats['leads'] >= 2000):
        raise ValueError(f'Incomplete Chicagoland source coverage: {stats}')
    ids = [r['id'] for r in lines(out / 'iema.jsonl')]
    if len(set(ids)) != len(ids) or len(ids) != stats['iema']:
        raise ValueError('IEMA profile coverage mismatch')
    for filename in ('cook_geocodes.json', 'national_geocodes.json', 'census_geocodes.json',
                     'sites.jsonl', 'sites-more.jsonl'):
        if not (out / filename).is_file():
            raise ValueError('Required input missing: ' + filename)
    return stats


def summary(rows, zips):
    counts = Counter(r['grade'] for r in rows)
    keys = {z['zip'] if isinstance(z, dict) else z for z in zips}
    return dict(total=len(rows), direct=counts['direct'], reviewed=counts['reviewed'],
                supported=counts['supported'], mapped=sum(bool(r['geo']) for r in rows),
                withPhone=sum(bool(r['phone']) for r in rows), withWebsite=sum(bool(r['website']) for r in rows),
                watched=len(keys - NEARBY.keys()), nearby=len(keys & NEARBY.keys()),
                represented=len({r['zip'] for r in rows}))


def compact_review(res):
    """Show research gaps as leads, never new pins. Do not expose raw residential/contact evidence."""
    rows = []
    res.research.clear()
    for item in res.queue.values():
        if item['reason'] not in OPEN_REASONS or item['zip'] not in res.zips:
            continue
        task = research.packet(res, item)
        res.research.append(task)
        public = {k: task[k] for k in ('id', 'source', 'zip', 'reason', 'bucket', 'signals')}
        if item['source'] == 'iema':
            public.update(name=item['name'], address=item['address'])
        # Legacy names can be generated placeholders. Keep those and raw commercial
        # leads in the private research packet, including for unresolved addresses.
        if item.get('match'):
            public['match'] = item['match']
        rows.append(public)
    return sorted(rows, key=lambda r: (research.BUCKETS.index(r['bucket']), -len(r['signals']), r['zip'], r['id']))


def check_office_links(rows):
    """Block reintroduction through existing manual citations as well as automatic resources."""
    for row in rows:
        profile = row.get('profile', {})
        urls = (row.get('website'), *row.get('links', []), profile.get('roster', {}).get('link'),
                *profile.get('resources', {}).get('links', {}).values(),
                *(item.get('link') for item in profile.get('notes', [])))
        if any(withheld(url) for url in urls):
            raise ValueError('Replace withheld office link before publication for ' + row['id'])


def build_bundle(res, rows, checks, source_stats, *, write=False, observations=None):
    e = res.e
    hosts = profiles.web_sources(e)
    rows = notices.withhold(res, rows, hosts)
    review = compact_review(res)
    facilities = Counter(r['zip'] for r in e.inputs['iema'])
    open_leads = Counter(r['zip'] for r in review)
    postal_codes = postal.annotations(e.out)
    coverage = [dict(zip=z, city=postal.CITIES.get(z, city_name(city)), postal=postal_codes.get(z),
                     facilities=facilities[z], leads=open_leads[z], nearby=z in NEARBY)
                for z, city in sorted(res.zips.items())]
    for row in rows:
        # Link only individual dentist NPIs with this exact phone, address and compatible suite.
        records = e.tied('nppes', site(row), phone(row['phone']))
        clinicians = sorted({r['npi'] for r in records if not r['org'] and r['primary_taxonomy'].startswith('1223')
                             and r['npi'] not in e.suppressed})
        if clinicians:
            row['clinicians'] = clinicians
    catalog = profiles.enrich(e, rows, write=write, observations=observations, hosts=hosts)
    market = summary([r for r in rows if r['zip'] not in NEARBY], [z for z in coverage if not z['nearby']])
    return dict(schema=SCHEMA, asOf=e.as_of.isoformat(), checks=checks, summary=summary(rows, coverage), market=market,
                sources=source_stats, offices=rows, zips=coverage, review=review,
                plans=catalog, previousRemoved=len(e.inputs['removed']))


def validate(bundle, publish=False):
    """Fail closed on partial runs, invalid contact evidence and stale or inconsistent bundles."""
    if bundle['schema'] != SCHEMA:
        raise ValueError('Unknown office directory schema')
    zips = {z['zip'] for z in bundle['zips']}
    if len(zips) != len(bundle['zips']) or not all(re.fullmatch(r'6\d{4}', z) for z in zips):
        raise ValueError('Invalid ZIP scope')
    rows = bundle['offices']
    if not rows or summary(rows, zips) != bundle['summary']:
        raise ValueError('Incorrect directory summary')
    market = summary([r for r in rows if r['zip'] not in NEARBY], zips - NEARBY.keys())
    if market != bundle['market'] or any(bool(z.get('nearby')) != (z['zip'] in NEARBY) for z in bundle['zips']):
        raise ValueError('Incorrect watched market or nearby ZIP classification')
    if publish:
        check_office_links(rows)
        if not current(bundle['asOf'], dt.datetime.now(dt.timezone.utc).date(), 7):
            raise ValueError('Stale release')
        if not (market['watched'] == MARKET_SIZE and NEARBY.keys() <= zips and market['total'] >= 1800
                and market['represented'] >= 200 and market['mapped'] >= .85 * market['total']):
            raise ValueError('Partial release: check address, contact and source coverage')
        if not all(bundle['sources'].get(name, 0) for name in REQUIRED):
            raise ValueError('Missing source family')
    ids, refs, house_contact = set(), set(), set()
    zip_contact = defaultdict(list)
    buildings = defaultdict(list)
    indexed = {row['id']: row for row in rows}
    as_of = dt.date.fromisoformat(bundle['asOf'])
    catalog = bundle.get('plans', {})
    profiles.check_catalog(catalog, as_of)
    for row in rows:
        key, n, a = row['id'], phone(row['phone']), site(row)
        if key in ids or not re.fullmatch('[a-zA-Z0-9-]{3,100}', key):
            raise ValueError('Duplicate or invalid office id ' + key)
        ids.add(key)
        ref = row.get('legacy')
        if ref:
            if ref in refs:
                raise ValueError('Reused legacy link ' + ref)
            refs.add(ref)
        if (not row['name'] or not row.get('city') or '/' in row['city']
                or not n or not a.valid or a.conflict or a.zip not in zips):
            raise ValueError('Missing identity/address/phone for ' + key)
        if row.get('shared_booking') and (row['rule'] != 'manual' or row.get('website') not in row.get('links', [])):
            raise ValueError('Unverified shared booking desk ' + key)
        check_neighbors(row)
        for other in row.get('independent_neighbors', ()):
            if other not in indexed or not independent_neighbors(row, indexed[other]):
                raise ValueError(f'Unverified shared building for {key} and {other}')
        if 'suite_booking' in row and not any(site(indexed[k]) == a for k in row['independent_neighbors']):
            raise ValueError('Missing same-suite peer for ' + key)
        if (a.house, n) in house_contact or any(not separate_booking_pages(row, prior)
                                               for prior in zip_contact[a.zip, n]):
            raise ValueError('Potential duplicate contact ' + key)
        house_contact.add((a.house, n))
        zip_contact[a.zip, n].append(row)
        block = buildings[a.zip, a.house]
        if any(same_building(a, b, matched_phone=True) and (not a.unit or not b.unit or a.unit == b.unit)
               and not independent_neighbors(row, prior) for b, prior in block):
            raise ValueError('Unresolved building collision ' + key)
        block.append((a, row))
        if row.get('website') and (not public_url(row['website']) or not normalize(row['website'])):
            raise ValueError('Invalid office URL ' + key)
        if not all(public_url(url) for url in row.get('links', [])):
            raise ValueError('Invalid evidence URL ' + key)
        if row.get('facility') and not re.fullmatch(r'[0-9]+', row['facility']):
            raise ValueError('Invalid facility ' + key)
        if row.get('npi') and not re.fullmatch(r'[0-9]{10}', row['npi']):
            raise ValueError('Invalid NPI ' + key)
        sources = row['sources']
        profiles.validate(row, catalog, as_of)
        if {'legacyDetail', 'tier', 'established', 'network', 'ownership_tier', 'year_established',
                'network_id', 'web_check'} & row.keys():
            raise ValueError('Unverified legacy data ' + key)
        if row['rule'] in {'prior_check', 'prior_web', 'pilot'}:
            if ('site' not in sources and (row.get('website') or
                    len({'iema', 'nppes', 'dominion', 'bcbsil'} & sources.keys()) < 2)):
                raise ValueError('Uncorroborated legacy contact ' + key)
            if row.get('links') or row.get('note'):
                raise ValueError('Unverified legacy narrative ' + key)
        if row['grade'] not in GRADES or not sources or not all(current(d, as_of) for d in sources.values()):
            raise ValueError('Missing or stale evidence ' + key)
        if row['grade'] == 'direct' and (not row['website'] or not ('site' in sources or row['rule'] == 'manual')):
            raise ValueError('No direct site ' + key)
        if row['grade'] == 'reviewed' and 'review' not in sources:
            raise ValueError('Missing review ' + key)
        if row['grade'] == 'supported' and (len(sources) < 2 or not {'nppes', 'bcbsil', 'dominion'} & set(sources)):
            raise ValueError('Corroboration missing ' + key)
        g = row['geo']
        if g and (not in_region(g['lat'], g['lon']) or g['source'] not in GEO_SOURCES):
            raise ValueError('Bad location ' + key)
    if any(r['id'] in ids or r['zip'] not in zips or (r.get('match') and r['match'] not in ids)
           for r in bundle['review']):
        raise ValueError('Inconsistent review crosswalk')
    if sum(z['leads'] for z in bundle['zips']) != len(bundle['review']):
        raise ValueError('Review counts do not reconcile')


def safe_cell(value):
    value = '' if value is None else str(value)
    return "'" + value if re.match(r'^\s*[=+@-]', value) or value.startswith(('\t', '\r', '\n')) else value


def report(path, items, fields):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(fields)
        for r in items:
            w.writerow([safe_cell(r.get(k)) for k in fields])


def reports(out, bundle, res):
    dump(out / 'edition.json', bundle)
    research.write(out, res.research)
    quality.write(out, res.e, bundle['offices'])
    discovery.write(out, res)
    dump(out / 'crosswalk.json', res.audit)
    dump(out / 'geocode_conflicts.json', res.geo_warnings)
    checks = []
    for r in bundle['offices']:
        proof = res.e.proof(site(r), phone(r['phone']))
        if proof['check_providers'] and not (proof['specific'] or proof['gp_ids']):
            checks.append(r)
    report(out / 'provider_review.csv', checks, ['id', 'name', 'address', 'zip', 'phone', 'website', 'grade'])
    report(out / 'offices.csv', (dict(r, sources=' + '.join(r['sources']), **(r.get('geo') or {}))
           for r in bundle['offices']), ['id', 'name', 'address', 'city', 'zip', 'phone', 'website',
                                        'grade', 'sources', 'rule', 'lat', 'lon', 'source'])
    report(out / 'review.csv', sorted(res.queue.values(), key=lambda r: (
        r['reason'] not in ('possible_move', 'prior_removal', 'stale_listing', 'suite_occupied'),
        r['zip'], r['id'])), ['id', 'source', 'reason', 'name', 'address', 'zip', 'phone', 'url', 'match'])
    groups = defaultdict(list)
    for r in bundle['offices']:
        groups[r['zip']].append(r)
    report(out / 'coverage.csv', [dict(summary(groups[z['zip']], [z]), **z) for z in bundle['zips']],
           ['zip', 'city', 'nearby', 'total', 'direct', 'reviewed', 'supported', 'mapped', 'withPhone', 'withWebsite',
            'leads', 'facilities', 'postal'])
    print(json.dumps({'watched': bundle['market'], 'includingNearby': bundle['summary']}, indent=2))


def build(out, as_of, *, reviews=None, observations=None, write=True):
    stats = integrity(out, as_of)
    e = Evidence(out, as_of)
    res = Resolver(e, load(out / 'zips.json'))
    rows = res.run(reviews) if reviews is not None else res.run()
    bundle = build_bundle(res, rows, load(out / 'checks.json'), stats, observations=observations, write=write)
    validate(bundle)
    if write:
        reports(out, bundle, res)
    return bundle
