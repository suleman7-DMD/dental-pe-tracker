"""Street-level geocoding. No ZIP centroids, fabricated jitter, or coordinates after address changes."""
from __future__ import annotations

import csv
import datetime as dt
import io
import math
import re
from urllib.parse import urlsplit

import requests

from .identity import parse, same_building, site, unit_text
from .sources import dump, load, now

CENSUS = 'https://geocoding.geo.census.gov/geocoder/locations/addressbatch'

# Address point providers sometimes file a shopping center against another postal
# boundary. These keys only drive a fallback map lookup, never an identity match
# or a change to the practice's advertised address. Each is specific to a house.
# A missing match, new location or changed street leaves the office unpinned.
MAP_VARIANTS = {
    '60025|3633|w lake ave': ('60026', '3633 W Lake Ave', 'Glenview'),
    '60108|201|e army trl rd': ('60139', '201 E Army Trail Rd', 'Glendale Heights'),
    '60137|279|roosevelt rd': ('60189', '279 Roosevelt Rd', 'Wheaton'),
    '60187|416|e roosevelt rd': ('60189', '416 E Roosevelt Rd', 'Wheaton'),
    # USPS reassigned Crestwood to 60418. Census files this specific block
    # without the S that the practice and village use on their websites.
    '60418|13442|s cicero ave': ('60418', '13442 Cicero Ave', 'Crestwood'),
    '60445|13442|s cicero ave': ('60418', '13442 Cicero Ave', 'Crestwood'),
    '60445|4753|w 138th st': ('60418', '4753 138th St', 'Crestwood'),
    '60445|4839|cal sag rd': ('60418', '4839 Cal Sag Rd', 'Crestwood'),
    '60447|2003|ridge rd': ('60447', '2003 N Ridge Rd', 'Minooka'),
    '60542|483|s randall rd': ('60542', '483 Randall Crossing Ln', 'North Aurora'),
    '60565|931|w 75th st': ('60540', '931 W 75th St', 'Naperville'),
    '60586|23909|w renwick rd': ('60544', '23909 W Renwick Rd', 'Plainfield'),
}

UNIT_VARIANTS = {
    # The plaza at 33 W Higgins uses building 4000 for storefront 4080.
    '60010|33|w higgins rd|4080': '4000',
    '60403|1701|n larkin ave|504A': '504',
}

POINT_AUTHORITIES = {
    'national_address': {'docs.overturemaps.org': '/guides/addresses/'},
    'county_point': {'services1.arcgis.com': '/oRKmdBXD6EbdmVgJ/ArcGIS/rest/services/KaneCo_IL_AddressPoints/',
                     'services3.arcgis.com': '/HESxeTbDliKKvec2/arcgis/rest/services/LakeCounty_AddressPoints/',
                     'maps.co.kendall.il.us': '/server/rest/services/Hosted/Address_Points/FeatureServer/',
                     'gis.dupageco.org': '/arcgis/rest/services/DuPage_County_IL/AddressPointsUnderDevelopment/MapServer/',
                     'gis.cookcountyil.gov': '/traditional/rest/services/addressZipCode/MapServer/'},
    'city_estimate': {'data.cityofchicago.org': '/Community-Economic-Development/Business-Licenses-Current-Active/'},
    'building_estimate': {'services2.arcgis.com': '/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/'},
    'parcel_estimate': {'gis.dupageco.org': '/arcgis/rest/services/DuPage_County_IL/ParcelsWithRealEstateCC/',
                        'datacatalog.cookcountyil.gov': '/Property-Taxation/Assessor-Parcel-Universe-Current-/'},
}


def reviewed_points(path, as_of):
    """Key a reviewed county or city point to its exact address, including suite."""
    points = {}
    for r in load(path):
        a = site(r)
        key = a.building, a.unit, r.get('office')
        url = urlsplit(r['url'])
        authority = POINT_AUTHORITIES.get(r['source'], {}).get(url.netloc)
        age = (as_of - dt.date.fromisoformat(r['date'])).days
        if (url.scheme != 'https' or not authority or not url.path.startswith(authority)
                or not a.valid or a.conflict or not r.get('note') or age < 0
                or not in_region(r['lat'], r['lon']) or key in points
                or (r['source'] == 'building_estimate' and not r.get('office'))):
            raise ValueError('Invalid or duplicate map review: ' + a.building)
        if age <= 365:
            points[key] = {k: r[k] for k in ('lat', 'lon', 'source')}
    return points


def address_variants(rows):
    keys = {site(row).building for row in rows}
    return [dict(zip=z, address=s, city=c) for k, (z, s, c) in MAP_VARIANTS.items() if k in keys]


def variant_address(a):
    if a.building not in MAP_VARIANTS:
        return None
    z, street, _ = MAP_VARIANTS[a.building]
    other = parse(z, street)
    return other if a.house == other.house else None


def in_region(lat, lon):
    return 41.0 < lat < 42.6 and -88.9 < lon < -87.4


def meters(a, b):
    return math.hypot((a['lat'] - b['lat']) * 111200, (a['lon'] - b['lon']) * 82700)


def census_match(expected, row):
    if len(row) < 6 or row[2] != 'Match':
        return None
    parts = [p.strip() for p in row[4].split(',')]
    if len(parts) < 4 or parts[-2] != 'IL' or parts[-1][:5] != expected.zip:
        return None
    actual = parse(parts[-1][:5], parts[0])
    if not same_building(expected, actual, matched_phone=True):
        return None
    # An inferred direction or street suffix is usable only with independent
    # location support during resolution.
    approximate = not same_building(expected, actual)
    try:
        lon, lat = (float(v) for v in row[5].split(','))
    except ValueError:
        return None
    if not in_region(lat, lon):
        return None
    return dict(source='census_range', lat=round(lat, 6), lon=round(lon, 6), match=row[3].lower(),
                approximate=approximate)


def geocode(out, rows, batch_size=800):
    path = out / 'census_geocodes.json'
    cache = load(path) if path.exists() else {}
    unique = {}
    for r in rows:
        address = site(r)
        if address.valid and address.building not in cache:
            unique[address.building] = (address, r['city'])
    todo = sorted(unique.items())
    print(f'Geocode: {len(todo)} new buildings, {len(cache)} cached', flush=True)
    for offset in range(0, len(todo), batch_size):
        chunk = todo[offset:offset + batch_size]
        f = io.StringIO()
        csv.writer(f, lineterminator='\n').writerows(
            [i, address.display.split(',')[0], city, 'IL', address.zip] for i, (_, (address, city)) in enumerate(chunk))
        resp = requests.post(CENSUS, files={'addressFile': ('batch.csv', f.getvalue(), 'text/csv')},
                             data={'benchmark': 'Public_AR_Current'}, timeout=(15, 600))
        resp.raise_for_status()
        result = list(csv.reader(io.StringIO(resp.content.decode('utf-8-sig'))))
        if len(result) != len(chunk) or {r[0] for r in result if r} != {str(i) for i in range(len(chunk))}:
            raise ValueError('Incomplete Census batch')
        for row in result:
            key, (address, _) = chunk[int(row[0])]
            cache[key] = census_match(address, row)
        dump(path, cache)
        print(f'{len(cache)} buildings, {sum(bool(g) for g in cache.values())} strict matches', flush=True)
    dump(out / 'census.meta.json', dict(source=CENSUS, completed=now(), attempts=len(cache),
                                        matches=sum(bool(g) for g in cache.values())))
    return cache



COOK = 'https://hub.arcgis.com/api/download/v1/items/5ec856ded93e4f85b3f6e1bc027a2472/csv?layers=0'


def county_points(out, rows):
    """Exact physical address lookup against Cook County GIS. Discard spread-out duplicates."""
    import gzip
    from collections import defaultdict

    raw = out / 'cook.csv.gz'
    if not raw.exists():
        with requests.get(COOK, timeout=(20, 180), stream=True, headers={'Accept-Encoding': 'gzip'}) as r:
            r.raise_for_status()
            with raw.with_suffix('.partial').open('wb') as f:
                for chunk in r.raw.stream(1024 * 1024, decode_content=False):
                    f.write(chunk)
        raw.with_suffix('.partial').replace(raw)
    targets = defaultdict(set)
    for r in rows:
        addr = site(r)
        if addr.valid:
            targets[addr.zip, addr.house].add(addr.building)
    matches = defaultdict(set)
    with raw.open('rb') as f:
        opener = gzip.open if f.read(2) == b'\x1f\x8b' else open
    with opener(raw, 'rt', encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f)
        head = next(reader)
        zi, hi, si, yi, xi = [head.index(c) for c in ('Post_Code', 'ADDRNOCOM', 'STNAMECOM', 'Lat', 'Long')]
        for r in reader:
            if not r or (r[zi], r[hi]) not in targets:
                continue
            a = parse(r[zi], f'{r[hi]} {r[si]}')
            if a.building not in targets[r[zi], r[hi]]:
                continue
            try:
                lat, lon = float(r[yi]), float(r[xi])
            except ValueError:
                continue
            if in_region(lat, lon):
                matches[a.building].add((round(lat, 6), round(lon, 6)))
    points = {}
    for key, coords in sorted(matches.items()):
        lat, lon = sorted(coords)[0]
        point = dict(source='cook_county', lat=lat, lon=lon)
        if all(meters(point, dict(lat=y, lon=x)) < 35 for y, x in coords):
            points[key] = point
    dump(out / 'cook_geocodes.json', points)
    dump(out / 'cook.meta.json', dict(source=COOK, completed=now(), attempted=sum(map(len, targets.values())),
                                     matches=len(points), ambiguous=len(matches) - len(points)))
    print(f'Cook County GIS: {len(points)} matches, {len(matches) - len(points)} ambiguous')
    return points



def address_unit(raw):
    """Normalize an address point's unit label without interpreting floors as suites."""
    value = unit_text(raw).upper()
    value = re.sub(r'^(?:SUITE|STE|UNIT)\.?\s+', '', value)
    value = re.sub(r'^#\s*', '', value)
    return value if re.fullmatch(r'[A-Z0-9][A-Z0-9-]{0,11}', value) else ''


def national_variants(out, rows):
    """Only allow a missing directional/suffix when one address point survives for that number and ZIP."""
    from collections import defaultdict
    from .sources import lines

    targets = defaultdict(dict)
    for r in rows:
        a = site(r)
        if a.valid:
            targets[a.zip, a.house][a.street] = a
    choices = defaultdict(list)
    units = defaultdict(list)
    for r in lines(out / 'om_geo.jsonl'):
        if r['source'] != 'National Address Database' or r['license'] != 'LicenseRef-Public-Domain-US':
            continue
        if not r['number'] or not r['street'] or not in_region(r['lat'], r['lon']):
            continue
        key = (r['zip'], r['number'])
        if key not in targets:
            continue
        other = parse(r['zip'], f"{r['number']} {r['street']}")
        for target in targets[key].values():
            if same_building(target, other, matched_phone=True):
                point = dict(source='national_variant', lat=round(r['lat'], 6), lon=round(r['lon'], 6))
                choices[target.building].append(point)
                if unit := address_unit(r.get('unit')):
                    units[target.building + '|' + unit].append(point)
    variants, clusters = {}, {}
    for key, pts in sorted(choices.items()):
        unique = sorted(set((p['lat'], p['lon']) for p in pts))
        points = [dict(lat=y, lon=x, source='national_variant') for y, x in unique]
        if len(points) > 150:
            continue
        chosen = representative(points)
        if chosen:
            variants[key] = chosen
        else:
            clusters[key] = points
    dump(out / 'address_clusters.json', clusters)
    # A suite can resolve a multi-building retail campus. Never use its position
    # for an office in a different suite, even if the street number is identical.
    unit_points = {}
    for key, pts in units.items():
        if key.rsplit('|', 1)[0] in clusters and len(pts) <= 100 and (position := representative(pts, 35)):
            unit_points[key] = dict(position, source='national_unit')
    dump(out / 'unit_geocodes.json', unit_points)
    exact = out / 'national_geocodes.json'
    if exact.exists():
        for key in load(exact):
            variants.pop(key, None)
    dump(out / 'aliases_geocodes.json', variants)
    print(f'National address variants: {len(variants)} unique alternate points')
    return variants


def representative(points, spread=70):
    """Pick an observed address point near the middle of a small cluster. Never invent a center."""
    if not points or any(meters(a, b) >= spread for a in points for b in points):
        return None
    return min(points, key=lambda a: (sum(meters(a, b) for b in points), a['lat'], a['lon']))


def business_anchors(evidence, addr, number):
    """Only corroborate address records with a physical business listing for this phone and street."""
    return [r for r in evidence.tied('leads', addr, number)
            if r['status'] in ('open', None) and (r.get('confidence') or 0) >= .75
            and in_region(r['lat'], r['lon'])]


def corroborated_pins(evidence):
    """Resolve fallback pins. Never publish a licensed contact file's coordinate."""
    from collections import defaultdict
    from .identity import phone

    proposals = defaultdict(list)
    for lead in evidence.inputs['leads']:
        a, n = site(lead), phone(lead['phone'])
        if not (a.valid and n and lead['status'] == 'open' and (lead['confidence'] or 0) >= .8
                and in_region(lead['lat'], lead['lon'])):
            continue
        for r in evidence.tied('axle', a, n):
            try:
                anchor = dict(lat=float(r['latitude']), lon=float(r['longitude']))
            except (ValueError, TypeError):
                continue
            if in_region(anchor['lat'], anchor['lon']) and 2 < meters(anchor, lead) < 80:
                for key in {a.building, site(r).building}:
                    proposals[key].append(lead)

    # A multi-suite building can also be located by three separately registered
    # offices with distinct phone numbers, corroborated by three open listings.
    groups = defaultdict(dict)
    for r in evidence.inputs['iema']:
        a, n = site(r), phone(r['phone'])
        if not (a.valid and n and a.unit and not a.conflict):
            continue
        pts = [p for p in business_anchors(evidence, a, n) if p['status'] == 'open'
               and p['confidence'] >= .9 and site(p).unit == a.unit]
        if pt := representative(pts, 45):
            groups[a.building][n] = (a.unit, pt)
    for key, offices in groups.items():
        if len({unit for unit, _ in offices.values()}) >= 3:
            center = representative([pt for _, pt in offices.values()], 45)
            if center:
                proposals[key].append(center)

    results = {}
    for key, pts in sorted(proposals.items()):
        if point := representative(pts):
            results[key] = dict(source='business_estimate', lat=round(point['lat'], 5), lon=round(point['lon'], 5))
    return results
