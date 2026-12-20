"""Open-data discovery. Query only Chicagoland, then keep watched ZIPs and business contact clues."""
from __future__ import annotations

import csv
import re
from collections import defaultdict

import requests

from .geo import in_region, meters
from .identity import phone, parse, site
from .sources import digest, dump, emit, lines, load, now

CATALOG = 'https://stac.overturemaps.org/catalog.json'
DENTAL = {'dental_clinic', 'general_dentistry', 'cosmetic_dentistry'}
BBOX = 'bbox.xmin between -88.85 and -87.4 and bbox.ymin between 41.1 and 42.6'


def release():
    response = requests.get(CATALOG, timeout=30)
    response.raise_for_status()
    return max(token for link in response.json()['links'] if link['rel'] == 'child'
               for token in re.findall(r'/(\d{4}-\d\d-\d\d\.\d+)/catalog.json$', link['href']))


def extract(out, version, kind, rows=()):
    import duckdb

    if not re.fullmatch(r'\d{4}-\d\d-\d\d\.\d+', version):
        raise ValueError('Invalid release')
    if kind not in {'places', 'addresses'}:
        raise ValueError('Invalid theme')
    name = 'place' if kind == 'places' else 'address'
    path = f's3://overturemaps-us-west-2/release/{version}/theme={kind}/type={name}/*'
    with duckdb.connect() as conn:
        conn.execute("INSTALL httpfs; LOAD httpfs; SET threads=4; SET memory_limit='1000MB'; "
                     "SET s3_region='us-west-2'; SET preserve_insertion_order=false")
        if kind == 'places':
            query = f"""select id, names.primary as name, addresses, phones, websites, operating_status, confidence,
                    taxonomy.primary as category, basic_category, bbox.xmin as lon, bbox.ymin as lat, sources
                    from read_parquet('{path}') where {BBOX}
                    and regexp_matches(lower(concat(taxonomy.primary, ' ',basic_category,' ',names.primary)),
                    'dent(al|ist|istry)|odont|oral.surg|oral.health|\\b(dds|dmd)\\b|smiles')
                    and addresses[1].country='US'"""
            dest = out / 'places.jsonl'
        else:
            with (out / 'addr_targets.csv').open('w') as f:
                writer = csv.writer(f)
                writer.writerow(['zip', 'number'])
                writer.writerows(sorted(set((a.zip, a.house) for r in rows if (a := site(r)).valid)))
            conn.execute('create temp table targets as select * from read_csv(?, all_varchar=true)',
                         [str(out / 'addr_targets.csv')])
            query = f"""select postcode as zip, b.number, street, unit, bbox.xmin as lon, bbox.ymin as lat,
                    sources[1].dataset as source,sources[1].license as license
                    from read_parquet('{path}') a join targets b on a.postcode=b.zip and (case when a.number like '% %' and
                    regexp_matches(a.number,'^[0-9]{{1,2}}[nsewNSEW] [0-9]{{3,4}}$') then replace(upper(a.number),' ','')
                    else a.number end)=b.number
                    where {BBOX} and country='US'"""
            dest = out / 'om_geo.jsonl'
        tmp = dest.with_suffix('.partial')
        conn.execute(f'copy ({query}) to ? (format json)', [str(tmp)])
        tmp.replace(dest)


def prepare_places(out, zips, version):
    target = out / 'leads.jsonl'
    indexed = {}
    for row in lines(out / 'places.jsonl'):
        a = row['addresses'][0]
        z = (a.get('postcode') or '')[:5]
        if z not in zips or a.get('region') not in ('US-IL', 'IL') or not a.get('freeform'):
            continue
        if row['category'] not in DENTAL or not row.get('name'):
            continue
        numbers = {phone(p) for p in row['phones'] or [] if phone(p)}
        # No inference of a phone/branch pairing for a multi-phone or multi-address record.
        number = next(iter(numbers)) if len(numbers) == 1 and len(row['addresses']) == 1 else ''
        rec = dict(id=row['id'], zip=z, address=a['freeform'], city=a['locality'] or zips[z], phone=number,
                   status=row['operating_status'], category=row['category'], confidence=row['confidence'],
                   name=row['name'], websites=row['websites'] or [], lat=row['lat'], lon=row['lon'])
        if site(rec).valid:
            indexed[row['id']] = rec
    with target.open('w') as f:
        for k in sorted(indexed):
            emit(f, indexed[k])
    dump(out / 'leads.meta.json', dict(source='https://docs.overturemaps.org/guides/places/', release=version,
                                       completed=now(), rows=len(indexed), sha256=digest(target)))
    print(f'Overture: {len(indexed)} dental discovery listings; never sufficient for publication')
    return list(indexed.values())


def national_points(out, rows, version):
    targets = {site(r).building for r in rows}
    points = defaultdict(set)
    for r in lines(out / 'om_geo.jsonl'):
        if r['source'] != 'National Address Database' or r['license'] != 'LicenseRef-Public-Domain-US':
            continue
        if not r['number'] or not r['street'] or not in_region(r['lat'], r['lon']):
            continue
        key = parse(r['zip'], r['number'] + ' ' + r['street']).building
        if key in targets:
            points[key].add((round(r['lat'], 6), round(r['lon'], 6)))
    positions = {}
    for key, coords in sorted(points.items()):
        y, x = sorted(coords)[0]
        pt = dict(lat=y, lon=x, source='national_address')
        if all(meters(pt, dict(lat=lat, lon=lon)) < 35 for lat, lon in coords):
            positions[key] = pt
    dump(out / 'national_geocodes.json', positions)
    dump(out / 'national.meta.json', dict(source='https://docs.overturemaps.org/guides/addresses/',
                                         release=version, completed=now(), matches=len(positions)))
    print(f'National Address Database: {len(positions)} buildings')
    return positions
