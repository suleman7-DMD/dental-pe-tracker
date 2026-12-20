"""Optional plan-directory evidence. No matches here can admit an office.

Use month-stamped public directories, retain the PDF page index and check the
printed dates. Do not assume that a clinician's participation applies to the
rest of the practice, other locations with the same brand or any other product.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import requests

from .evidence import current
from .identity import phone, site
from .sources import UA, digest, dump, emit, load, now

MERIDIAN = 'https://www.ilmeridian.com/members/medicaid/find-care/provider-directory.html'
HEALTHSPRING = ('https://www.healthspring.com/static/docs/medicare/plans/{year}/'
                'provider-pharmacy-directory-north-illinois-{kind}.pdf')
HUMANA = 'https://assets.humana.com/is/content/humana/'
PHONE = re.compile(r'(?:Phone:\s*)?(\([2-9]\d\d\)\s*[2-9]\d\d-\d{4})')
CITY = re.compile(r'(.{1,46}),\s*IL\s+(\d{5})(?:-\d{4})?')
GP = 'Dentist - General Practice'


def documents(year):
    for key, kind in [('spring', 'ppo'), ('springhmo', 'hmo')]:
        yield key, 'healthspring_' + kind, HEALTHSPRING.format(year=year, kind=kind)
    for key in ('ILMCDDIR09pdf', 'ILMCDDIR12pdf'):
        yield key, 'humana_horizons', HUMANA + key
    for region in ('1JC', '2EC'):
        key = f'H4329IL{region}{str(year)[2:]}pdf'
        yield key, 'humana_dual', HUMANA + key


def meridian_documents():
    r = requests.get(MERIDIAN, timeout=(10, 45), headers={'User-Agent': UA})
    r.raise_for_status()
    page = BeautifulSoup(r.content, 'lxml')
    for key, code in [('merCook', '004'), ('merCollar', '005')]:
        found = set()
        for a in page.find_all('a', href=True):
            url = urljoin(MERIDIAN, a['href'])
            if re.fullmatch(r'https://www\.ilmeridian\.com/content/dam/centene/meridian/il/pdf/'
                            r'IL_HILNB_' + code + r'_[A-Za-z_0-9]+\.pdf', url):
                found.add(url)
        if len(found) != 1:
            raise ValueError('Check the current Meridian regional directory links.')
        yield key, 'meridian', found.pop()


def fetch(url, target):
    temp = target.with_suffix('.partial')
    with requests.get(url, headers={'User-Agent': UA}, timeout=(15, 120), stream=True) as r, temp.open('wb') as f:
        r.raise_for_status()
        for block in r.iter_content(1024 * 128):
            if f.tell() > 250 * 1024 * 1024:
                raise ValueError('Unexpected document size')
            f.write(block)
    with temp.open('rb') as f:
        if f.read(4) != b'%PDF':
            raise ValueError('Expected a PDF directory')
    temp.replace(target)


def pages(path, plan):
    if plan.startswith('humana_'):
        # Preserve each column in reading order for these multi-column forms.
        from pypdf import PdfReader
        doc = PdfReader(path)
        for page in doc.pages:
            yield page.extract_text()
        return
    if not shutil.which('pdftotext'):
        raise ValueError('Install Poppler for the optional HealthSpring and Meridian sources.')
    raw = subprocess.check_output(['pdftotext', '-q', str(path), '-'], timeout=300)
    yield from raw.decode('utf-8', errors='replace').split('\f')


def printed_date(first, plan):
    if plan.startswith('humana_') and 'Humana' in first:
        if m := re.search(r'updated on (\d\d/\d\d/\d{4})', first):
            return dt.datetime.strptime(m[1], '%m/%d/%Y').date()
    if plan.startswith('healthspring_') and 'HealthSpring' in first and 'North Illinois ' + plan[-3:].upper() in first:
        if m := re.search(r'current as of ([a-zA-Z]+ \d{1,2}, \d{4})', first):
            return dt.datetime.strptime(m[1], '%B %d, %Y').date()
    if plan == 'meridian' and re.search(r'Region [45]:', first):
        if m := re.search(r'^([a-zA-Z]+ \d{4})', first.strip()):
            return dt.datetime.strptime(m[1], '%B %Y').date()
    raise ValueError(f'No valid printed date for {plan}')


def entries(pages_iter, plan, zips):
    """Only complete address/telephone blocks on dental pages. No name attribution."""
    health = plan.startswith('healthspring_')
    meridian = plan == 'meridian'
    include = False
    for page, text in enumerate(pages_iter, 1):
        if health:
            code = 'DPPO' if plan.endswith('ppo') else 'DHMO'
            if f'DENTAL PROVIDERS - {code}' not in text:
                continue
        elif meridian:
            if not re.search(r'Dentist:\s*General\s*Practice', text, re.I):
                continue
        elif 'DENTAL PROVIDERS' not in text.upper() and not re.search(r'(?m)^Dentist - General Practice', text):
            continue
        body = [line.strip() for line in text.splitlines() if line.strip()]
        for j, line in enumerate(body):
            if health and re.fullmatch('GENERAL DENTISTRY|ORTHODONTICS|PERIODONTICS|ENDODONTICS|ORAL SURGERY|'
                                       'MAXILLOFACIAL SURGERY|GENERAL SURGERY|PROSTHODONTIST|PEDIATRIC DENTISTRY', line):
                include = line == 'GENERAL DENTISTRY'
            if not health and not meridian and (line.startswith('Dentist - ') or line == 'Dentist'
                                                or re.fullmatch('[A-Z ]+ COUNTY', line)):
                include = line == GP
            if not meridian and not include:
                continue
            if j < 3 or not (p := PHONE.fullmatch(line)) or meridian and not line.startswith('Phone:'):
                continue
            a = j - 1
            if re.fullmatch(r'\d{5}', body[a]):
                a -= 1
            m = CITY.fullmatch(' '.join(body[a:j]))
            if not m or m[2] not in zips:
                continue
            i = a - 1
            if i and (not re.match(r'^\d', body[i]) or re.fullmatch(r'\d+[A-Za-z]?', body[i])):
                i -= 1
            addr = ' '.join(body[i:a])
            if not re.match(r'^\d+[A-Za-z]?\d*\s', addr):
                continue
            if health and re.search(r', \d+[A-Za-z0-9-]{0,7}$', addr):
                addr = addr.replace(', ', ', Ste ')
            row = dict(address=addr[:165], zip=m[2], phone=phone(p[1]), page=page, city=m[1])
            addr_key = site(row)
            if row['phone'] and addr_key.valid and not addr_key.conflict:
                yield row


def parse(path, plan, today, zips):
    from itertools import chain
    docs = pages(path, plan)
    first = next(docs, '')
    date = printed_date(first, plan)
    if date.year != today.year or not current(date.isoformat(), today, 120):
        raise ValueError(f'Outdated or future {plan} directory ({date})')
    found = {}
    for row in entries(chain([first], docs), plan, zips):
        found.setdefault((site(row), row['phone']), row)
    return date.isoformat(), list(found.values())


def collect(out, today):
    zips = load(out / 'zips.json')
    folder = out / 'plans'
    folder.mkdir(exist_ok=True)
    targets = list(documents(today.year))
    try:
        targets += list(meridian_documents())
    except (requests.RequestException, ValueError) as exc:
        print('Meridian plan summaries unavailable:', type(exc).__name__)
    catalog, result = {}, []
    for key, plan, url in targets:
        path = folder / (key + '.pdf')
        index = folder / (key + '.json')
        try:
            info = load(index) if index.exists() else {}
            if not path.exists() or info and info.get('source') != url:
                fetch(url, path)
            version = digest(path)
            if version != info.get('sha256') or info.get('parser') != 1:
                date, data = parse(path, plan, today, zips)
                if not data:
                    raise ValueError('No dental contacts in the expected format')
                info = dict(source=url, plan=plan, date=date, parser=1, sha256=version, rows=data)
                dump(index, info)
            if (not current(info['date'], today, 120) or not info['date'].startswith(str(today.year))
                    or info['source'] != url or info['plan'] != plan):
                raise ValueError('Create a fresh run to collect current plan documents.')
        except (requests.RequestException, ValueError, subprocess.SubprocessError) as exc:
            print('Skipping optional plan directory', key, str(exc)[:135])
            continue
        result.extend({**row, 'doc': key} for row in info['rows'])
        catalog[key] = {k: info[k] for k in ('source', 'plan', 'date', 'sha256')}
        print(f"{key} dated {info['date']}: {len(info['rows'])} distinct contacts before matching.", flush=True)
    if not result:
        raise ValueError('No current supplemental directories parsed. Check provider links and printed dates.')
    path = out / 'plans.jsonl'
    with path.with_suffix('.partial').open('w') as f:
        for row in result:
            emit(f, row)
    path.with_suffix('.partial').replace(path)
    dump(out / 'plans.meta.json', dict(completed=now(), rows=len(result), catalog=catalog, sha256=digest(path)))
