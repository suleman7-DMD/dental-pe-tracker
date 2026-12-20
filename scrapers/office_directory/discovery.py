"""Private leads for offices missing from the directory, using the existing cache only.

A branch in a footer can be absent from every issuer and registry. Extract a
street, postal code and phone from the visible page, then cross-check the full
contact using the same rules as the office resolver. Never publish these leads.
"""
from __future__ import annotations

import re
from collections import defaultdict
from urllib.parse import quote_plus

from scrapers.office_census_address import SUFFIXES
from .evidence import RESTRICTED, SPECIALIST_SITE, SPECIALTY, matching_phones, relevant_notice, visible_contact
from .identity import compact, compatible, parse, phone, tel
from .resolve import city_name, signature
from .sites import PHONE, ZIP, domain
from .sources import emit

# "St Charles" occurs as both a city and the name of a road. In either case
# the St is part of the proper name, including immediately after "Main St".
_END = '|'.join(r'st(?!\.?\s+charles\b)' if s == 'st' else re.escape(s)
                for s in sorted(set(SUFFIXES) - {'route', 'rte', 'rt'}, key=lambda v: (-len(v), v)))
_GRID = re.compile(r'(?<![a-z0-9#./:-])(\d{1,2})\s+(north|south|east|west)\s+(\d{3,4})\b', re.I)
_SPLIT_DIGIT = re.compile(r'(?<![a-z0-9#./:-])[1-9]\s+$', re.I)
_STREET = re.compile(
    r"(?<![a-z0-9#./:-])(?P<street>(?:\d{1,2}\s*[NSWE]\.?\s*\d{3,4}|[1-9]\d{0,4}[a-z]?)\s+"
    r"(?:(?:(?:[a-z][a-z-]{0,21}|\d{1,3}(?:st|nd|rd|th))\.?\s+){1,5}?(?:" + _END + r")"
    r"(?!\s+(?:" + _END + r")\b)|"
    r"(?:(?:[nsew]|state|il)\.?\s+){0,2}(?:rte?|route|us)\.?\s*-?\s*\d{1,3}))\b"
    r"(?:[.,\s]+(?:ste|suite|unit|\#)\.?\s*\#?\s*(?P<unit>[a-z]?\d+[a-z]?(?:-\d+[a-z]?)?|[a-z])\b)?", re.I)
_IL = re.compile(r'[,.\s]+(?:Illinois|IL)\.?\s*,?\s*$', re.I)
_CITY = re.compile(r"[a-z][a-z .-]{1,32}", re.I)
_NOT_OFFICE = re.compile(r'\b(?:vet(?:erinary)?|animal|dental lab\w*|equipment|insurance|supply|supplies|'
                         r'technolog\w*|management|software|staffing|corporate|association|academy)\b', re.I)


def contacts(page, zips):
    if page['blocked'] or not page['dental']:
        return
    # Expand the private extractor only. Keep the evidence cache intact and
    # make sure both street detection and the local phone scan see the same grid.
    body, edits = _GRID.subn(lambda m: m[1] + m[2][0].upper() + m[3], visible_contact(page))
    if edits:
        page = {**page, 'contact': body, 'visible_only': True}
    for postcode in ZIP.finditer(body):
        code = postcode[0]
        if code not in zips:
            continue
        # A preceding phone or ZIP terminates a different branch. Use the
        # closest bounded street, with an explicit state or known local city.
        start = max(0, postcode.start() - 110)
        if start and body[start - 1].isalnum():
            while start < postcode.start() and body[start].isalnum():
                start += 1
        head = body[start:postcode.start()].split(' | ')[-1]
        head = PHONE.split(head)[-1]
        head = ZIP.split(head)[-1]
        match = list(_STREET.finditer(head))
        if not match:
            continue
        found = match[-1]
        # Formatting can separate the initial digit of a house number, e.g.
        # "1 770 1st St". Neither a list index nor a digit is safe to infer.
        # A complete occurrence elsewhere on the page is still eligible.
        if re.match(r'\d{3,4}\s', found['street']) and _SPLIT_DIGIT.search(head[:found.start()]):
            continue
        after = head[found.end():]
        city = _IL.sub('', after).strip(' ,.')
        # Some booking cards render the same city and state twice.
        if dup := re.fullmatch(r"([a-z][a-z .-]{1,32}),?\s+(?:IL|Illinois)\.?\s+\1", city, re.I):
            city = dup[1]
        if (not _CITY.fullmatch(city) or
                (not _IL.search(after) and city.casefold() != zips[code].casefold())):
            continue
        a = parse(code, found['street'], found['unit'])
        if not a.valid or a.conflict or re.search(r'\b(?:address|am|pm|reviews?|mon|today)\b', a.street):
            continue
        candidates = {p for p in matching_phones(a, page) if phone(p)}
        # Two published lines can be a fax, a call-tracking line, or different
        # practices. Skip ambiguous assignments and let the other sources resolve them.
        if len(candidates) == 1:
            yield a, city_name(city), next(iter(candidates))


def questions(res):
    by_domain = defaultdict(set)
    by_contact = defaultdict(list)
    for o in res.rows.values():
        if o['website']:
            by_domain[domain(o['website'])].add(o['id'])
    visited = set()
    e = res.e
    for pages in e.pages.values():
        for page in pages:
            if page['url'] in visited:
                continue
            visited.add(page['url'])
            for a, city, number in contacts(page, res.zips):
                if any(previous.house == a.house for _, previous in res.by_phone.get(number, [])):
                    continue
                if relevant_notice(page, a):
                    continue
                key = a.building, number
                by_contact[key].append((page, a, city))

    for (building, number), observations in sorted(by_contact.items()):
        def rank(item):
            p, address, _ = item
            return (not bool(by_domain[domain(p['url'])]), not bool(p['gp']), not address.unit,
                    len(p['zips']), len(p['url']), p['url'])
        page, a, city = min(observations, key=rank)
        key = 'office-branch-' + signature(building + '|' + number)
        if key in res.omitted or any(compatible(a, previous, matched_phone=True)
                                     for previous, _ in res.held_contacts.get(number, ())):
            continue
        x = e.proof(a, number)
        host = domain(page['url'])
        neighbors = res.office_at(a)
        if neighbors:
            # A different office can be hidden behind a mapped tenant. Keep
            # distinct units, and require tied evidence when a page supplies
            # only an alternate line at the same suite or building.
            different_unit = a.unit and all(a.unit != b.unit for _, b, _ in neighbors)
            same_site = any(k in by_domain[host] for k, _, _ in neighbors)
            if not different_unit and (same_site or not (x['facilities'] or x['gp_ids'] or x['specific'])):
                continue
        signals = [label for label, value in (
            ('known_site', by_domain[host]), ('general_care', page['gp']),
            ('facility', x['facilities']), ('dental_plan', x['gp_ids']),
            ('general_npi', x['specific']), ('business', x['leads']),
            ('repeated_address', len({p['url'] for p, _, _ in observations}) > 1)) if value]
        # A laboratory or a professional association can also mention dentistry.
        # Repeated footers by themselves provide no evidence of patient access.
        title = page['title']
        if _NOT_OFFICE.search(title) or RESTRICTED.search(title):
            continue
        if not ('known_site' in signals or 'general_care' in signals or len(signals) >= 2 and
                ('dental_plan' in signals or 'general_npi' in signals)):
            continue
        flags = []
        if neighbors:
            flags.append('shared_building')
        if x['specialty_site'] or SPECIALTY.search(title) or SPECIALIST_SITE.search(host + ' ' + title):
            flags.append('check_services')
        if e.tied('removed', a, number):
            flags.append('prior_removal')
        if len({b.unit for _, b, _ in observations if b.unit}) > 1:
            flags.append('conflicting_units')
        if res.by_phone.get(number):
            flags.append('shared_line')
        query = compact(' '.join((host, a.display, a.zip, 'IL dentist')))
        yield dict(id=key, name=None, address=a.display, city=city, zip=a.zip, phone=tel(number),
                   website=page['url'], siteTitle=compact(page['title'])[:110],
                   links=sorted({p['url'] for p, _, _ in observations}, key=lambda u: (len(u), u))[:3],
                   source='locator', signals=signals, checks=flags, search='https://www.google.com/search?q=' + quote_plus(query))


def write(out, res):
    def rank(q):
        return (bool(q['checks']), 'known_site' not in q['signals'], 'general_care' not in q['signals'],
                -len(q['signals']), q['zip'], q['id'])
    rows = sorted(questions(res), key=rank)
    with (out / 'discoveries.jsonl').open('w') as f:
        for q in rows:
            emit(f, q)
    return len(rows)
