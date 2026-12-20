"""Dated public observations, bound to a particular contact. Research snippets stay local."""
from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
import re
import tempfile

from .decisions import IDENTIFIER, fingerprint, require_text
from .evidence import current
from .identity import compact, phone, site
from .sites import PERMIT_PREFIX, domain, public_url
from .sources import FACILITIES, ROOT, digest, emit, lines, load

JOURNAL = ROOT / 'directory/notes.jsonl'
# Only practiced, sourceable observations. No inferred revenue, patient mix, ownership tiers or ratings.
TAGS = {
    'contact': {'confirm_address', 'confirm_entrance', 'confirm_suite', 'confirm_name', 'confirm_branch'},
    'payment': {'fee_for_service', 'out_of_network', 'insurance_free', 'ppo', 'hmo', 'no_hmo',
                'medicaid', 'kids_medicaid', 'adult_medicaid', 'no_medicaid', 'no_adult_medicaid',
                'medicare', 'medicare_advantage', 'delta_ppo', 'delta_premier', 'dmo', 'nonparticipant',
                'self_pay', 'claims', 'network', 'payment_policy'},
    'access': {'membership', 'sliding_fee', 'discount', 'financing', 'community', 'eligibility'},
    'team': {'solo', 'dentist_owned', 'independent', 'family_owned', 'private', 'group',
             'multi_dentist', 'owner_associate', 'single_site', 'multi_site', 'multispecialty', 'team'},
    'affiliation': {'affiliation', 'fqhc', 'fqhc_look_alike', 'community_clinic',
                    'dso', 'local_brand', 'national_brand', 'multi_site', 'dentist_owned_group'},
    'history': {'opened', 'moved', 'renamed', 'transition', 'history', 'recruiting_history', 'grad_campaign'},
    'facility': {'permit'},
    'work': {'careers', 'training', 'recruitment', 'dentist_role', 'operatories', 'workload',
             'mentorship', 'new_grad', 'daily_minimum', 'partnership_path'},
    'language': {'spanish', 'polish', 'arabic', 'russian', 'chinese', 'korean', 'multilingual', 'language'},
    'hours': {'saturday', 'sunday', 'evening', 'weekend', 'hours'},
    'care': {'walk_ins', 'emergency', 'new_patients', 'special_needs', 'care'},
    'technology': {'in_house_lab', 'same_day', 'cerec', 'cbct', 'itero', 'digital', 'equipment'},
}
TOPICS = {'payment': ('payments', 'plans', 'public'), 'access': ('club', 'public'), 'team': ('team',),
          'history': ('history',), 'work': ('careers',), 'language': ('language',), 'hours': ('hours',),
          'care': ('patients',), 'technology': ('tech',)}
# A new year changes the relevance of benefit participation and hiring much faster than a founding date.
MAX_AGE = {'payment': 120, 'access': 180, 'care': 90, 'work': 60, 'hours': 120, 'history': 730,
           'facility': 730, 'affiliation': 180}
SCOPES = {'office', 'practice'}
PUBLIC = {'kind', 'tags', 'link', 'date', 'scope', 'text'}
BASE = {'id', 'kind', 'bind', 'date', 'supersedes'}
DISPUTES = ({'hmo', 'no_hmo'}, {'no_medicaid', 'medicaid'}, {'no_medicaid', 'kids_medicaid'},
            {'adult_medicaid', 'no_medicaid'}, {'adult_medicaid', 'no_adult_medicaid'},
            {'medicaid', 'no_adult_medicaid'},
            {'multi_dentist', 'solo'}, {'single_site', 'multi_site'}, {'national_brand', 'local_brand'},
            {'insurance_free', 'network'}, {'network', 'out_of_network'})
REQUIRES = {
    'owner_associate': {'multi_dentist'}, 'dentist_role': {'recruitment'},
    'grad_campaign': {'recruiting_history'},
    'mentorship': {'training'}, 'new_grad': {'dentist_role'}, 'daily_minimum': {'dentist_role'},
    'delta_ppo': {'ppo'}, 'medicare_advantage': {'medicare'},
    'local_brand': {'dso'}, 'dso': {'affiliation'},
    'dentist_owned_group': {'affiliation', 'multi_site'},
    'fqhc_look_alike': {'fqhc'}, 'fqhc': {'community_clinic'},
}
OFFICE_ONLY = {'owner_associate', 'dentist_role', 'operatories', 'workload', 'fqhc', 'dentist_owned_group',
               'equipment', 'new_grad', 'daily_minimum', 'recruiting_history'}
# These labels require a person to check the profession, offer or product, not a keyword hit.
REVIEW_ONLY = {'mentorship', 'partnership_path', 'delta_ppo', 'delta_premier', 'dmo', 'medicare_advantage'}
SITE_ID = re.compile(r'\bBPS-(?:H80|LAL)-[0-9]{6}\b')


def binding(office):
    """Prevent a note from following a re-used ID through a sale, site change or move."""
    a = site(office)
    return fingerprint(dict(id=office['id'], name=compact(office['name']).casefold(), site=a.building,
                            unit=a.unit, phone=phone(office['phone']),
                            host=domain(office['website']) if office.get('website') else ''))[:24]


def valid_date(value, today):
    try:
        date = dt.date.fromisoformat(value)
        return value == date.isoformat() and date <= today
    except (ValueError, TypeError):
        return False


def check_public(fact, today):
    if not isinstance(fact, dict) or set(fact) != PUBLIC | ({'method'} if fact.get('method') == 'website' else set()):
        raise ValueError('Unexpected note fields')
    tags, kind = fact['tags'], fact['kind']
    if (not isinstance(kind, str) or kind not in TAGS or not isinstance(tags, list) or not tags
            or any(not isinstance(tag, str) or tag not in TAGS[kind] for tag in tags)
            or len(set(tags)) != len(tags) or any(pair <= set(tags) for pair in DISPUTES)):
        raise ValueError('Use compatible labels for the selected topic')
    if not isinstance(fact['scope'], str) or fact['scope'] not in SCOPES:
        raise ValueError('Choose office or practice scope')
    if any(not REQUIRES.get(t, set()).issubset(tags) for t in tags):
        raise ValueError('Missing supporting label for this claim')
    if set(tags) & OFFICE_ONLY and (fact['scope'] != 'office' or fact.get('method')):
        raise ValueError('Use an individually reviewed office for site-specific claims')
    if set(tags) & REVIEW_ONLY and fact.get('method'):
        raise ValueError('Review specific plan and career claims before use')
    if 'partnership_path' in tags and not {'careers', 'dentist_role'}.intersection(tags):
        raise ValueError('A dentist career path needs a careers page or dentist role')
    if kind == 'contact' and (fact['scope'] != 'office' or fact.get('method')):
        raise ValueError('Contact cautions require an individual review of one office')
    if not public_url(fact['link']) or not valid_date(fact['date'], today):
        raise ValueError('A dated public reference is required')
    if fact['link'].startswith(PERMIT_PREFIX) != (kind == 'facility') or (
            kind == 'facility' and fact['scope'] != 'office'):
        raise ValueError('Permit notes are site-specific and must cite the city record')
    if 'equipment' in tags and (tags != ['equipment'] or not re.fullmatch(
            re.escape(FACILITIES) + r'Facility\?facilityId=[0-9]{7}', fact['link'])):
        raise ValueError('Equipment summaries require the exact Illinois facility reference')
    text = fact['text']
    if (not require_text(text, 360) or text != text.strip() or re.search(
            r'https?://|www\.|[\w+-]@[\w.-]+\.|<[^>]+>|\b(?:medicaid mill|payer mix|patient mix|'
            r'high.volume office|verified solo|likely solo|insurance mill)\b', text, re.I)):
        raise ValueError('Summarize the cited observation in plain language, without personal details or speculation')
    if 'fqhc' in tags:
        sites = SITE_ID.findall(text)
        if len(sites) != 1 or sites[0].startswith('BPS-LAL-') != ('fqhc_look_alike' in tags):
            raise ValueError('Identify the reviewed HRSA service site and distinguish look-alikes')


def public(row):
    return {k: row[k] for k in sorted(PUBLIC) if k in row}


def latest(history, today):
    notes = {}
    for i, row in enumerate(history, 1):
        try:
            if (not isinstance(row, dict) or not isinstance(row.get('id'), str)
                    or not IDENTIFIER.fullmatch(row['id']) or not isinstance(row.get('kind'), str)
                    or row.get('kind') not in TAGS or not isinstance(row.get('bind'), str)
                    or not re.fullmatch('[0-9a-f]{24}', row['bind']) or not valid_date(row.get('date'), today)):
                raise ValueError('Missing office identity, topic, date or contact fingerprint')
            key = row['id'], row['kind']
            before = notes.get(key)
            if (row.get('supersedes') != (fingerprint(before) if before else None)
                    or (before and row['date'] < before['date'])):
                raise ValueError('Outdated note draft. Refresh it before applying a change.')
            if row.get('withdraw') is True:
                if not before or row.keys() - BASE - {'withdraw'}:
                    raise ValueError('Only an existing note can be withdrawn')
            else:
                if row.keys() - BASE - PUBLIC:
                    raise ValueError('Unexpected fields')
                check_public(public(row), today)
                if 'equipment' in row['tags']:
                    raise ValueError('Use the verified equipment file for equipment counts')
            notes[key] = row
        except ValueError as exc:
            raise ValueError(f'Note line {i}: {exc}') from exc
    return notes


def usable(row, office, today):
    return (not row.get('withdraw') and row['bind'] == binding(office)
            and current(row['date'], today, MAX_AGE.get(row['kind'], 365)))


def active(office, index, today):
    return [public(row) for kind in TAGS
            if (row := index.get((office['id'], kind))) and usable(row, office, today)]


def review_queue(office, source, index, today):
    """No model calls. One packet per contact with topical, on-page evidence for later review."""
    previous = {k: row for k in TAGS if (row := index.get((office['id'], k)))}
    todo = set()
    pages = []
    if source:
        for page in source['pages']:
            if page.get('blocked') or not page.get('dental') or not public_url(page.get('url')):
                continue
            topics = {k: texts for k, texts in page.get('topics', {}).items() if texts}
            if topics:
                pages.append(dict(url=page['url'], topics=topics))
                todo.update(k for k, keys in TOPICS.items() if topics.keys() & set(keys))
    stale = {k for k, row in previous.items() if not row.get('withdraw') and not usable(row, office, today)}
    pending = sorted((todo - previous.keys()) | stale)
    derived = {f['kind']: f['text'] for f in office.get('profile', {}).get('notes', []) if f.get('method')}
    return dict(id=office['id'], bind=binding(office), name=office['name'], zip=office['zip'],
                address=office['address'], phone=office['phone'], website=office.get('website'),
                pending=pending, stale=sorted(stale), derived=derived, pages=pages)


def show(out, today, kind, limit=5, zipcode=None, key=None, target=None, journal=JOURNAL):
    if target and kind not in TAGS:
        raise ValueError('Choose one note topic for a draft')
    tasks = []
    for packet in lines(out / 'profile-research.jsonl'):
        if key and packet['id'] != key or zipcode and packet['zip'] != zipcode:
            continue
        if not key and (not packet['pending'] or kind != 'all' and kind not in packet['pending']):
            continue
        tasks.append(packet)
    tasks.sort(key=lambda x: (not x['stale'], kind in x.get('derived', {}),
                              'payment' not in x['pending'], -len(x['pending']), x['zip'], x['id']))
    if not tasks:
        print('No matching practice notes in this run.')
        return
    previous = latest(lines(journal), today) if journal.exists() else {}
    drafts = []
    for task in tasks[:limit]:
        print(f"{task['id']}  {task['name']}  {task['address']}  {task['zip']}  {task['phone']}")
        print('  Available to review', ', '.join(task['pending']) or 'none')
        if kind in task.get('derived', {}):
            print('  Website summary', task['derived'][kind])
        topics = set(TOPICS.get(kind, ('payments', 'public', 'history', 'team')))
        choices = []
        for page in task['pages']:
            for topic, texts in page['topics'].items():
                if topic in topics:
                    choices.append((page['url'], texts[0]))
        for url, text in choices[:4]:
            print(' ', url, '\n   ', text[:410])
        if target:
            draft = dict(id=task['id'], bind=task['bind'], date=today.isoformat(), kind=kind,
                         link=choices[0][0] if choices else task.get('website'), scope='', tags=[], text='')
            if old := previous.get((task['id'], kind)):
                draft['supersedes'] = fingerprint(old)
                print('  Previous note', old.get('text', 'withdrawn'))
            drafts.append(draft)
    if target:
        with target.open('x') as f:
            for draft in drafts:
                emit(f, draft)
        print('Private drafts', target, '• allowed labels', ', '.join(sorted(TAGS[kind])))


def apply(out, batch, today, preview=False, journal=JOURNAL):
    """Validate every proposed fact against this edition and its live predecessor."""
    snapshot = load(out / 'edition.json')
    existing = {o['id']: o for o in snapshot['offices']}
    version = digest(journal) if journal.exists() else None
    before = list(lines(journal)) if version else []
    changes = list(lines(batch))
    if not changes:
        raise ValueError('No notes to apply')
    latest(before + changes, today)
    for row in changes:
        office = existing.get(row['id'])
        if not office or row['bind'] != binding(office) or not current(
                row['date'], today, MAX_AGE.get(row['kind'], 365)):
            raise ValueError('Stale source or practice changed. Request a fresh draft for ' + row['id'])
    from .release import build
    with tempfile.TemporaryDirectory(dir=journal.parent) as tmp:
        staged = Path(tmp) / 'staged.jsonl'
        with staged.open('w') as f:
            for row in before + changes:
                emit(f, row)
            f.flush()
            os.fsync(f.fileno())
        new = build(out, today, observations=staged, write=False)
        updated = {o['id']: o for o in new['offices']}
        for row in changes:
            if row['id'] not in updated or row['bind'] != binding(updated[row['id']]):
                raise ValueError('Rebuild first. Office changed for ' + row['id'])
        print(f'Validated {len(changes)} sourced notes.')
        if preview:
            return
        if (digest(journal) if journal.exists() else None) != version:
            raise ValueError('Note history was updated while checking these edits')
        staged.chmod(0o644)
        staged.replace(journal)
