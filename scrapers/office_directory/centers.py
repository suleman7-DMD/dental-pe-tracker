"""Read HRSA's public Illinois service sites. Building matches are only review leads."""
from __future__ import annotations

from collections import Counter, defaultdict
import re

import requests

from . import identity, notes
from .release import report
from .sources import UA, digest, dump, load, now
from .store import encode

LAYER = ('https://gisportal.hrsa.gov/server/rest/services/HealthCareFacilities/'
         'PrimaryHealthCareFacilities_FS/MapServer/0')
FIELDS = ('BPHC_SITE_NUM SITE_NM SITE_ADDRESS SITE_CITY SITE_ZIP_CD SITE_PHONE_NUM SITE_URL '
          'HCC_STATUS_DESC HCC_TYP_DESC HCC_LOC_DESC HCC_LOC_SETTING_DESC HCC_OPER_DESC '
          'SITE_DATA_SOURCE GRANTEE_NM GRANT_NUM FQHC_ORG_NM FQHC_LAL_NUM').split()
OUTPUT = ('site program organization award name address city zip setting location operator '
          'phone website buildingMatches compatibleUnits otherUnits reviewed').split()


def decode(payload, count):
    """Reject partial ArcGIS responses and unknown program codes before replacing a cache."""
    rows = payload.get('features')
    if (payload.get('error') or payload.get('exceededTransferLimit') or not isinstance(rows, list)
            or type(count) is not int or not count or len(rows) != count):
        raise ValueError('Incomplete HRSA service-site response')
    results = {}
    for feature in rows:
        a = feature.get('attributes', {})
        if (not a.keys() >= set(FIELDS)
                or a['HCC_STATUS_DESC'] != 'Active' or a['HCC_TYP_DESC'] != 'Service Site'):
            raise ValueError('Review HRSA fields and site status')
        code = a['BPHC_SITE_NUM']
        look_alike = a['SITE_DATA_SOURCE'] == 'FQHC_LKL'
        entity = a['FQHC_ORG_NM'] if look_alike else a['GRANTEE_NM']
        number = a['FQHC_LAL_NUM'] if look_alike else a['GRANT_NUM']
        if (a['SITE_DATA_SOURCE'] not in ('FQHC_LKL', 'ESR_SCP') or not entity or not number
                or not notes.SITE_ID.fullmatch(code or '') or code in results
                or code.startswith('BPS-LAL-') != look_alike or not a['SITE_NM']
                or not re.match(r'^6\d{4}(?:-\d{4})?$', a['SITE_ZIP_CD'] or '')):
            raise ValueError('Review HRSA site and organization identifiers')
        results[code] = dict(
            site=code, program='look_alike' if look_alike else 'awardee',
            organization=entity, award=number, name=a['SITE_NM'], address=a['SITE_ADDRESS'],
            city=a['SITE_CITY'], zip=a['SITE_ZIP_CD'][:5], phone=a['SITE_PHONE_NUM'],
            website=a['SITE_URL'], setting=a['HCC_LOC_SETTING_DESC'], location=a['HCC_LOC_DESC'],
            operator=a['HCC_OPER_DESC'])
    return results


def download(target):
    def query(**parameters):
        response = requests.get(LAYER + '/query', headers={'User-Agent': UA}, timeout=75, params={
            'where': "SITE_STATE_ABBR='IL' AND HCC_STATUS_DESC='Active' AND HCC_TYP_DESC='Service Site'",
            'f': 'json', 'returnGeometry': 'false', **parameters})
        response.raise_for_status()
        return response.json()
    count = query(returnCountOnly='true').get('count')
    data = query(outFields=','.join(FIELDS))
    decode(data, count)
    dump(target, dict(source=LAYER, fetched=now(), count=count, data=data))


def compare(sites, offices, zips):
    """A dated manual claim must point to the right program, address and compatible unit.

    No positive classification is ever derived from these matches. The reviewer checks
    who delivers the care and whether the specific branch offers routine adult dentistry.
    """
    building = defaultdict(list)
    rows, assertions = {}, {}
    for office in offices:
        point = identity.site(office)
        building[point.zip, point.house].append((point, office['id']))
        for fact in office.get('profile', {}).get('notes', []):
            if 'fqhc' not in fact['tags']:
                continue
            keys = notes.SITE_ID.findall(fact['text'])
            if len(keys) != 1 or keys[0] in assertions:
                raise ValueError('Ambiguous or duplicate service-site assertion')
            assertions[keys[0]] = (office, fact)
    for key, site in sorted(sites.items()):
        if site['zip'] not in zips:
            continue
        point = identity.site(site)
        at, other = [], []
        for address, office_id in building[point.zip, point.house]:
            if identity.same_building(point, address):
                (at if identity.compatible(point, address) else other).append(office_id)
        rows[key] = dict(site, buildingMatches=len(at) + len(other),
                         compatibleUnits=' '.join(sorted(at)), otherUnits=' '.join(sorted(other)), reviewed='')
    proofs = []
    for key, (office, fact) in sorted(assertions.items()):
        row = rows.get(key)
        if (not row or row['location'] != 'Permanent'
                or office['id'] not in row['compatibleUnits'].split()
                or (row['program'] == 'look_alike') != ('fqhc_look_alike' in fact['tags'])):
            raise ValueError('Recheck the HRSA program or address for ' + office['id'])
        row['reviewed'] = office['id']
        proofs.append(dict(id=office['id'], date=fact['date'], link=fact['link'],
                           **{k: row[k] for k in ('site', 'program', 'organization', 'award',
                                                  'name', 'address', 'city', 'zip')}))
    return list(rows.values()), proofs


def write(out, offline=False):
    bundle = load(out / 'edition.json')
    cache = out / 'centers.json'
    if not offline:
        download(cache)
    source = load(cache)
    if source['source'] != LAYER:
        raise ValueError('Unexpected HRSA source')
    sites = decode(source['data'], source['count'])
    rows, proofs = compare(sites, bundle['offices'], {v['zip'] for v in bundle['zips']})
    report(out / 'centers.csv', rows, OUTPUT)
    dump(out / 'center-proof.json', dict(
        edition=encode(bundle)[0], source=LAYER, retrieved=source['fetched'], sha256=digest(cache),
        sites=len(rows), programs=Counter(r['program'] for r in rows), reviewed=proofs))
    print('HRSA sites in scope:', len(rows), 'Building matches:', sum(r['buildingMatches'] > 0 for r in rows),
          'Reviewed dental sites:', len(proofs))
    print('Private review queue:', out / 'centers.csv')
