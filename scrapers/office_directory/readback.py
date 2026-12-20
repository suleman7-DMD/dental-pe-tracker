"""Verify the public application response separately from the Supabase snapshot."""
from __future__ import annotations

from collections import Counter
import gzip
import io
import json

import requests

from .release import validate
from .sites import RIVER_FOREST_LICENSES, public_url
from .sources import UA, dump, load, now
from .store import encode

API = 'https://dental-pe-nextjs.vercel.app/api/directory-live'
CONTACT = {'practice_name': 'name', 'address': 'address', 'city': 'city', 'zip': 'zip',
           'phone': 'phone', 'website': 'website'}
PIN = {'latitude': 'lat', 'longitude': 'lon', 'coord_source': 'source'}
PROOF = ('rule', 'grade', 'sources', 'links', 'facility', 'npi')


def supports_job_keys():
    """Fail closed on an old deployment, missing header, redirect or outage."""
    try:
        response = requests.head(API, headers={'User-Agent': UA}, timeout=8, allow_redirects=False)
        return response.status_code == 200 and response.headers.get('X-Directory-Job-Key') == 'v1'
    except requests.RequestException:
        return False


def check_note_links(bundle, *, preview=False):
    """Catch known projection losses before activation. Keep original ad IDs in the evidence archive."""
    # Municipal register URLs can be evidence in the journal, but the live
    # application rejects this report query in the proof for an office.
    for office in bundle['offices']:
        profile = office.get('profile') or {}
        links = [office.get('website'), *(office.get('links') or [])]
        links.extend(v.get('link') for f in ('notes', 'planStatements') for v in profile.get(f, []))
        links.extend((profile.get('resources') or {}).get('links', {}).values())
        if RIVER_FOREST_LICENSES in links:
            raise ValueError('Archive the River Forest report link separately for ' + office['id'])
    # Older clients dropped the whole note. Allow validated IDs in offline
    # previews, but require proof of live support on every activation or rollback.
    job_links = [(o['id'], n['link']) for o in bundle['offices']
                 for n in (o.get('profile') or {}).get('notes', [])
                 if n.get('link', '').startswith('https://www.indeed.com/viewjob')]
    if job_links and (any(not public_url(url) for _, url in job_links)
                      or (not preview and not supports_job_keys())):
        raise ValueError('Website cannot confirm Indeed job-key notes for '
                         + ', '.join(sorted({key for key, _ in job_links}))
                         + '. Cite the employer or archive the ad separately.')


def projection(bundle, revision, response, nearby):
    """Assert the exact contacts, evidence and scope while allowing screened carrier leads."""
    if (response['edition']['revision'] != revision or response['edition']['asOf'] != bundle['asOf']
            or response['plans'] != bundle['plans']):
        raise ValueError('Unexpected website edition, source date or plan catalog')
    zips = {z['zip']: z for z in bundle['zips'] if nearby or not z.get('nearby')}
    if len(response['zips']) != len(zips) or {z['zip']: z for z in response['zips']} != zips:
        raise ValueError('Website ZIPs differ from the requested scope')
    offices = {o['id']: o for o in bundle['offices'] if o['zip'] in zips}
    if (len(response['visible']) != len(offices)
            or {r['location_id'] for r in response['visible']} != offices.keys()):
        raise ValueError('Website office IDs differ from the requested scope')
    counts = Counter(offices=len(offices), zips=len(zips))
    profile_differences = []
    for row in response['visible']:
        key = row['location_id']
        office = offices[key]
        if (any(row.get(k) != office.get(field) for k, field in CONTACT.items())
                or any(row.get(k) != (office.get('geo') or {}).get(field) for k, field in PIN.items())
                or any(row['proof'].get(k) != office.get(k) for k in PROOF)):
            raise ValueError('Unexpected contact, map point or proof for ' + key)
        raw = office.get('profile') or {}
        public = row.get('profile') or {}
        for field in ('notes', 'planStatements', 'resources', 'roster', 'dentists'):
            if raw.get(field) != public.get(field):
                # Check the entire scope. One unsupported source format may
                # affect several practices, even across unrelated groups.
                profile_differences.append(f'{field} for {key}')
        shown, collected = public.get('listings', []), raw.get('listings', [])
        if (any(r not in collected for r in shown) or len({r['ref'] for r in shown}) != len(shown)
                or (len(shown) < len(collected) and public.get('paymentConflict') is not True)):
            raise ValueError('Unsupported listing or unexplained suppression for ' + key)
        counts['notes'] += len(public.get('notes', []))
        counts['withNotes'] += bool(public.get('notes'))
        counts['withPlanStatements'] += bool(public.get('planStatements'))
        counts['withListings'] += bool(shown)
        counts['suppressedListings'] += len(collected) - len(shown)
        counts['withSuppression'] += len(shown) < len(collected)
    if profile_differences:
        sample = ', '.join(profile_differences[:15])
        raise ValueError(f'Unexpected website profile fields ({len(profile_differences)}): {sample}')
    return dict(counts)


def check(out):
    bundle = load(out / 'edition.json')
    validate(bundle)
    revision = encode(bundle)[0]
    result = dict(revision=revision, source=API, asOf=bundle['asOf'])
    for scope, nearby in [('watched', False), ('includingNearby', True)]:
        url = API + ('?nearby=1' if nearby else '')
        body = bytearray()
        with requests.get(url, timeout=(7, 40), stream=True, allow_redirects=False,
                          headers={'User-Agent': UA, 'Accept-Encoding': 'gzip'}) as response:
            if response.status_code != 200:
                raise ValueError(f'Website HTTP {response.status_code} for {scope}')
            for chunk in response.raw.stream(65536, decode_content=False):
                body.extend(chunk)
                if len(body) > 16_000_000:
                    raise ValueError('Unexpectedly large website response')
            data = body
            if response.headers.get('Content-Encoding', '').lower() == 'gzip':
                with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
                    data = stream.read(16_000_001)
                if len(data) > 16_000_000:
                    raise ValueError('Unexpectedly large decoded response')
            result[scope] = dict(projection(bundle, revision, json.loads(data), nearby),
                                 receivedBytes=len(body), decodedBytes=len(data))
    result['checked'] = now()
    dump(out / 'readback.json', result)
    print(json.dumps(result, indent=2))
