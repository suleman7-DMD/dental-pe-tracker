"""Count distinct names a practice site presents as dentists, never payroll or FTEs.

Check names locally against Illinois dentist records to suppress unrelated
titles, other occupations and retired clinicians. Never publish a license
status, a headcount estimate or an identifiable license record. Visiting
specialists and people shared across locations may be included.
"""
from __future__ import annotations

from collections import defaultdict
import datetime as dt
import re
import unicodedata
from urllib.parse import urlsplit

from . import licenses
from .decisions import fingerprint
from .evidence import current
from .sites import public_url
from .sources import digest, dump, emit, lines, load, now

OMIT = re.compile(r'\b(?:retired|in memory|passed|retiring|legacy|memorial|emeritus|former|tribute|'
                  r'thank you|hygienist|in memoriam|founder|departed|obituary|farewell|residents?|'
                  r'previous|congratulations|from the desk of|reviews?|meet our hygienists)\b', re.I)
TITLE = {'DR', 'DDS', 'DMD', 'DOCTOR'}
OMIT_PATH = re.compile(r'\b(?:blog|reviews?|careers?|jobs?|employment|news|in-memoriam|events?)\b', re.I)
CREDENTIAL = re.compile(r'\bD\.? ?[DM]\.? ?[SD]\.?\b', re.I)
VERSION = 1


def letters(text):
    return unicodedata.normalize('NFKD', text.replace('’', "'")).encode('ascii', 'ignore').decode().upper()


def screening(registry, as_of):
    """Use a unique, unexpired general dentist license entry as a name screen.
    Specialists may hold this credential too. Never treat an unlinked name as a reversal.
    """
    active = defaultdict(set)
    for row in registry:
        if row.get('description') != licenses.DENTIST or row.get('license_status', '').upper() != 'ACTIVE':
            continue
        try:
            expiry = dt.datetime.strptime(row['expiration_date'], '%m/%d/%Y').date()
        except (KeyError, ValueError, TypeError):
            continue
        if expiry < as_of:
            continue
        pair = licenses.name(dict(first=letters(row.get('first_name') or ''), last=letters(row.get('last_name') or '')))
        if min(map(len, pair)) >= 2 and (identifier := licenses.key(row.get('license_number'))):
            active[pair].add(identifier)
    return {pair: next(iter(ids)) for pair, ids in active.items() if len(ids) == 1}


def clinician(heading, registry):
    """Require full given name and surname with a title or dental credential."""
    if OMIT.search(heading):
        return None
    words = re.findall(r"[A-Z]+(?:['-][A-Z]+)*", letters(CREDENTIAL.sub('DDS', heading)))
    hits = set()
    for i, first in enumerate(words[:-1]):
        if len(first) < 2 or first in TITLE:
            continue
        for j in range(i + 1, min(len(words), i + 4)):
            if words[j] in TITLE:
                break
            titled = i > 0 and words[i - 1] in ('DR', 'DOCTOR')
            qualified = set(words[j + 1:j + 4]).intersection(('DDS', 'DMD'))
            if not (titled or qualified):
                continue
            pair = licenses.name(dict(first=first, last=words[j]))
            if member := registry.get(pair):
                hits.add(member)
    return hits.pop() if len(hits) == 1 else None


def count(page, registry):
    if (page.get('blocked') or not page.get('dental') or not public_url(page.get('url'))
            or OMIT_PATH.search(urlsplit(page['url']).path)):
        return 0
    return len({person for heading in page.get('heads', []) if (person := clinician(heading, registry))})


def collect(out, as_of):
    path = out / 'fieldwork.jsonl'
    if not path.exists():
        return
    meta, result = out / 'rosters.meta.json', out / 'rosters.jsonl'
    expected = dict(fieldwork=digest(path), version=VERSION)
    if meta.exists() and result.exists():
        prior = load(meta)
        if (prior.get('sha256') == digest(result) and current(prior.get('completed'), as_of, 45)
                and all(prior.get(k) == v for k, v in expected.items())):
            return
    registry = screening(licenses.practitioners(), as_of)
    if len(registry) < 5000:
        raise ValueError('Incomplete name screen for practice pages')
    # Save only counts, keyed to this exact local page. No separate person table.
    temp = result.with_suffix('.partial')
    found = 0
    with temp.open('w') as f:
        for row in lines(path):
            for p in row['pages']:
                if n := count(p, registry):
                    emit(f, dict(key=fingerprint([p['url'], p['heads']]), count=n))
                    found += 1
    temp.replace(result)
    dump(meta, dict(**expected, completed=now(), source=licenses.CREDIT, license='ODbL', rows=found,
                    sha256=digest(result)))
    print('Practice pages with dentist names', found, flush=True)


def choose(local, pages, paths, counts, date):
    """One page only. Never add together names across URLs or send a sibling's page as evidence."""
    if not counts:
        return
    eligible = []
    for p in pages:
        if not p.get('heads'):
            continue
        n = counts.get(fingerprint([p['url'], p['heads']]))
        if not n:
            continue
        team = p['url'] == paths.get('team')
        here = p in local
        if (not here and not team) or (not here and n < 2):
            continue
        if not here and len(p.get('zips', [])) == 1:
            # On a shared site this may be an individual location's page.
            continue
        eligible.append((not here, -n, not team, len(p['url']), p['url']))
    if eligible:
        group, neg, _, _, link = min(eligible)
        return dict(count=-neg, date=date, link=link, scope='practice' if group else 'office')
