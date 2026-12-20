"""Contact discrepancies for operators. No match here can rename, remove, or publish an office."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache

from .evidence import SPECIALTY, address_expression, contact_matches, name_words, related, unit_label, visible_contact
from .identity import phone, site, tel
from .sites import domain, normalize
from .sources import emit

GENERIC = {'advanced', 'comprehensive', 'cosmetic', 'general', 'health', 'oral', 'practice',
           'professional', 'services', 'smile', 'smiles', 'teeth', 'tooth', 'implant'}
RECHECK = ('branch_contact', 'other_location', 'unit_conflict', 'possible_move', 'service_scope',
           'closed_listing', 'map_conflict', 'name_conflict', 'shared_phone', 'generic_name',
           'missing_unit', 'site_redirect')
LIMITED = re.compile(r'\b(?:dentures?|prosthetics?|implants?|specialists?|emergency|pediatric|'
                     r'pedodontics?|kids?|children|referral|surgery|surgical|sleep|tmj)\b', re.I)


def service_question(o, x):
    """A general dentist's credential alone cannot establish routine visits at a branch."""
    if o.get('note'):
        return False
    if not (SPECIALTY.search(o['name']) or LIMITED.search(o['name']) or x['specialty_site']):
        return False
    # A specific office may legitimately offer both. A group-wide menu or
    # a single "general dentist" in a biography is a weak indication.
    return not any(len(p['zips']) <= 1 and set(p['gp']) & {'family dentistry', 'general dentistry'} and
                   len(set(p['gp'])) > 1 for p in x['pages'])


@lru_cache(maxsize=16000)
def house_expression(house):
    """'2 South 631' and '2S631' are local grid addresses. Match whole numbers."""
    grid = re.fullmatch(r'(\d{1,2})([NSWE])(\d{3,4})', house, re.I)
    body = re.escape(house)
    if grid:
        direction = {'N': 'North', 'S': 'South', 'E': 'East', 'W': 'West'}[grid[2].upper()]
        body = grid[1] + r'\s*(?:' + direction + '|' + direction[0] + r')\.?\s*' + grid[3]
    return re.compile(r'(?<![a-z0-9])' + body + r'(?![a-z0-9])', re.I)


def address_mismatch(pages, office, number):
    """Flag a possible move, including a house-number change within the same ZIP.

    Only a page displaying the booking line and a postal address is useful here.
    Never infer a move from an alternate branch, a missing page or a naked ZIP.
    """
    candidates = [p for p in pages if p.get('dental') and not p.get('blocked') and
                  number in p['phones'] and p['zips']]
    if not candidates or any(office.zip in p['zips'] and
                             house_expression(office.house).search(visible_contact(p)) for p in candidates):
        return []
    return [p['url'] for p in candidates if office.zip not in p['zips'] or re.search(
        r'\b\d{1,6}\s+(?:[NSEW]\.?\s+)?[A-Za-z0-9.-]+[^|]{1,64}\b' + re.escape(office.zip) + r'\b',
        visible_contact(p), re.I)]


def published_units(page, office, number):
    """Extract a unit only if it belongs to this address, ZIP and phone on the visible page."""
    if not page['dental'] or page['blocked'] or number not in page['phones'] or office.zip not in page['zips']:
        return set()
    address = replace(office, unit='')
    text = visible_contact(page)
    found = set()
    for match in address_expression(address).finditer(text):
        tail = text[match.end():match.end() + 92]
        value, end = unit_label(tail)
        if not value or not re.match(r'[^0-9|]{0,45}' + office.zip + r'\b', tail[end:]):
            continue
        if contact_matches(replace(address, unit=value), number, page):
            found.add(value)
    return found


def suggested_unit(office, proof):
    """Only fill a blank for one unambiguous patient-facing site, never over a review."""
    a, n = site(office), phone(office['phone'])
    if (a.unit or office['rule'] == 'manual' or office['grade'] != 'direct' or
            not office['website'] or proof['change'] or proof['specialty_site']):
        return ''
    pages = [p for p in proof['pages'] if p.get('visible_only') and not p.get('change')]
    cited = [p for p in pages if p['url'] == office['website']]
    units = set().union(*(published_units(p, a, n) for p in cited))
    if len(units) != 1:
        return ''
    unit = next(iter(units))
    # Require actual letters or numbers, not an address designator, a range or a ZIP.
    if (not re.fullmatch(r'(?:[A-Z]|[A-Z]?\d{1,4}[A-Z]?)', unit) or
            any(published_units(p, a, n) - units for p in pages)):
        return ''
    sources = proof['facilities'] + proof['nppes'] + sum(proof['plans'].values(), [])
    if any((other := site(r)).unit and other.unit != unit for r in sources):
        return ''
    if site(dict(office, address=replace(a, unit=unit).display)) != replace(a, unit=unit):
        return ''
    return unit


def title_mismatch(office, pages, cards):
    """Prompt a brand check if a contact still works under a different name."""
    if not pages or office.get('note'):
        return False
    terms = {word for word in name_words(office['name']) - name_words(office['city']) - GENERIC
             if len(word) >= 3}
    if not terms:
        return False
    titles = [domain(p['url']) + ' ' + p['title'] + ' ' + visible_contact(p) for p in pages]
    titles.extend(c.get('name') or '' for c in cards)
    words = re.sub(r'[^a-z0-9]', '', ' '.join(titles).casefold())
    return not any(term in words for term in terms)


def rechecks(e, offices):
    """Look at matching *streets* as well as matching phones, so stale contacts can surface."""
    addresses = set()
    numbers = defaultdict(list)
    for o in offices:
        numbers[phone(o['phone'])].append(o)
        addresses.add(o['zip'])
    sites = defaultdict(dict)
    postcodes = defaultdict(dict)
    for pages in e.pages.values():
        for p in pages:
            sites[domain(p['url'])][p['url']] = p
            for z in p['zips']:
                if z in addresses:
                    postcodes[z][p['url']] = p
    for o in offices:
        a, n = site(o), phone(o['phone'])
        x = e.proof(a, n)
        urls = set()
        issues = set()
        if not name_words(o['name']) - GENERIC:
            issues.add('generic_name')
        if not o['geo']:
            issues.add('map_conflict')
        org = domain(o.get('website')) if o.get('website') else None
        # Include a contact-page URL for an operator, never raw text from a website.
        official = dict(sites.get(org, {}))
        related_pages = [p for p in e.pages.get(n, ()) if related(o['name'], p['title'])]
        for p in related_pages:
            official[p['url']] = p
        if not x['pages']:
            for p in postcodes[a.zip].values():
                if p['url'] not in official and a.house in p['contact'] and related(o['name'], p['title']):
                    official[p['url']] = p
        others = set()
        seen_here = False
        units = defaultdict(set)
        # The existing suite may be the one field blocking an otherwise exact
        # match. The domain can also be absent from the old listing.
        for p in e.pages.get(n, ()):
            for u in published_units(p, a, n):
                units[u].add(p['url'])
        if units and a.unit not in units:
            issues.add('unit_conflict' if a.unit else 'missing_unit')
            urls.update(url for links in units.values() for url in links)
        redirects = sorted(e.redirect_hosts.get(org, ())) if org and not x['pages'] else []
        if redirects:
            issues.add('site_redirect')
        for p in official.values():
            if not address_expression(a).search(visible_contact(p)):
                continue
            if a.zip in p['zips']:
                seen_here = True
            for other in p['phones']:
                if n != other and contact_matches(a, other, p):
                    others.add(other)
                    urls.add(p['url'])
        if others and not x['pages']:
            issues.add('branch_contact')
        if not x['pages'] and not seen_here and len(numbers[n]) == 1:
            different = address_mismatch(official.values(), a, n)
            if different:
                issues.add('other_location')
                urls.update(different)
        if title_mismatch(o, x['pages'], e.tied('cards', a, n)):
            issues.add('name_conflict')
            urls.update(p['url'] for p in x['pages'])
        if any(p.get('change') for p in x['pages']):
            issues.add('possible_move')
        if service_question(o, x):
            issues.add('service_scope')
            if org:
                urls.add(o['website'])
        if (len(numbers[n]) > 1 and not (x['pages'] or o.get('shared_booking'))):
            issues.add('shared_phone')
        # A conflicting public business listing can indicate a rebrand or a former
        # associate. Avoid treating it as enough evidence for a closure.
        if (not x['pages'] and not x['leads'] and any(
                r['status'] == 'permanently_closed' and related(o['name'], r['name'])
                for r in e.tied('leads', a, n))):
            issues.add('closed_listing')
        if not x['pages'] and x['leads'] and not any(related(o['name'], r['name']) for r in x['leads']):
            names = {r['name'] for r in x['leads']}
            for r in x['leads']:
                for link in r.get('websites', []):
                    if url := normalize(link):
                        urls.add(url)
            if names and not o.get('note'):
                issues.add('name_conflict')
        if issues:
            yield dict(id=o['id'], checks=sorted(issues, key=RECHECK.index), zip=a.zip, city=o['city'], address=a.display,
                       name=o['name'], phone=o['phone'], website=o.get('website'), rule=o['rule'],
                       reviewed=o['sources'].get('review'), relatedOffices=[r['id'] for r in numbers[n] if r != o],
                       alternateNumbers=[tel(number) for number in sorted(others)[:6]],
                       alternateUnits=sorted(units)[:6], redirectHosts=redirects[:4],
                       links=sorted(urls, key=lambda u: (len(u), u))[:4])


def write(out, e, offices):
    questions = sorted(rechecks(e, offices), key=lambda q: (RECHECK.index(q['checks'][0]), q['zip'], q['id']))
    with (out / 'recheck.jsonl').open('w') as f:
        for q in questions:
            emit(f, q)
    return len(questions)
