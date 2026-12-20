"""Public, reproducible sources for the IL office directory. No paid keys or writes to the tracker."""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import re
import sqlite3
import time
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
FACILITIES = 'https://public.iema.state.il.us/RadHealthFacilitySearch/'
NPPES = 'https://download.cms.gov/nppes/NPI_Files.html'
UA = 'ChicagolandOfficeDirectory/1.0 (+https://github.com/suleman7-DMD/dental-pe-tracker)'
CATEGORIES = {'Dentist', 'Dental Clinic'}
# Keep the original watched market stable. These ZIPs fill geographic gaps
# in Cook, DuPage, Kane and Will counties and are available only by opt-in.
NEARBY = {'60043': 'Kenilworth', '60169': 'Hoffman Estates', '60177': 'South Elgin',
          '60192': 'Hoffman Estates', '60417': 'Crete', '60561': 'Darien'}
MARKET_SIZE = 269


def collection_scope(watched):
    if set(watched) & NEARBY.keys() or len(watched) != MARKET_SIZE:
        raise ValueError('Watched ZIPs changed. Review the supplemental ZIP list before refreshing.')
    return dict(sorted((watched | NEARBY).items()))


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def load(path):
    with path.open() as f:
        return json.load(f)


def lines(path):
    with path.open() as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def resume_log(path):
    """Recover a torn final write in a crawler cache. Never repair research decisions or snapshots."""
    if not path.is_file() or not path.stat().st_size:
        return
    with path.open('r+b') as f:
        end = start = f.seek(0, 2)
        while start:
            size = min(8192, start)
            start -= size
            f.seek(start)
            split = f.read(size).rfind(b'\n')
            if split >= 0:
                start += split + 1
                break
        if start == end:
            return
        f.seek(start)
        try:
            json.loads(f.read())
        except (UnicodeDecodeError, json.JSONDecodeError):
            f.truncate(start)
            print(f'Retrying interrupted last entry in {path.name}.', flush=True)
        else:
            f.write(b'\n')


def dump(path, obj):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + '\n')
    tmp.replace(path)


def emit(f, item):
    f.write(json.dumps(item, ensure_ascii=False, separators=(',', ':')) + '\n')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def scope(db=ROOT / 'data/dental_pe_tracker.db'):
    with sqlite3.connect(f'file:{db.resolve()}?mode=ro', uri=True) as conn:
        return collection_scope({str(z): c for z, c in conn.execute(
            "SELECT zip_code, city FROM watched_zips WHERE state='IL' ORDER BY zip_code")})


def export_facilities(out):
    """Use the public export button, with a fresh browser context."""
    import openpyxl
    from playwright.sync_api import sync_playwright

    path = out / 'facilities.xlsx'
    if not path.exists():
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            page = browser.new_page(accept_downloads=True)
            page.goto(FACILITIES, wait_until='load', timeout=60000)
            with page.expect_download(timeout=120000) as download:
                page.locator('span[title="Export to XLSX"]').first.click(timeout=30000)
            download.value.save_as(path.with_suffix('.partial.xlsx'))
            browser.close()
            path.with_suffix('.partial.xlsx').replace(path)
    wb = openpyxl.load_workbook(path, read_only=True)
    rows = wb.active.values
    header = next(rows)
    required = {'Zip', 'Facility ID', 'Facility Name', 'Physical Address', 'City', 'Phone Number', 'Category'}
    if not required.issubset(header):
        raise ValueError('IEMA export schema changed')
    facilities = [dict(zip(header, r)) for r in rows]
    wb.close()
    if len(facilities) < 5000:
        raise ValueError('Unexpectedly small IEMA export')
    return facilities


def profile(html, fid):
    soup = BeautifulSoup(html, 'lxml')
    labels = {}
    for label in soup.select('label'):
        k, _, v = label.get_text(' ', strip=True).partition(':')
        labels[k] = v.strip()
    if labels.get('Facility ID') != str(fid) or not labels.get('Status'):
        raise ValueError('Missing or mismatched IEMA ID/status')
    units = [[td.get_text(strip=True) for td in tr.select('td')]
             for tr in soup.select('table#active-items tbody tr')]
    if any(len(unit) < 8 for unit in units):
        raise ValueError('Equipment schema changed')
    # Retain the site signal only. Equipment serials, administrators and contacts
    # have no place in a public-facing office directory.
    return dict(status=labels['Status'], name=labels['Name'], active=len(units),
                mobile=bool(units) and all(re.search('portable|mobile', u[4], re.I) for u in units),
                address_full=labels.get('Physical Address'), phone_profile=labels.get('Phone'))


def facilities(out, zips, delay=.55, limit=None):
    sources = export_facilities(out)
    rows = {str(r['Facility ID']): r for r in sources if r['Category'] in CATEGORIES
            and str(r['Zip'])[:5] in zips}
    path = out / 'iema.jsonl'
    resume_log(path)
    cache = {r['id']: r for r in lines(path)} if path.exists() else {}
    if not set(cache).issubset(rows):
        raise ValueError('Use a new run directory for a new IEMA export')
    todo = sorted(set(rows) - set(cache), key=lambda fid: (rows[fid]['Zip'] != '60602', fid))
    print(f'IEMA: {len(rows)} in scope, {len(todo)} to fetch', flush=True)
    errors = 0
    with requests.Session() as s, path.open('a', buffering=1) as f:
        s.headers['User-Agent'] = UA
        for i, fid in enumerate(todo[:limit], 1):
            row = rows[fid]
            url = urljoin(FACILITIES, 'Facility?facilityId=' + fid)
            try:
                r = s.get(url, timeout=(8, 25))
                if r.status_code in {403, 429}:
                    raise RuntimeError('IEMA requested a pause. Re-run later to resume.')
                r.raise_for_status()
                info = profile(r.content, fid)
            except (requests.RequestException, ValueError, KeyError) as exc:
                print(fid, str(exc)[:120], flush=True)
                errors += 1
                if errors >= 4:
                    raise
                time.sleep(errors * 3)
                continue
            errors = 0
            rec = dict(id=fid, url=url, fetched=now(), address=row['Physical Address'],
                       zip=str(row['Zip'])[:5], city=row['City'], phone=str(row['Phone Number'] or ''),
                       category=row['Category'], **info)
            emit(f, rec)
            cache[fid] = rec
            if i % 250 == 0:
                print(f'IEMA: {len(cache)}/{len(rows)}', flush=True)
            time.sleep(delay)
    if not limit and len(cache) != len(rows):
        raise ValueError('Incomplete IEMA run. Resume before building.')
    if len(cache) == len(rows):
        dump(out / 'iema.meta.json', dict(source=FACILITIES, completed=now(), rows=len(cache),
                                         export=digest(out / 'facilities.xlsx'), sha256=digest(path)))


# Issuer-hosted QHP feeds found through CMS's machine-readable URL public use file.
# Select by plan year *inside the record*, not the date in a filename.
NETWORKS = {
    'bcbsil': 'https://www.bcbsil.com/aca-json/il/dental_provider_il-1.json',
    'dominion': 'https://www.dominionnational.com/Resources/dominion/providers.json',
    'solstice': 'https://api.solsticebenefits.com/v1/Providers/Cms/GetProviders.json',
}


def project_network(provider, zips):
    years = sorted({str(y) for p in provider.get('plans') or [] for y in p.get('years') or []})
    name = provider.get('name') or {}
    if not isinstance(name, dict):
        name = {}
    specs = provider.get('specialty') or []
    if isinstance(specs, str):
        specs = [specs]
    for a in provider.get('addresses') or []:
        z = str(a.get('zip'))[:5]
        if (a.get('state') or '').upper().strip() != 'IL' or z not in zips or not a.get('address'):
            continue
        yield dict(npi=str(provider.get('npi') or ''), org=provider.get('facility_name'),
                   first=name.get('first'), last=name.get('last'), specialties=specs,
                   zip=z, address=a['address'], suite=a.get('address_2') or a.get('address2'),
                   city=a.get('city'), phone=a.get('phone'), years=years)


def network(out, zips, name, year):
    import ijson

    url = NETWORKS[name].format(year=year)
    path = out / f'{name}.jsonl'
    meta = out / f'{name}.meta.json'
    if path.exists() and meta.exists() and load(meta)['sha256'] == digest(path):
        return
    print(f'{name}: streaming', flush=True)
    tmp = path.with_suffix('.partial')
    count = total = 0
    with requests.get(url, stream=True, headers={'User-Agent': UA, 'Accept-Encoding': 'gzip, deflate'},
                      timeout=(15, 90)) as r, tmp.open('w') as f:
        r.raise_for_status()
        r.raw.decode_content = True
        for provider in ijson.items(r.raw, 'item'):
            total += 1
            for item in project_network(provider, zips):
                count += 1
                emit(f, item)
        last_modified = r.headers.get('Last-Modified')
    if not total:
        raise ValueError(f'No providers parsed from {name}')
    tmp.replace(path)
    dump(meta, dict(source=url, completed=now(), last_modified=last_modified,
                    records=total, rows=count, sha256=digest(path)))
    print(f'{name}: {count} local provider addresses / {total} providers in file', flush=True)


def networks(out, zips, year):
    from concurrent.futures import ThreadPoolExecutor, as_completed

    errors = []
    with ThreadPoolExecutor(3) as pool:
        # Solstice is reserved for the independent benchmark. Availability must never block a refresh.
        futures = {pool.submit(network, out, zips, name, year): name for name in ('bcbsil', 'dominion')}
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception as exc:
                errors.append(f'{futures[fut]}: {str(exc)[:160]}')
    if errors:
        raise ValueError('\n'.join(errors))


def download_nppes(out):
    r = requests.get(NPPES, timeout=30)
    r.raise_for_status()
    link = BeautifulSoup(r.content, 'lxml').find('a', id='DDSMTH.ZIP.D')
    if not link or not re.fullmatch(r'(\./)?NPPES_Data_Dissemination_\w+_\d{4}_V2\.zip', link['href']):
        raise ValueError('CMS monthly V2 link changed')
    url = urljoin(NPPES, link['href'])
    path = out / 'nppes.zip'
    with requests.get(url, stream=True, timeout=(15, 120)) as r, path.with_suffix('.partial').open('wb') as f:
        r.raise_for_status()
        for buf in r.iter_content(1024 * 1024):
            f.write(buf)
    path.with_suffix('.partial').replace(path)
    return url


def cms_member(archive, name):
    return next(n for n in archive.namelist() if n.startswith(name + '_pfile_')
                and n.endswith('.csv') and 'fileheader' not in n.lower())


def active_npi(deactivated, reactivated):
    if not deactivated:
        return True
    if not reactivated:
        return False
    return dt.datetime.strptime(reactivated, '%m/%d/%Y') >= dt.datetime.strptime(deactivated, '%m/%d/%Y')


def nppes(out, zips, url=None):
    """Stream the monthly file. Keep suite, type, secondary sites, DBA, and lifecycle separate."""
    target = out / 'nppes.jsonl'
    if not url:
        url = download_nppes(out)
    sites = defaultdict(list)
    people = {}
    with zipfile.ZipFile(out / 'nppes.zip') as archive:
        with archive.open(cms_member(archive, 'pl')) as f:
            reader = csv.reader(io.TextIOWrapper(f, encoding='utf-8-sig', newline=''))
            head = next(reader)
            if (len(head) < 10 or 'Secondary' not in head[1] or 'Postal Code' not in head[5]
                    or 'Telephone Number' not in head[7] or 'Fax Number' not in head[9]):
                raise ValueError('CMS secondary address header changed')
            for r in reader:
                if r[4] == 'IL' and r[5][:5] in zips:
                    # Secondary sites store a phone extension before the fax column.
                    sites[r[0]].append(r[1:8] + [r[9]])
        print(f'NPPES: {len(sites)} NPIs with at least one secondary IL site before specialty filter', flush=True)
        file = cms_member(archive, 'npidata')
        with archive.open(file) as f:
            rows = csv.reader(io.TextIOWrapper(f, encoding='utf-8-sig', newline=''))
            head = next(rows)
            if not (len(head) > 103 and head[28].startswith('Provider First Line Business Practice')
                    and 'Telephone Number' in head[34] and 'Fax Number' in head[35]
                    and head[36] == 'Provider Enumeration Date'
                    and head[39] == 'NPI Deactivation Date' and head[47] == 'Healthcare Provider Taxonomy Code_1'
                    and head[48:50] == ['Provider License Number_1', 'Provider License Number State Code_1']
                    and head[50] == 'Healthcare Provider Primary Taxonomy Switch_1'
                    and head[103] == 'Healthcare Provider Taxonomy Code_15'):
                raise ValueError('CMS V2 header changed')
            for r in rows:
                npi = r[0]
                primary = r[31] == 'IL' and r[32][:5] in zips
                if not primary and npi not in sites:
                    continue
                codes = [i for i in range(47, 104, 4) if r[i].startswith('1223') or r[i] == '261QD0000X']
                if not codes or not active_npi(r[39], r[40]):
                    continue
                licenses = sorted({r[i+1].strip() for i in codes
                                   if not r[4] and r[i].startswith('1223') and r[i+2] == 'IL' and r[i+1].strip()})
                people[npi] = (dict(npi=npi, org=r[4], first=r[6], last=r[5], dba=r[11] if r[12] == '3' else '',
                                    il_licenses=licenses,
                                    taxonomy=[r[i] for i in codes], primary_taxonomy=next(
                                        (r[i] for i in range(47, 104, 4) if r[i+3] == 'Y'), ''),
                                    enumerated=r[36], updated=r[37], reactivated=r[40]), r[28:36] if primary else None)
        with archive.open(cms_member(archive, 'othername')) as f:
            rows = csv.reader(io.TextIOWrapper(f, encoding='utf-8-sig', newline=''))
            next(rows)
            for r in rows:
                if r[0] in people and r[2] == '3':
                    people[r[0]][0].setdefault('other_dba', []).append(r[1])
    count = 0
    with target.with_suffix('.partial').open('w') as f:
        for npi, (person, primary) in sorted(people.items()):
            for a in ([primary] if primary else []) + sites[npi]:
                if a[0]:
                    emit(f, dict(**person, site='primary' if a is primary else 'secondary',
                                 address=a[0], suite=a[1], city=a[2], zip=a[4][:5], phone=a[6], fax=a[7]))
                    count += 1
    target.with_suffix('.partial').replace(target)
    dump(out / 'nppes.meta.json', dict(source=url, file=file, completed=now(), rows=count,
                                      npis=len(people), sha256=digest(target)))
    print(f'NPPES: {len(people)} active dental NPIs, {count} local provider addresses')



def local_csv(path):
    raw = path.read_bytes()
    try:
        data = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        data = raw.decode('cp1252')
    return csv.DictReader(io.StringIO(data, newline=''))


def axle(out, zips, folder):
    """Stage a folder of untouched Reference Solutions CSVs without an import into the tracker.

    No geographic batching, arbitrary file names, order, or full 383-column export required.
    Retain provider and practice records independently. The source is a discovery aid only.
    """
    aliases = {
        'name': ('Company Name', 'Business Name', 'Name'),
        'address': ('Address', 'Street Address', 'Physical Address'),
        'city': ('City',), 'state': ('State', 'State Abbreviation'),
        'zip': ('ZIP Code', 'Zip', 'Postal Code'), 'id': ('IUSA Number', 'IUSA ID', 'Infogroup ID'),
        'phone': ('Phone Number Combined', 'Phone', 'Phone Number'),
        'website': ('Website', 'Web Address', 'URL'),
        'updated': ('Last Updated On', 'Last Updated'), 'kind': ('Firm or Individual',),
        'sic': ('Primary SIC Code', 'SIC Code'), 'suite': ('Suite', 'Suite Number', 'Address 2'),
        'latitude': ('Latitude',), 'longitude': ('Longitude',),
    }
    files = sorted(p for p in folder.rglob('*') if p.is_file() and p.suffix.lower() == '.csv')
    if not files:
        raise ValueError('No CSV files in ' + str(folder))
    records = {}
    report = []
    for path in files:
        rows = local_csv(path)
        keys = {v.strip().lower(): v for v in rows.fieldnames or []}
        fields = {k: next((keys[n.lower()] for n in names if n.lower() in keys), '') for k, names in aliases.items()}
        missing = [k for k in ('name', 'address', 'state', 'zip') if not fields[k]]
        if missing:
            raise ValueError(f'{path.name}: expected a column for {", ".join(missing)}')
        counts = dict(file=str(path.relative_to(folder)), sha256=digest(path), rows=0, outside=0, incomplete=0,
                      without_id=0, matched=0, missing_optional=[k for k in fields if not fields[k]])
        for row in rows:
            counts['rows'] += 1
            rec = {k: (row.get(col) or '').strip() for k, col in fields.items()}
            rec['zip'] = rec['zip'][:5]
            if rec.pop('state').upper() not in ('IL', 'ILLINOIS') or rec['zip'] not in zips:
                counts['outside'] += 1
                continue
            if not rec['name'] or not rec['address']:
                counts['incomplete'] += 1
                continue
            if not rec['id']:
                counts['without_id'] += 1
                key = '|'.join(rec[k].casefold() for k in ('name', 'address', 'suite', 'zip', 'phone'))
                rec['id'] = 'fallback-' + hashlib.sha256(key.encode()).hexdigest()
            counts['matched'] += 1
            old = records.get(rec['id'])
            rank = lambda r: (r['updated'], bool(r['phone']), bool(r['website']), json.dumps(r, sort_keys=True))
            if old is None or rank(rec) > rank(old):
                records[rec['id']] = rec
        report.append(counts)
    path = out / 'axle.jsonl'
    with path.with_suffix('.partial').open('w') as f:
        for key in sorted(records):
            emit(f, records[key])
    path.with_suffix('.partial').replace(path)
    counts = dict.fromkeys(zips, 0)
    for r in records.values():
        counts[r['zip']] += 1
    summary = dict(source='Local Reference Solutions exports', completed=now(), rows=len(records),
                   duplicates=sum(f['matched'] for f in report) - len(records), by_zip=counts,
                   files=report, sha256=digest(path))
    dump(out / 'axle.meta.json', summary)
    print(f'{len(files)} files, {len(records)} distinct source records, {summary["duplicates"]} repeat rows, '
          f'{sum(n > 0 for n in counts.values())} ZIPs with records. No offices or closures inferred.')
    return summary
