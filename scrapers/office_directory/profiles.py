"""Evidence per resolved office, never a way to admit offices or promote their confidence."""
from __future__ import annotations

from collections import Counter, defaultdict
import datetime as dt
import re
from urllib.parse import urlsplit

from . import children, equipment, exchange, notes, rosters, site_features
from .evidence import contact_matches, current, relevant_notice
from .identity import compact, compatible, phone, site
from .sites import domain, public_url, withheld
from .sources import NETWORKS, ROOT, digest, emit, lines, load

PLANS = {
    **{k: (name, 'exchange') for k, name in exchange.LABEL.items()},
    'bcbsil': ('BCBS Illinois dental', 'network'),
    'dominion': ('Dominion National dental', 'network'),
    'healthspring_ppo': ('HealthSpring North Illinois PPO', 'medicare'),
    'healthspring_hmo': ('HealthSpring North Illinois HMO', 'medicare'),
    'humana_dual': ('Humana Dual Fully Integrated HMO D-SNP', 'dual'),
    'humana_horizons': ('Humana Healthy Horizons in Illinois', 'medicaid'),
    'meridian': ('Meridian Illinois', 'medicaid'),
    'ikn_aetna': ('Aetna', 'children'),
    'ikn_bcbs': ('BCBS Illinois Medicaid', 'children'),
    'ikn_countycare': ('CountyCare', 'children'),
    'ikn_hfs': ('Illinois HFS Medicaid', 'children'),
    'ikn_meridian': ('Meridian Illinois', 'children'),
    'ikn_molina': ('Molina Healthcare', 'children'),
}
MENU = {'payment', 'team', 'jobs', 'plan'}
POSTAL_HISTORY = ROOT / 'directory/postal-history.json'
FEEDS = ('bcbsil', 'dominion')
PRODUCT_HOSTS = {'humana_dual': 'assets.humana.com', 'humana_horizons': 'assets.humana.com',
                 'healthspring_hmo': 'healthspring.com', 'healthspring_ppo': 'healthspring.com',
                 'meridian': 'ilmeridian.com'}


def document_source(product, url):
    if not public_url(url) or product not in PLANS:
        return False
    if PLANS[product][1] == 'children':
        return url == children.URL
    if product in FEEDS:
        return url == NETWORKS[product]
    if product in exchange.INDEX:
        return url == exchange.INDEX[product]
    return domain(url) == PRODUCT_HOSTS[product] and not urlsplit(url).fragment


def optional(out, kind, today):
    """A crash, bad local edit or expired cache must never silently become published evidence."""
    path, meta = out / (kind + '.jsonl'), out / (kind + '.meta.json')
    if not path.is_file() and not meta.is_file():
        return None
    if not path.is_file() or not meta.is_file():
        raise ValueError('Incomplete profile input. Resume collection for ' + kind)
    info = load(meta)
    if info.get('sha256') != digest(path):
        raise ValueError('Altered profile input ' + kind)
    if not current(info.get('completed'), today, 45):
        return None
    return info


def directory_sources(e):
    out, today = e.out, e.as_of
    catalog = {}

    def register(key, product, link, date):
        if not document_source(product, link) or not re.fullmatch(r'[a-zA-Z0-9_]{1,45}', key):
            raise ValueError('Unknown plan source ' + key)
        label, kind = PLANS[product]
        catalog[key] = dict(product=product, label=label, kind=kind, link=link, date=date)

    for feed in FEEDS:
        if feed in e.plan_names:
            register(feed, feed, load(out / (feed + '.meta.json'))['source'], e.dates[feed])
    for feed in exchange.INDEX:
        data = optional(out, feed, today)
        if data and data['year'] == today.year and current(data.get('date'), today, 45):
            register(feed, feed, data['source'], data['date'])
            e.add(feed, exchange.eligible(lines(out / (feed + '.jsonl')), data['ids'], e))
    data = optional(out, 'plans', today)
    if data:
        for doc, r in data['catalog'].items():
            if current(r['date'], today, 120) and r['date'][:4] == str(today.year):
                register(doc, r['plan'], r['source'], r['date'])
        e.add('plans', (r for r in lines(out / 'plans.jsonl') if r['doc'] in catalog))
    kids = optional(out, 'children', today)
    if kids:
        for key in sorted(set(children.PLANS.values())):
            register(key, key, kids['source'], kids['completed'][:10])
        e.add('children', (r for r in lines(out / 'children.jsonl')
                           if r['plan'] in children.PLANS.values() and current(r['checked'], today, 120)))
    return catalog


def distinct_units(candidates, key, addr):
    """A provider can appear under several old suites. Avoid guessing which listing applies."""
    units = defaultdict(set)
    for r in candidates:
        if u := site(r).unit:
            units[r[key]].add(u)
    for r in candidates:
        if addr.unit or len(units[r[key]]) <= 1:
            yield r


def listings(e, addr, number, proof, catalog):
    """One per product. A listing describes this contact, not a promise of benefits."""
    chosen = {}
    for feed in FEEDS:
        if feed in catalog and proof['gp'].get(feed):
            chosen[feed] = {'ref': feed}
    for feed in exchange.INDEX:
        if feed in catalog and any(distinct_units(e.tied(feed, addr, number), 'npi', addr)):
            chosen[feed] = {'ref': feed}
    docs = distinct_units(e.tied('plans', addr, number), 'doc', addr)
    for r in docs:
        key = r['doc']
        item = catalog[key]
        chosen.setdefault(item['product'], dict(ref=key, page=r['page']))
    kids = distinct_units(e.tied('children', addr, number), 'plan', addr)
    for r in kids:
        key = r['plan']
        if key not in chosen or chosen[key]['checked'] < r['checked']:
            chosen[key] = dict(ref=key, checked=r['checked'])
    return [chosen[k] for k in sorted(chosen)]


def previous_zips(rows, as_of, history):
    """Recover navigation and listing leads for reviewed postal changes only.

    Keep previous ZIPs out of identity resolution, confidence, staffing and the
    independent benchmark. A new name or unit requires a fresh review.
    """
    offices = {r['id']: r for r in rows}
    result, seen = {}, set()
    for item in history:
        key, old, new = item['id'], item['previousZip'], item['zip']
        if (key in seen or not re.fullmatch(r'[a-f0-9]{24}', item['bind'])
                or old == new or not all(re.fullmatch(r'[0-9]{5}', z) for z in (old, new))
                or not public_url(item['link']) or not item['note'].strip()
                or not notes.valid_date(item['date'], as_of)):
            raise ValueError('Invalid postal review for ' + key)
        seen.add(key)
        row = offices.get(key)
        if (not row or row.get('rule') != 'manual' or row['zip'] != new or notes.binding(row) != item['bind']
                or not current(item['date'], as_of, 365)):
            continue
        prior = site(dict(row, zip=old))
        if any(r['zip'] == old and phone(r['phone']) == phone(row['phone'])
               and compatible(prior, site(r), matched_phone=True) for r in rows):
            continue
        result[key] = old
    return result


def with_postal_history(row, previous, e, catalog, source, siblings, matches, paths):
    """Use the original phone and unit predicates. A current product wins a tie."""
    prior = dict(row, zip=previous)
    addr, number = site(prior), phone(prior['phone'])
    found = listings(e, addr, number, e.proof(addr, number), catalog)
    products = {catalog[m['ref']]['product'] for m in matches}
    combined = list(matches)
    for match in found:
        key = match['ref']
        if catalog[key]['product'] in products:
            continue
        if key in FEEDS:
            # Include the feed date for this additional directory reference.
            # This runs only on already admitted, manually reviewed offices.
            row['sources'].setdefault(key, catalog[key]['date'])
        combined.append(match)
    _, menus, pages = context(prior, source, siblings)
    if menus and any(contact_matches(addr, number, p) for p in pages):
        paths = {**menus, **paths}
    return sorted(combined, key=lambda m: catalog[m['ref']]['product']), paths


def listed_dentists(e, proof):
    """Count people, not plan entries. Require a general dentist at this contact in both
    NPPES and a current plan, with a positive Illinois license match. No headcount claim.
    """
    npis = proof['specific'] & proof['gp_ids']
    result = {}
    for r in sorted(proof['nppes'], key=lambda t: t['npi']):
        npi = r['npi']
        first, last = compact(r['first']), compact(r['last'])
        if (r['org'] or npi not in npis or e.license_checks.get(npi) != 'active' or
                not first or not last or not re.fullmatch(r'\d{10}', npi)):
            continue
        person = (first.casefold().split()[0], last.casefold())
        result.setdefault(person, npi)
    return sorted(result.values())


def web_sources(e):
    if not optional(e.out, 'fieldwork', e.as_of):
        return {}
    sources = {}
    for r in lines(e.out / 'fieldwork.jsonl'):
        if current(r['fetched'], e.as_of, 45) and r['pages']:
            sources[r['host']] = r
    return sources


def canonical(url):
    return urlsplit(url).path.rstrip('/').casefold()


def context(row, source, siblings):
    """Group navigation is useful. Branch-specific observations require the office contact."""
    if not source or not row.get('website'):
        return [], {}, []
    a, n = site(row), phone(row['phone'])
    eligible = [p for p in source['pages'] if p.get('dental') and not p.get('blocked') and public_url(p['url'])
                and not withheld(p['url']) and domain(p['url']) == domain(row['website']) and not relevant_notice(p, a)]
    if not eligible:
        return [], {}, []
    pages = {canonical(p['url']): p for p in eligible}
    matched = [p for p in eligible if contact_matches(a, n, p)]
    linked = any(n in p['phones'] and (not p['zips'] or a.zip in p['zips']) for p in eligible)
    if not linked:
        return [], {}, []
    paths = {}
    for p in sorted(eligible, key=lambda p: (p not in matched, p['url'] != row['website'], len(p['url']))):
        for k, url in p.get('menus', {}).items():
            if k not in MENU or not public_url(url) or domain(url) != source['host']:
                continue
            target = pages.get(canonical(url))
            if not target or not canonical(url):
                continue
            if k == 'jobs' and not target['topics'].get('careers'):
                continue
            if k == 'payment' and not target['topics'].keys() & {'payments', 'plans', 'public'}:
                continue
            if k == 'team' and not target.get('heads'):
                continue
            if k == 'plan' and not target['topics'].get('club'):
                continue
            paths.setdefault(k, target['url'])
    zips = {z for p in eligible for z in p.get('zips', [])}
    # Fail closed on a shared website or another advertised location.
    single = (siblings == 1 and not (zips - {a.zip}) and
              not any(len(set(p['phones'])) >= 3 for p in eligible))
    if single and (matched or row['grade'] == 'direct'):
        local = [p for p in eligible if not p['phones'] or n in p['phones']]
    else:
        local = [p for p in matched if set(p['phones']) == {n} and set(p['zips']) == {a.zip}
                 and canonical(p['url']) == canonical(row['website']) and canonical(p['url'])]
    return local, paths, eligible


def enrich(e, rows, write=False, observations=None, hosts=None):
    catalog = directory_sources(e)
    previous = previous_zips(rows, e.as_of, load(POSTAL_HISTORY))
    if hosts is None:
        hosts = web_sources(e)
    screen = optional(e.out, 'rosters', e.as_of)
    counts = {}
    if (hosts and screen and screen.get('version') == rosters.VERSION
            and screen.get('fieldwork') == load(e.out / 'fieldwork.meta.json')['sha256']):
        counts = {item['key']: item['count'] for item in lines(e.out / 'rosters.jsonl')}
    journal = observations or notes.JOURNAL
    index = notes.latest(lines(journal), e.as_of) if journal.is_file() else {}
    devices = equipment.index(lines(equipment.LEDGER), bound=True) if equipment.LEDGER.is_file() else {}
    matching = equipment.Matching(rows, e.all_facilities, e.as_of) if devices and hasattr(e, 'all_facilities') else None
    siblings = Counter(domain(r['website']) for r in rows if r.get('website'))
    packets = []
    for r in rows:
        a, n = site(r), phone(r['phone'])
        proof = e.proof(a, n)
        profile = {}
        matches = listings(e, a, n, proof, catalog)
        if people := listed_dentists(e, proof):
            profile['dentists'] = people
        host = domain(r['website']) if r.get('website') else None
        source = hosts.get(host)
        local, paths, pages = context(r, source, siblings[host])
        if pages and (people := rosters.choose(local, pages, paths, counts, source['fetched'][:10])):
            profile['roster'] = people
        if r['id'] in previous:
            matches, paths = with_postal_history(r, previous[r['id']], e, catalog, source,
                                                 siblings[host], matches, paths)
        if matches:
            profile['listings'] = matches
        if paths:
            profile['resources'] = dict(date=source['fetched'][:10], links=paths)
        facts = notes.active(r, index, e.as_of)
        overrides = {k for k in notes.TAGS if (r['id'], k) in index}
        if local:
            # Keep edits and withdrawals authoritative. An expired note goes
            # back to human review instead of acquiring a fresh check date.
            facts.extend(site_features.extract(local, source['fetched'][:10], overrides))
        registration = devices.get(r.get('facility'))
        if (registration and matching and equipment.eligible(facts, overrides)
                and not matching.exclude(r, registration)):
            facts.append(equipment.fact(registration))
        if facts:
            profile['notes'] = facts
        if profile:
            r['profile'] = profile
        if write:
            packets.append(notes.review_queue(r, source, index, e.as_of))
    if write:
        with (e.out / 'profile-research.jsonl').open('w') as stream:
            for task in packets:
                emit(stream, task)
    return catalog


def check_catalog(catalog, today):
    for key, item in catalog.items():
        product = item.get('product')
        if (not re.fullmatch(r'[a-zA-Z0-9_]{1,45}', key) or not document_source(product, item.get('link'))
                or (item.get('label'), item.get('kind')) != PLANS[product]
                or not current(item.get('date'), today, 120)
                or product in exchange.INDEX and (item['date'][:4] != str(today.year)
                                                  or not current(item['date'], today, 45))):
            raise ValueError('Invalid or stale plan source ' + key)


def validate(row, catalog, today):
    data = row.get('profile', {})
    if not isinstance(data, dict) or data.keys() - {'listings', 'resources', 'dentists', 'notes', 'roster'}:
        raise ValueError('Unexpected profile data ' + row['id'])
    products = set()
    for match in data.get('listings', []):
        source = catalog.get(match.get('ref'))
        if not source or source['product'] in products:
            raise ValueError('Missing or repeated directory reference')
        products.add(source['product'])
        if source['kind'] == 'children':
            valid = set(match) == {'ref', 'checked'} and current(match.get('checked'), today, 120)
        elif source['kind'] == 'network':
            valid = set(match) == {'ref'} and source['product'] in row['sources']
        elif source['kind'] == 'exchange':
            valid = set(match) == {'ref'} and match['ref'] in exchange.INDEX
        else:
            valid = set(match) == {'ref', 'page'} and type(match.get('page')) is int and 1 <= match['page'] < 10000
        if not valid:
            raise ValueError('Invalid office directory citation ' + row['id'])
    if data.get('dentists'):
        ids = set(data['dentists'])
        if (not products.intersection(FEEDS) or len(data['dentists']) != len(ids)
                or not ids.issubset(row.get('clinicians', [])) or not all(re.fullmatch(r'[0-9]{10}', i) for i in ids)):
            raise ValueError('Invalid dentist evidence ' + row['id'])
    if 'roster' in data:
        item = data['roster']
        if (set(item) != {'date', 'link', 'count', 'scope'} or type(item['count']) is not int
                or not 1 <= item['count'] <= 60 or item['scope'] not in notes.SCOPES
                or not current(item['date'], today, 45) or not public_url(item['link'])
                or not row.get('website') or domain(item['link']) != domain(row['website'])):
            raise ValueError('Invalid team page evidence ' + row['id'])
    if 'resources' in data:
        item = data['resources']
        if (not current(item.get('date'), today, 45) or set(item) != {'date', 'links'} or not row.get('website')
                or not item.get('links') or item['links'].keys() - MENU
                or any(not public_url(url) or domain(url) != domain(row['website'])
                       for url in item['links'].values())):
            raise ValueError('Unverified patient resource ' + row['id'])
    seen = set()
    for fact in data.get('notes', []):
        notes.check_public(fact, today)
        if 'equipment' in fact['tags'] and (fact['link'] != equipment.reference(row.get('facility'))
                                            or not current(fact['date'], today, equipment.MAX_AGE)):
            raise ValueError('Stale or mismatched equipment reference ' + row['id'])
        if fact.get('method') and (not row.get('website') or domain(row['website']) != domain(fact['link'])
                                   or fact['kind'] not in site_features.EXTRACTORS or fact['scope'] != 'office'
                                   or not current(fact['date'], today, 45)):
            raise ValueError('Unverified website summary ' + row['id'])
        if fact['kind'] in seen or not current(fact['date'], today, notes.MAX_AGE.get(fact['kind'], 365)):
            raise ValueError('Stale or repeated note ' + row['id'])
        seen.add(fact['kind'])
