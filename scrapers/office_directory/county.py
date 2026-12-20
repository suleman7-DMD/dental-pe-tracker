"""Use county records for map placement only. They establish no facts about office identity."""
from __future__ import annotations

from collections import defaultdict
import csv
import hashlib
from itertools import islice
import re
import time
import zipfile

import requests

from .geo import address_unit, in_region, representative
from .identity import parse, same_building, site
from .sources import UA, digest, dump, load, now

HUB = 'https://hub.arcgis.com/api/download/v1/items/{}/csv?layers=0'
SOURCES = {
    'kane': HUB.format('b0d7f16d88ca48d7ad1a60a4318812dc'),
    'lake': HUB.format('197569f8fb9840abbde4b838decb8c8d'),
    'will': 'https://webapp.willcountyillinois.com/WebsiteDataStore/WillCounty_Address_Points.zip',
    'dupage': 'https://gis.dupageco.org/arcgis/rest/services/DuPage_County_IL/AddressPointsUnderDevelopment/MapServer/0/query',
}


def download(out, name):
    path = out / (name + ('.zip' if name == 'will' else '.csv'))
    if path.is_file():
        return path
    with requests.Session() as session:
        session.headers['User-Agent'] = UA
        for wait in [0, 10, 20, 30, 60, 60]:
            if wait:
                time.sleep(wait)
            with session.get(SOURCES[name], timeout=(15, 150), stream=True) as response:
                response.raise_for_status()
                # ArcGIS Hub first returns a job status while preparing the requested CSV.
                if response.status_code == 202 or 'json' in response.headers.get('Content-Type', ''):
                    if response.json().get('status') in ('Pending', 'InProgress', 'Processing'):
                        continue
                    raise ValueError(f'{name} address export unavailable')
                tmp = path.with_suffix('.partial')
                with tmp.open('wb') as f:
                    for piece in response.iter_content(1024 * 1024):
                        f.write(piece)
                if tmp.stat().st_size < 1_000_000 or (name == 'will' and not zipfile.is_zipfile(tmp)):
                    raise ValueError(f'Incomplete {name} address export')
                tmp.replace(path)
                return path
    raise ValueError(f'{name} address export not ready')


def joined(*parts):
    return ' '.join(str(v).strip() for v in parts if v).strip()


def dupage_batch(session, directory, where):
    """Fetch address fields for public ZIP and street numbers. Cache completed pages privately."""
    for offset in range(0, 100000, 1000):
        fields = 'STREET_NUM,STREET_PREFIX_DIR,STREET_NAME,STREET_TYPE,STREET_SUFFIX_DIR,APARTMENT_NUM,ZIPCODE'
        params = dict(where=where, f='json', returnGeometry='true', outSR='4326', outFields=fields,
                      orderByFields='OBJECTID', resultOffset=offset, resultRecordCount=1000)
        key = hashlib.sha256(str(params).encode()).hexdigest()
        path = directory / (key + '.json')
        if path.exists():
            page = load(path)
        else:
            response = session.get(SOURCES['dupage'], params=params, timeout=(10, 60))
            response.raise_for_status()
            page = response.json()
            if 'features' not in page:
                raise ValueError('DuPage address query failed')
            dump(path, page)
        for item in page['features']:
            r = item['attributes']
            g = item.get('geometry') or {}
            if 'x' in g and 'y' in g:
                yield (r['ZIPCODE'], joined(r['STREET_NUM'], r['STREET_PREFIX_DIR'], r['STREET_NAME'],
                                           r['STREET_TYPE'], r['STREET_SUFFIX_DIR']),
                       r['APARTMENT_NUM'], g['y'], g['x'])
        if not page.get('exceededTransferLimit'):
            return
    raise ValueError('DuPage address query exceeded maximum page count')


def dupage(out, targets):
    directory = out / 'dupage-pages'
    directory.mkdir(exist_ok=True)
    with requests.Session() as session:
        session.headers['User-Agent'] = UA
        path = directory / 'zip-codes.json'
        if not path.is_file():
            reply = session.get(SOURCES['dupage'], params=dict(
                f='json', where="STATE='IL'", returnGeometry='false', returnDistinctValues='true',
                outFields='ZIPCODE'), timeout=(10, 60))
            reply.raise_for_status()
            features = reply.json().get('features')
            if not features:
                raise ValueError('DuPage ZIP query failed')
            dump(path, sorted({t['attributes']['ZIPCODE'] for t in features if t['attributes']['ZIPCODE']}))
        codes = set(load(path))
        # Only ZIPs and street numbers. Names, units and phone numbers stay local.
        groups = defaultdict(set)
        for z, n in targets:
            if z in codes and re.fullmatch(r'6[0-9]{4}', z) and re.fullmatch(r'[0-9A-Z]{1,12}', n):
                groups[z].add(n)
        clauses = []
        for z, numbers in sorted(groups.items()):
            houses = iter(sorted(numbers))
            while values := list(islice(houses, 50)):
                quoted = ','.join("'" + n + "'" for n in values)
                clauses.append(f"(ZIPCODE='{z}' AND STREET_NUM IN ({quoted}))")
        batch = []
        for clause in clauses:
            if batch and len(' OR '.join(batch + [clause])) > 600:
                yield from dupage_batch(session, directory, ' OR '.join(batch))
                batch = []
            batch.append(clause)
        if batch:
            yield from dupage_batch(session, directory, ' OR '.join(batch))


def will(path, targets):
    import shapefile
    columns = ('HOUSENUMBE', 'ADDR_FRACT', 'PREFIXDIRE', 'STREETNAME', 'SUFFIXTYPE', 'SUFFIXDIRE', 'ADDR_OTHER',
               'STATE', 'ACT_INACT', 'ZIP_CODE', 'LATITUDE', 'LONGITUDE')
    with shapefile.Reader(str(path)) as reader:
        for r in reader.iterRecords(fields=list(columns)):
            if ((r['ZIP_CODE'], r['HOUSENUMBE']) not in targets or r['ADDR_FRACT']
                    or r['STATE'] != 'IL' or r['ACT_INACT'] != 'TRUE'):
                continue
            street = joined(r['HOUSENUMBE'], r['PREFIXDIRE'], r['STREETNAME'], r['SUFFIXTYPE'], r['SUFFIXDIRE'])
            yield r['ZIP_CODE'], street, r['ADDR_OTHER'], r['LATITUDE'], r['LONGITUDE']


def northern(path, targets, name):
    lake = name == 'lake'
    with path.open('rt', encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f)
        cols = next(reader)
        z = cols.index('Postal Code' if lake else 'Zip5')
        h = cols.index('Address Number' if lake else 'Address')
        for values in reader:
            if not values or (values[z], values[h]) not in targets:
                continue
            r = dict(zip(cols, values, strict=True))
            if lake:
                if (r['STATUS'] != 'Current' or r['Placement Method'] != 'Structure'
                        or r['Address Number Prefix'] or r['Address Number Suffix'] or not r['Legacy Street Name']):
                    continue
                street = joined(r['Address Number'], r['Legacy Street Name Pre Directional'], r['Legacy Street Name'],
                                r['Legacy Street Name Type'], r['Legacy Street Post Directional'])
                unit = r['Unit']
            else:
                if (r['LifeCycle'] != 'Active' or r['AddrClass'] != 'Primary' or r['CompleteStatus'] != 'Y'
                        or r['AddressSuffix'] or r['OffStatus'] == 'Unofficial' or r['RestrictedAccess'] != 'N'
                        or not r['StName']):
                    continue
                street = joined(r['Address'], r['StPrefix_abr'], r['StName'], r['StType_abr'], r['StSuffix_abr'])
                unit = r['SubID'] if r['SubType'] in ('Suite', 'Unit') and not r['SubType2'] else ''
            yield values[z], street, unit, r['Latitude'], r['Longitude']


def cached_rows(out, targets, name):
    """Cache only the street numbers in scope. Ignore previous partial downloads."""
    if name == 'dupage':
        return list(dupage(out, targets))
    path = download(out, name)
    cache = out / (name + '-filtered.json')
    key = hashlib.sha256((digest(path) + str(sorted(targets)) + ':v1').encode()).hexdigest()
    if cache.exists() and (old := load(cache))['hash'] == key:
        return old['rows']
    data = will(path, targets) if name == 'will' else northern(path, targets, name)
    rows = list(data)
    dump(cache, dict(hash=key, rows=rows))
    return rows


def index_targets(rows):
    targets = defaultdict(dict)
    for r in rows:
        a = site(r)
        if a.valid:
            targets[a.zip, a.house][a.building] = a
    return targets


def resolve_points(targets, records):
    """Require a unique tight cluster. Retain unit-level matches in multi-building centers."""
    buildings, units, variants = defaultdict(set), defaultdict(set), defaultdict(set)
    for source, records_for_source in records.items():
        for z, street, raw_unit, y, x in records_for_source:
            if not z or not street or not y or not x:
                continue
            a = parse(z, street)
            wanted = targets.get((a.zip, a.house))
            if not wanted or not a.valid or a.conflict:
                continue
            try:
                lat, lon = float(y), float(x)
            except (TypeError, ValueError):
                continue
            if not in_region(lat, lon):
                continue
            point = (round(lat, 6), round(lon, 6), source)
            unit = address_unit(raw_unit)
            for key, target in wanted.items():
                if key == a.building:
                    buildings[key].add(point)
                    if unit:
                        units[key + '|' + unit].add(point)
                elif same_building(target, a, matched_phone=True):
                    variants[key].add(point)

    def tight(cluster, spread=35):
        if len(cluster) > 150:
            return None
        return representative([dict(lat=y, lon=x, source=s) for y, x, s in sorted(cluster)], spread)

    exact = {key: p for key, pts in sorted(buildings.items()) if (p := tight(pts))}
    # A single common entrance keeps all listings selectable together. Prefer
    # exact suites for plazas and campuses that do not have a common entrance.
    unit_points = {key: p for key, pts in sorted(units.items()) if key.rsplit('|', 1)[0] not in exact
                   and (p := tight(pts))}
    inferred = {key: dict(p, source='county_variant') for key, pts in sorted(variants.items())
                if key not in buildings and (p := tight(pts))}
    return exact, unit_points, inferred


def collect(out, rows):
    targets = index_targets(rows)
    records, stats = {}, {}
    for name, url in SOURCES.items():
        try:
            values = cached_rows(out, targets, name)
        except (requests.RequestException, ValueError, zipfile.BadZipFile) as exc:
            print(f'No {name} points this run ({type(exc).__name__}). Other map sources will still be checked.')
            stats[name] = dict(source=url, unavailable=True)
            continue
        records[name + '_county'] = values
        stats[name] = dict(source=url, rows=len(values))
    # A short form such as "111 N Wabash" can be compared with a complete
    # Cook County address. Resolution still requires a second nearby point.
    cook = load(out / 'cook_geocodes.json')
    records['cook_county'] = [(z, n + ' ' + street, None, p['lat'], p['lon'])
                              for key, p in cook.items() for z, n, street in [key.split('|', 2)]]
    exact, units, variants = resolve_points(targets, records)
    exact = {k: v for k, v in exact.items() if k not in cook}
    dump(out / 'county_geocodes.json', exact)
    dump(out / 'local_unit_geocodes.json', units)
    dump(out / 'county_variant_geocodes.json', variants)
    dump(out / 'county.meta.json', dict(source=stats, completed=now(), rows=len(exact), units=len(units),
                                       variants=len(variants)))
    print(f'County GIS: {len(exact)} more buildings, {len(units)} suites, {len(variants)} possible variants')
