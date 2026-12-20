"""Batch review, validation and append-only history for a locally controlled directory."""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from .evidence import DIRECTORY_DOMAIN
from .identity import phone, site
from .sites import domain, normalize, public_url
from .sources import ROOT, digest, emit, lines, load

JOURNAL = ROOT / 'directory/reviews.jsonl'
BASE = {'id', 'date', 'action', 'note', 'links', 'supersedes'}
FIELDS = ('name', 'address', 'city', 'zip', 'phone', 'website')
OPTIONS = {'shared_booking', 'prior_removal_reviewed'}
IDENTIFIER = re.compile('[a-zA-Z0-9-]{3,100}')
NPI_PAGE = 'https://npiregistry.cms.hhs.gov/provider-view/'


def booking_evidence(row):
    """A reviewer identified a patient contact on the practice site or in a print ad."""
    url = row.get('suite_booking')
    if not public_url(url) or url not in row.get('links', ()) or not normalize(url):
        return False
    host = domain(url)
    if DIRECTORY_DOMAIN.search(host) or host.endswith(('.gov', '.state.il.us')):
        return False
    if row.get('website'):
        return url == row['website'] == normalize(url)
    return bool(re.search(r'\.pdf#page=[1-9][0-9]*$', url, re.I))


def check_neighbors(row):
    """Exceptions name specific peer offices. A flag on one listing is never sufficient."""
    if 'suite_booking' in row and not (
            row.get('independent_neighbors') and site(row).unit and booking_evidence(row)):
        raise ValueError('Missing peer, suite or cited patient booking evidence for ' + row['id'])
    if 'suite_npi' in row and not (row.get('suite_booking') and row.get('website')
                                   and isinstance(row['suite_npi'], str)
                                   and re.fullmatch(r'[0-9]{10}', row['suite_npi'])
                                   and NPI_PAGE + row['suite_npi'] in row['links']):
        raise ValueError('Missing practice site or cited shared-suite registration for ' + row['id'])
    if 'independent_neighbors' not in row:
        return
    peers = row['independent_neighbors']
    if not (isinstance(peers, list) and peers and
            all(isinstance(k, str) and IDENTIFIER.fullmatch(k) and k != row['id'] for k in peers)
            and len(peers) == len(set(peers))):
        raise ValueError('List distinct neighbor office IDs for ' + row['id'])


def fingerprint(row):
    payload = json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    return hashlib.sha256(payload).hexdigest()


def preserve_review(previous, new):
    """Keep applicable prior exceptions across edits without carrying them to a new contact."""
    if previous.get('action') != 'include' or new.get('action') != 'include':
        return
    if (site(previous), phone(previous['phone'])) != (site(new), phone(new['phone'])):
        return
    for key in ('independent_neighbors', 'prior_removal_reviewed', 'shared_booking', 'retain_legacy'):
        if key == 'retain_legacy' and previous.get('name') != new.get('name'):
            continue
        if key == 'shared_booking' and previous.get('website') != new.get('website'):
            continue
        if key in previous and key not in new:
            new[key] = previous[key]


def require_text(value, limit):
    return isinstance(value, str) and value.strip() and len(value) <= limit and value.isprintable()


def validate_decision(r, as_of):
    if not isinstance(r, dict) or not isinstance(r.get('id'), str) or not IDENTIFIER.fullmatch(r['id']):
        raise ValueError('Missing or invalid ID')
    if r.get('action') not in ('hold', 'include'):
        raise ValueError('Choose include or hold after review')
    try:
        day = dt.date.fromisoformat(r['date'])
        if day > as_of or r['date'] != day.isoformat():
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError('Expected a non-future YYYY-MM-DD date') from None
    if not require_text(r.get('note'), 650):
        raise ValueError('Add a short public explanation')
    urls = r.get('links')
    if not (isinstance(urls, list) and 1 <= len(urls) <= 10 and all(public_url(url) for url in urls)):
        raise ValueError('Add public HTTPS evidence links')
    if r['action'] == 'include':
        if r.keys() - BASE - set(FIELDS) - OPTIONS - {'independent_neighbors', 'suite_booking', 'suite_npi', 'retain_legacy'}:
            raise ValueError('Unexpected office fields')
        if 'retain_legacy' in r and not (
                re.fullmatch(r'iema-[0-9]{7}', r['id']) and isinstance(r['retain_legacy'], str)
                and re.fullmatch(r'[a-f0-9]{16}', r['retain_legacy'])
                and not r.get('shared_booking') and not r.get('independent_neighbors')):
            raise ValueError('Only a single matched facility can retain an old office link')
        check_neighbors(r)
        if not all(require_text(r.get(field), 200) for field in FIELDS[:-1]):
            raise ValueError('Missing public identity, address, city, ZIP or number')
        a = site(r)
        if not phone(r.get('phone')) or not a.valid or a.conflict or r['zip'] != a.zip:
            raise ValueError('Incomplete contact or ambiguous suite')
        website = r.get('website')
        if website is not None and (website not in urls or not normalize(website)):
            raise ValueError('The website must be a cited practice page')
        if any(type(r.get(k)) is not bool for k in OPTIONS & r.keys()):
            raise ValueError('Review overrides must be true or false')
    elif r.keys() - BASE - {'match'} or ('match' in r and not (
            isinstance(r['match'], str) and IDENTIFIER.fullmatch(r['match']) and r['match'] != r['id'])):
        raise ValueError('A hold needs only a reason, sources, and optionally a different matching ID')


def latest(history, as_of):
    result = {}
    for i, r in enumerate(history, 1):
        try:
            validate_decision(r, as_of)
            previous = result.get(r['id'])
            supersedes = r.get('supersedes')
            if supersedes and (not previous or fingerprint(previous) != supersedes):
                raise ValueError('Stale supersession reference')
            if previous and (r['date'] < previous['date'] or (r['date'] == previous['date'] and not supersedes)):
                raise ValueError('Revisions must be dated in order and identify any same-day predecessor')
            result[r['id']] = r
        except ValueError as exc:
            raise ValueError(f'Review line {i}: {exc}') from exc
    return result


def draft(tasks, path, today, journal=JOURNAL):
    """Keep provisional personal contacts in the private workspace until a reviewer confirms them."""
    previous = latest(lines(journal), today)
    if not tasks:
        raise ValueError('No matching items to draft')
    with path.open('x') as f:
        for task in tasks:
            item = dict(id=task['id'], date=today.isoformat(), action='research', note='', links=[])
            if old := previous.get(item['id']):
                item['supersedes'] = fingerprint(old)
            for field in FIELDS:
                item[field] = task.get(field)
            emit(f, item)
    print(f'Prepared {len(tasks)} private drafts at {path}. No changes applied.')


def proposals(batch, before, known, today, basis=None):
    index = latest(before, today)
    seen = set()
    result = []
    for i, item in enumerate(batch, 1):
        try:
            if not isinstance(item, dict):
                raise ValueError('Expected one object per line')
            r = item.copy()
            if 'basis' in r and (not basis or r.pop('basis') != basis):
                raise ValueError('These decisions came from another directory edition. Check the selected run.')
            if r.get('action') == 'hold':
                for field in FIELDS:
                    r.pop(field, None)
            validate_decision(r, today)
            k = r['id']
            if k in seen:
                raise ValueError('Repeated decision for ' + k)
            if k not in known and k not in index and not (
                    r['action'] == 'include' and re.fullmatch(r'office-[a-z0-9][a-z0-9-]{3,80}', k)):
                raise ValueError('Unknown ID. Use a research or office ID, or office-<slug> for a discovery.')
            if (today - dt.date.fromisoformat(r['date'])).days > 365:
                raise ValueError('Evidence needs a current check')
            if k in index and r.get('supersedes') != fingerprint(index[k]):
                raise ValueError('Decision already exists. Obtain a current draft before superseding it.')
            if r['action'] == 'include':
                if k in index:
                    preserve_review(index[k], r)
                    validate_decision(r, today)
                r['phone'] = phone(r['phone'])
            seen.add(k)
            result.append(r)
        except ValueError as exc:
            raise ValueError(f'Changes line {i}: {exc}') from exc
    if not result:
        raise ValueError('No decisions to apply')
    latest(before + result, today)
    return result


@contextlib.contextmanager
def exclusive():
    # One process per checkout can amend the journal or prepare a publication.
    import fcntl
    lock = ROOT / 'data/office_directory/.review.lock'
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open('a') as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        yield


def apply(out, batch, today, preview=False, journal=JOURNAL):
    """Rebuild against the entire proposed journal BEFORE swapping the file."""
    from .release import build
    from .store import encode
    snapshot = load(out / 'edition.json')
    known = {r['id'] for r in snapshot['offices'] + snapshot['review']}
    if (out / 'discoveries.jsonl').is_file():
        known.update(r['id'] for r in lines(out / 'discoveries.jsonl'))
    version = digest(journal)
    changes = proposals(lines(batch), list(lines(journal)), known, today, encode(snapshot)[0])
    with tempfile.TemporaryDirectory(dir=journal.parent) as tmp:
        staged = Path(tmp) / 'next.jsonl'
        previous = journal.read_bytes()
        with staged.open('w') as f:
            f.write(previous.decode())
            if previous and not previous.endswith(b'\n'):
                f.write('\n')
            for r in changes:
                emit(f, r)
            f.flush()
            os.fsync(f.fileno())
        bundle = build(out, today, reviews=staged, write=False)
        published = {o['id'] for o in bundle['offices']}
        for r in changes:
            if ((r['action'] == 'include') != (r['id'] in published) or
                    (r.get('match') and r['match'] not in published)):
                raise ValueError('Proposed action conflicts with edition for ' + r['id'])
        print(f"Validated {len(changes)} decisions. Watched market: {snapshot['market']['total']} → "
              f"{bundle['market']['total']}.")
        if preview:
            print('Preview only. No files or live records changed.')
            return
        if digest(journal) != version:
            raise ValueError('Review history changed during validation. Refresh drafts and retry.')
        staged.chmod(journal.stat().st_mode & 0o777)
        staged.replace(journal)
        print(f'Appended {len(changes)} decisions to {journal.name}.')
