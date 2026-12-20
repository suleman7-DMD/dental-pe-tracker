"""Aggregate public Illinois dental X-ray records without storing serials or individual room labels."""
from __future__ import annotations

from collections import Counter, defaultdict
import datetime as dt
import hashlib
import json
import re
import time

from bs4 import BeautifulSoup
import requests

from . import notes, sources
from .decisions import IDENTIFIER
from .evidence import current
from .identity import compact, phone, same_building, site


HEADERS = ['Equip ID', 'Class', 'Manufacturer', 'Model #', 'Location', 'Serial #', 'Acquired', 'Registered']
SOURCE_KEYS = ('status', 'name', 'address_full', 'phone_profile', 'active', 'mobile')
MOBILE = re.compile(r'\b(?:mobile|portable|hand[ -]?held|nomad)\b', re.I)
OPERATORY = re.compile(r'^(?:dental\s+)?(?:op(?:eratory)?|oper|opp)[ .:#-]*(\d{1,2}[a-z]?|[a-z])$', re.I)
ROOM = re.compile(r'^(?:rm|room)[ .:#-]*(\d{1,2}[a-z]?|[a-z])$', re.I)
HYGIENE = re.compile(r'\bhyg(?:iene|ienist)?(?:[0-9]|\b)', re.I)
PAN = re.compile(r'\b(?:pan|pano|panorex|panoramic)\b', re.I)
CT = re.compile(r'\b(?:cbct|cone[ -]?beam)\b', re.I)
LEDGER = sources.ROOT / 'directory/equipment.jsonl'
COUNTS = {'active', 'dental', 'portable', 'roomLabels', 'opLabels', 'hygiene', 'panoramic', 'cbct'}
CACHE = COUNTS | {'facility', 'signature', 'checked'}
MAX_AGE = 120


def reference(fid):
    if not isinstance(fid, str) or not re.fullmatch('[0-9]{7}', fid):
        raise ValueError('Invalid state facility number')
    return sources.FACILITIES + 'Facility?facilityId=' + fid


def signature(row):
    """Do not repurpose counts after a facility changes name, address, line or status."""
    return hashlib.sha256(json.dumps([row[k] for k in SOURCE_KEYS],
                                     ensure_ascii=False).encode()).hexdigest()


def summarize(html, fid):
    """Only retain counts. A location string can refer to a shared room or portable unit."""
    reference(fid)
    info = sources.profile(html, fid)
    doc = BeautifulSoup(html, 'lxml')
    table = doc.select('table#active-items')
    if len(table) != 1 or [e.get_text(' ', strip=True) for e in table[0].select('th')] != HEADERS:
        raise ValueError('Unexpected active equipment table headings')
    ops, rooms, seen = set(), set(), set()
    counts = Counter()
    for tr in table[0].select('tbody tr'):
        cells = [c.get_text(' ', strip=True) for c in tr.select('td')]
        if len(cells) != len(HEADERS) or not cells[0] or cells[0] in seen:
            raise ValueError('Unexpected or repeated equipment row')
        seen.add(cells[0])
        if cells[1].casefold() != 'dental rad':
            continue
        counts['dental'] += 1
        loc = cells[4].casefold()
        if MOBILE.search(loc):
            counts['portable'] += 1
            continue
        op, room = OPERATORY.fullmatch(loc), ROOM.fullmatch(loc)
        if op:
            ops.add(op[1].lstrip('0') or '0')
        elif room:
            rooms.add(room[1].lstrip('0') or '0')
        for key, pattern in [('hygiene', HYGIENE), ('pan', PAN), ('cbct', CT)]:
            if pattern.search(loc):
                counts[key] += 1
    return dict(facility=fid, signature=signature(info), active=info['active'],
                dental=counts['dental'], portable=counts['portable'],
                opLabels=len(ops), roomLabels=len(rooms),
                hygiene=counts['hygiene'], panoramic=counts['pan'], cbct=counts['cbct'])


def collect(path, offices, *, delay=.9, limit=None):
    """One request per distinct matched registration, resumable within this run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sources.resume_log(path)
    seen = {r['facility'] for r in sources.lines(path)} if path.exists() else set()
    ordered = sorted(offices, key=lambda o: (bool(o.get('profile', {}).get('notes')),
                                              bool(o.get('website')), o['id']))
    todo = list(dict.fromkeys(o['facility'] for o in ordered if o.get('facility') and o['facility'] not in seen))
    print('Equipment profiles remaining', len(todo), flush=True)
    with requests.Session() as s, path.open('a', buffering=1) as f:
        s.headers['User-Agent'] = sources.UA
        errors = 0
        for i, fid in enumerate(todo[:limit], 1):
            try:
                r = s.get(reference(fid), timeout=(8, 25), allow_redirects=False)
                if r.status_code in {403, 429}:
                    raise RuntimeError('State records requested a pause. Resume collection later.')
                r.raise_for_status()
                if r.status_code != 200:
                    raise ValueError('Unexpected facility response')
                summary = summarize(r.content, fid)
            except requests.RequestException as exc:
                errors += 1
                print('Skipped', fid, type(exc).__name__, flush=True)
                if errors >= 4:
                    raise
                time.sleep(errors * 4)
                continue
            errors = 0
            sources.emit(f, dict(checked=sources.now(), **summary))
            if i == 5 or i % 100 == 0:
                print(f'Checked {i}/{len(todo)}', flush=True)
            time.sleep(delay)


def check(row, *, bound=False):
    """Reject malformed aggregates before producing a proposal or loading the reviewed file."""
    if not isinstance(row, dict) or row.keys() != (CACHE | {'id', 'bind'} if bound else CACHE):
        raise ValueError('Unexpected equipment fields')
    reference(row['facility'])
    if bound and (not isinstance(row['id'], str) or not IDENTIFIER.fullmatch(row['id'])
                  or not isinstance(row['bind'], str) or not re.fullmatch('[0-9a-f]{24}', row['bind'])):
        raise ValueError('Missing equipment contact')
    if not isinstance(row['signature'], str) or not re.fullmatch('[0-9a-f]{64}', row['signature']):
        raise ValueError('Invalid registration reference')
    try:
        when = dt.datetime.fromisoformat(row['checked'])
    except (TypeError, ValueError) as exc:
        raise ValueError('Missing equipment check time') from exc
    if when.utcoffset() != dt.timedelta() or when.isoformat(timespec='seconds') != row['checked']:
        raise ValueError('Expected the UTC time of retrieval')
    if (any(type(row[k]) is not int or not 0 <= row[k] <= 9999 for k in COUNTS)
            or not row['portable'] <= row['dental'] <= row['active']
            or max(row['opLabels'] + row['roomLabels'], row['hygiene'], row['panoramic'],
                   row['cbct']) > row['dental'] - row['portable']):
        raise ValueError('Inconsistent equipment counts')
    if bound and not row['active'] == row['dental'] > row['portable']:
        raise ValueError('No unique fixed dental equipment basis')


def index(rows, *, bound=False):
    data, ids = {}, set()
    for row in rows:
        check(row, bound=bound)
        if row['facility'] in data or bound and row['id'] in ids:
            raise ValueError('Repeated equipment record')
        data[row['facility']] = row
        if bound:
            ids.add(row['id'])
    return data


def _name(value):
    # Keep brand words and initials. Ignore professional credentials and legal suffixes.
    tokens = re.findall('[a-z0-9]+', compact(value).casefold().replace('.', ''))
    return [t for t in tokens if t not in {'dr', 'dds', 'dmd', 'pc', 'llc', 'ltd', 'pllc', 'inc', 'sc', 'corp'}]


def _name_match(one, two):
    a, b = _name(one), _name(two)
    # Registration may use surname first. Limit reordering to personal names.
    if a != b and (not re.search(r'\b(?:d\.?d\.?s|d\.?m\.?d)\b', one, re.I)
                   or not a or [a[-1], *a[:-1]] != b):
        return False
    return bool(set(a) - {
        'the', 'dental', 'dentist', 'dentistry', 'clinic', 'care', 'office', 'associates',
        'family', 'center', 'chicago', 'illinois', 'group', 'and', 'of'})


class Matching:
    """Independently check each reviewed row on every build, including after moves or refreshes."""
    def __init__(self, offices, facilities, today):
        self.today = today
        self.records = {}
        self.uses = Counter(o.get('facility') for o in offices)
        self.shared = defaultdict(list)
        for o in offices:
            a = site(o)
            self.shared[a.zip, a.house].append((o['id'], a))
        self.active = defaultdict(list)
        for r in facilities:
            if r['id'] in self.records:
                raise ValueError('Repeated state facility ID')
            self.records[r['id']] = r
            if r.get('status') == 'Open' and r.get('active') and not r.get('mobile'):
                a = site(r)
                self.active[a.zip, a.house].append((r['id'], a))

    def exclude(self, office, summary):
        fid = office.get('facility')
        reg = self.records.get(fid)
        if not reg or fid != summary['facility'] or self.uses[fid] != 1:
            return 'registration'
        if 'bind' in summary and (summary['id'] != office['id'] or summary['bind'] != notes.binding(office)):
            return 'changed'
        if not all(current(d, self.today, MAX_AGE) for d in (summary['checked'], reg.get('fetched'))):
            return 'date'
        if (reg.get('category') not in {'Dentist', 'Dental Clinic'} or reg.get('status') != 'Open'
                or reg.get('mobile') is not False or any(k not in reg for k in SOURCE_KEYS)
                or summary['signature'] != signature(reg) or summary['active'] != reg['active']):
            return 'profile'
        if not summary['active'] == summary['dental'] > summary['portable']:
            return 'mixed_or_portable'
        n = phone(office['phone'])
        if not n or n != phone(reg['phone']) or n != phone(reg['phone_profile']):
            return 'phone'
        if not _name_match(office['name'], reg['name']):
            return 'name'
        a, b = site(office), site(reg)
        physical = compact(reg['address_full']).casefold()
        expected = compact(f"{reg['address']}, {reg['city']}, IL, {reg['zip']}").casefold()
        if (a.conflict or b.conflict or a.unit != b.unit or not same_building(a, b, matched_phone=True)
                or not re.fullmatch(re.escape(expected) + r'(?:-\d{4})?', physical)):
            return 'address'
        for places, own in [(self.shared, office['id']), (self.active, fid)]:
            for other, addr in places[a.zip, a.house]:
                if (other != own and same_building(addr, a, matched_phone=True)
                        and (not addr.unit or not a.unit or addr.unit == a.unit or addr.conflict)):
                    return 'shared'
        return ''


def describe(row):
    """Describe the register only. Room and operatory labels can refer to the same place."""
    n = row['dental']
    text = f"Illinois lists {n} dental X-ray {'unit' if n == 1 else 'units'} on this registration."
    details = []
    for key, phrase in [('opLabels', 'operatory label'), ('roomLabels', 'room label'),
                        ('portable', 'portable or mobile entry'), ('hygiene', 'hygiene entry'),
                        ('panoramic', 'panoramic entry'), ('cbct', 'CBCT entry')]:
        if count := row[key]:
            plural = phrase[:-1] + 'ies' if phrase.endswith('entry') else phrase + 's'
            details.append(f"{count} {phrase if count == 1 else plural}")
    if details:
        text += ' Location fields include ' + ', '.join(details) + '.'
    return text + ' Devices can share rooms. These records do not establish chair count or visit volume.'


def fact(row):
    return dict(kind='technology', tags=['equipment'], scope='office', date=row['checked'][:10],
                text=describe(row), link=reference(row['facility']))


def eligible(facts, overrides):
    """Retain priority for manual edits, withdrawals and specific clinical observations."""
    blocked = {'facility', 'technology', 'contact'}
    return (not blocked & overrides
            and all(n['kind'] not in blocked or n['tags'] == ['equipment'] for n in facts))


def write(out, today, *, offline=False):
    """Create an inspectable proposal only. No journal, contact or live changes."""
    offices = sources.load(out / 'edition.json')['offices']
    state = out / 'equipment/state.jsonl'
    if not offline:
        collect(state, offices)
    data = index(sources.lines(state))
    matches = Matching(offices, sources.lines(out / 'iema.jsonl'), today)
    edits = notes.latest(sources.lines(notes.JOURNAL), today)
    reasons, accepted, reviews = Counter(), [], []
    for o in offices:
        fid = o.get('facility')
        if not fid:
            reasons['no_facility'] += 1
            continue
        row = data.get(fid)
        why = 'not_checked' if not row else matches.exclude(o, row)
        overridden = {t for t in ('contact', 'technology', 'facility') if (o['id'], t) in edits}
        if not why and not eligible(o.get('profile', {}).get('notes', []), overridden):
            why = 'other_note'
        reasons[why or 'candidate'] += 1
        if not why:
            item = dict(id=o['id'], bind=notes.binding(o), **row)
            check(item, bound=True)
            notes.check_public(fact(item), today)
            accepted.append(item)
        reviews.append(dict(id=o['id'], facility=fid, disposition=why or 'candidate',
                            text='' if why else describe(row)))
    for name, records in [('proposed', accepted), ('review', reviews)]:
        dest = state.with_name(name + '.jsonl')
        temp = dest.with_suffix('.tmp')
        with temp.open('w') as stream:
            for rec in sorted(records, key=lambda i: i['id']):
                sources.emit(stream, rec)
        temp.replace(dest)
    print('Equipment review', dict(reasons))
    print('Private proposal in', state.parent, '• inspect before selecting any records.')
