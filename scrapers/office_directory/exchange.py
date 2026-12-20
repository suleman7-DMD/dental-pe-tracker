"""Optional Illinois plan listings. Never used to count or approve a practice."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from email.utils import parsedate_to_datetime
import re
import time

import ijson
import requests

from .evidence import current
from .identity import phone, site
from .sources import UA, digest, dump, emit, lines, load, now, project_network

GUARDIAN = 'https://dentalexchange.guardiandirect.com/secure/json/'
BEST_LIFE = 'https://json.bestlife.com/cms/'
INDEX = {'guardian': GUARDIAN + 'index.json', 'bestlife': BEST_LIFE + 'cms-data-index.json'}
LABEL = {'guardian': 'Guardian dental', 'bestlife': 'BEST Life dental'}
GENERAL = {'GENERAL DENTIST', 'GENERAL DENTISTRY'}
HEADERS = {'User-Agent': UA, 'Accept-Encoding': 'gzip, deflate'}


def urls(feed, index, year):
    """Accept only the documented URLs in the carrier's index, for this year."""
    if feed == 'guardian':
        pattern = re.escape(GUARDIAN + f'Provider_{year}-') + r'([1-9]\d?)\.json'
        plan = GUARDIAN + f'Plan_{year}.json'
        selected = {int(m[1]): u for u in index['provider_urls'] if (m := re.fullmatch(pattern, u))}
        if sorted(selected) != list(range(1, len(selected) + 1)):
            raise ValueError('Incomplete Guardian index')
        sources = [selected[k] for k in sorted(selected)]
    else:
        plan = BEST_LIFE + f'{year}/plans.json'
        sources = [u for u in index['provider_urls'] if u == BEST_LIFE + f'{year}/providers_wnpi.json']
    if not sources or plan not in index['plan_urls']:
        raise ValueError(f'No provider files for {feed} {year}')
    return plan, sources


def illinois(plans, year):
    return {p['plan_id'] for p in plans if year in p.get('years', [])
            and re.fullmatch(r'[0-9]{5}IL[0-9]{7}', p.get('plan_id', ''))}


def project(person, zips, ids, year):
    """Require a positive Illinois listing for the same product year.

    Some carriers publish out-of-network tiers, unrelated states and upcoming
    contracts alongside their current providers. None imply current benefits.
    """
    if person.get('type') != 'INDIVIDUAL' or not re.fullmatch(r'[0-9]{10}', str(person.get('npi'))):
        return
    products = sorted({p['plan_id'] for p in person.get('plans') or []
                       if p.get('plan_id') in ids and year in (p.get('years') or [])
                       and p.get('network_tier') in {'IN-NETWORK', 'DD--DENTALGUARD-ELITE'}})
    if not products:
        return
    for item in project_network(person, zips):
        if (not phone(item['phone']) or not site(item).valid or site(item).conflict
                or not {str(s).strip().upper() for s in item['specialties']} & GENERAL):
            continue
        yield {k: item[k] for k in ('npi', 'address', 'city', 'suite', 'zip', 'phone')} | {'products': products}


def fetch_json(url):
    with requests.get(url, stream=True, headers=HEADERS, timeout=(15, 60)) as response:
        response.raise_for_status()
        if int(response.headers.get('Content-Length', 0)) > 8_000_000:
            raise ValueError('Unexpected exchange index size')
        return response.json()


def eligible(records, ids, evidence):
    """Exclude doubtful identities and implausible address fanout from supplemental profiles."""
    by_id = defaultdict(list)
    for row in records:
        key = row['npi']
        if (not re.fullmatch(r'\d{10}', key) or key in evidence.suppressed or key in evidence.specialists
                or key in evidence.check_scope or not set(row.get('products', [])) & set(ids)):
            continue
        by_id[key].append(row)
    for group in by_id.values():
        if len({site(r).building for r in group}) <= 12:
            yield from group


def extract(out, feed, year, zips, ids, index, url, today):
    path = out / f'{feed}-{year}-{index}.jsonl'
    meta = path.with_suffix('.json')
    if meta.exists() and path.exists():
        rec = load(meta)
        if (rec['url'] == url and rec['ids'] == sorted(ids) and rec['sha256'] == digest(path)
                and current(rec['date'], today, 45)):
            return path, rec
    temp = path.with_suffix('.tmp')
    total = local = 0
    with requests.get(url, stream=True, headers=HEADERS, timeout=(15, 200)) as response, temp.open('w') as f:
        response.raise_for_status()
        modified = response.headers.get('Last-Modified')
        if not modified:
            raise ValueError(f'Undated {feed} provider data')
        stamp = parsedate_to_datetime(modified).astimezone(dt.timezone.utc).date().isoformat()
        if not current(stamp, today, 45):
            raise ValueError(f'Stale {feed} provider data')
        response.raw.decode_content = True
        for person in ijson.items(response.raw, 'item'):
            total += 1
            if not any(str(a.get('zip', ''))[:5] in zips for a in person.get('addresses') or []):
                continue
            for r in project(person, zips, ids, year):
                emit(f, r)
                local += 1
    if not total:
        raise ValueError('Empty provider file')
    temp.replace(path)
    rec = dict(url=url, date=stamp, ids=sorted(ids), sha256=digest(path), total=total, local=local)
    dump(meta, rec)
    return path, rec


def collect(out, feed, today):
    year = today.year
    manifest = out / f'{feed}.meta.json'
    path = out / f'{feed}.jsonl'
    if path.exists() and manifest.exists():
        previous = load(manifest)
        if (previous.get('year') == year and digest(path) == previous.get('sha256')
                and current(previous.get('date'), today, 45)):
            return
    plan, files = urls(feed, fetch_json(INDEX[feed]), year)
    ids = illinois(fetch_json(plan), year)
    if not ids:
        print(f'{feed}: no Illinois plans listed for {year}.')
        return
    zips = load(out / 'zips.json')
    raw = out / 'supplemental'
    raw.mkdir(exist_ok=True)
    parts = []
    for i, url in enumerate(files):
        parts.append(extract(raw, feed, year, zips, ids, i, url, today))
        if i + 1 < len(files) and not (raw / f'{feed}-{year}-{i+1}.json').exists():
            time.sleep(1)
    dates = [r['date'] for _, r in parts]
    temp = path.with_suffix('.partial')
    count = 0
    with temp.open('w') as f:
        for part, _ in parts:
            for item in lines(part):
                emit(f, item)
                count += 1
    if not count:
        print(f'{feed}: no qualifying contacts this year.')
        temp.unlink()
        return
    temp.replace(path)
    dump(manifest, dict(year=year, completed=now(), date=min(dates), source=INDEX[feed], ids=sorted(ids),
                        files=files, rows=count, sha256=digest(path)))
    print(f'{feed}: {count} current Illinois plan contact rows.')


def collect_optional(out, feed, today):
    try:
        collect(out, feed, today)
    except (ValueError, KeyError, TypeError, requests.RequestException, ijson.JSONError) as exc:
        print(f'Optional {feed} directory unavailable ({type(exc).__name__}). Retry with enrich.')
