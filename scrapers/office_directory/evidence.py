"""Find positive and conflicting evidence tied to one physical office.

Registry, clinical scope, and public contact are separate questions. Neither a public
listing nor an old ownership label is treated as proof of current operation.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from functools import lru_cache
from urllib.parse import urlsplit

from scrapers.office_census_address import ALIASES, DIRECTIONALS, SUFFIXES
from .identity import GP_NETWORK, GP_TAXONOMY, compact, compatible, phone, same_building, site, unit_text
from .sites import domain, normalize, PHONE, SHUT, ZIP, withheld
from .sources import lines, load

SPECIALTY = re.compile(
    r'\b(?:orthodont\w*|ortho|periodont\w*|perio|endodont\w*|endo|oral\s+(?:& |and )?(?:maxillo\w*|surg\w*)|'
    r'maxillofacial|oms|omfs|prosthodont\w*|pediatric\w*|pedodont\w*|kids?|child(?:ren)?s?|braces|sleep apnea|'
    r'dental anesthesia|tmj|orofacial pain|implant (?:institut\w*|cent\w*)|dentures only|dental sleep|'
    r'oral[,& ]+(?:and )?(?:facial|jaw)|(?:oral|dental) surgery cent\w*|aligner experts)\b', re.I)
SPECIALIST_SITE = re.compile(
    r'orthodonti[cs]|endodonti[cs]|periodonti[cs]|pediatric dent|kids.? dent|'
    r'oral.{0,20}surg|speciali[sz]t.? in .{0,12}implant|implant.?periodont|'
    r'pediatricdent|orthopedo|(?:^|[. /-])perioimplant|dental sleep|dentures.{0,15}(?:repairs|relines)', re.I)
RESTRICTED = re.compile(
    r'\b(?:correctional|prison|detention|juvenile|county jail|mental health|youth center|'
    r'school district|(?:elementary|middle|high) school|mobile|dental (?:lab\w*|studies|supply|supplies)|'
    r'x[- ]?ray|radiology|veterinary|pet hospital|dental hygiene program|dental assistant|'
    r'training center|dental review|dentistry school|department of corrections|'
    r'developmental (?:ctr|center)|dental education|dental laboratory)\b', re.I)
DIRECTORY_DOMAIN = re.compile(
    r'(^|\.)(?:emergencydentalservice\.com|hub\.biz|placeweb\.site|edan\.io|maps\.me|placewing\.com|top-rated\.online|mapcarta\.com|'
    r'findatopdoc\.com|yellowpages\.com|dentagama\.com|dentists\.com|localdatabase\.com|'
    r'merchantcircle\.com|superpages\.com|dentistoffices\.com|dentistdirectory\.com|'
    r'healthcare4ppl\.com|manta\.com|dentalcaregenie\.com|whereorg\.com|'
    r'loc8nearme\.com|dentalclinics\.org|cylex\.us\.com|alignable\.com|reviews?\.birdeye\.com)$')
BY_TOKEN = defaultdict(set)
for word, norm in (DIRECTIONALS | SUFFIXES | ALIASES).items():
    BY_TOKEN[norm].update([word, norm])


def current(value, as_of, max_age=365):
    try:
        return 0 <= (as_of - dt.date.fromisoformat(value[:10])).days <= max_age
    except (TypeError, ValueError):
        return False


def clean_name(name):
    text = compact(name)
    if text.lower() in {'null', 'unknown', 'not available', '<unavail>', 'none', 'n/a', 'na', '-', 'unavailable'}:
        return ''
    return text


def legacy_name(r):
    return clean_name(r.get('doing_business_as')) or clean_name(r.get('practice_name'))


@lru_cache(maxsize=16000)
def name_words(value):
    return frozenset(re.findall(r'[a-z0-9]+', clean_name(value).lower())) - {
        'dr', 'dds', 'dmd', 'dd', 'd', 's', 'pc', 'corp', 'c', 'p', 'llc', 'ltd', 'pllc',
        'inc', 'and', 'the', 'a', 'of', 'at', 'dental', 'dentist', 'dentistry', 'family', 'center',
        'centers', 'care', 'group', 'associates', 'office', 'chicago', 'illinois', 'il', 'clinic'}


def related(a, b):
    x, y = name_words(a), name_words(b)
    return bool(x & y) and (min(len(x), len(y)) == 1 or len(x & y) >= 2 or
                             any(len(t) > 5 for t in x & y))


@lru_cache(maxsize=16000)
def address_expression(addr):
    def expr(tok):
        return '(?:' + '|'.join(re.escape(x) for x in sorted(BY_TOKEN.get(tok, {tok}), key=lambda x: (-len(x), x))) + ')'
    house = re.escape(addr.house)
    if m := re.fullmatch(r'(\d{1,2})([NSEW])(\d{3,4})', addr.house, re.I):
        house = m[1] + r'\s*' + m[2] + r'\.?\s*' + m[3]
    tokens = [house] + [expr(t) for t in addr.street.split()]
    if (addr.zip, addr.house, addr.street) == ('60077', '4905', 'old orchard ctr'):
        tokens[-1] = r'(?:shopping\s+)?' + tokens[-1]
    return re.compile(r'(?<![a-z0-9])' + r'[\s.,-]+'.join(tokens) + r'(?![a-z0-9])', re.I)


@lru_cache(maxsize=512)
def _clean_contact(text):
    return compact(text).replace("'", "")


def visible_contact(page):
    text = _clean_contact(page['contact'])
    if not page.get('visible_only') and page.get('cards'):
        # Compatibility with the first cache format, which prepended JSON-LD to the page's text.
        for card in page['cards']:
            addr = compact(card['address']).replace("'", "")
            if addr in text[:180] and (m := PHONE.search(text)) and ''.join(m.groups()) == card['phone']:
                start = text.index(addr)
                if start < m.start() and card['zip'] in text[start:m.start()]:
                    text = text[m.end():].lstrip()
    return text


def contact_numbers(text):
    for m in PHONE.finditer(text):
        if re.search(r'\b(?:fax|facsimile|f|fax number)[\s.:#-]*$', text[max(0, m.start()-20):m.start()], re.I):
            continue
        yield ''.join(m.groups())


_UNIT = re.compile(r'[\s.,-]*(?:suites?|ste|unit|#)\.?\s*#?\s*'
                   r'((?:[a-z]-?)?\d+[a-z]?(?:-\d+[a-z]?)?|'
                   r'[a-z]\s*&\s*[a-z]|[a-z]-[a-z]|[a-z]{1,2})\b', re.I)


def unit_label(tail):
    """A unit adjacent to the street. Keep leading zeroes and explicit ranges."""
    match = _UNIT.match(tail)
    if not match:
        return '', 0
    end = match.end()
    # A separated letter in "101 C Chicago" or "922 E, Chicago" belongs to the unit.
    if match[1].isdigit() and (letter := re.match(r'[ -]([a-z])\b', tail[end:], re.I)):
        return match[1] + letter[1].upper(), end + letter.end()
    return unit_text(re.sub(r'\s*&\s*', '-', match[1])).upper(), end


# An appointment link may repeat a short practice name beside it. Do not
# bridge a number, a card boundary, a long label or an unlabelled phrase.
_BEFORE_STREET = re.compile(r"\s+(?:schedule an appointment\s+(?:[a-z'-]{1,24}\s+){0,3})?", re.I)
_HOUSE_START = re.compile(r'(?:\d{1,5}[a-z]?|\d{1,2}[nswe]\d{3,4})\s+(?:[a-z]|[0-9]+(?:st|nd|rd|th))', re.I)


@lru_cache(maxsize=256)
def precedes_addresses(text):
    """Require a repeated phone-first layout. Never infer order from a single ambiguous pair."""
    starts = set()
    for m in PHONE.finditer(text):
        gap = _BEFORE_STREET.match(text, m.end())
        if gap and (street := _HOUSE_START.match(text, gap.end())):
            # Require the same local postal evidence as the branch matcher.
            # A copyright year and the practice name can mimic a street.
            fragment = text[street.end():street.end() + 110].split(' | ', 1)[0]
            if not ZIP.search(PHONE.split(fragment, maxsplit=1)[0]):
                continue
            # Addresses followed by phones also form pairs across cards. A
            # ZIP immediately before the first pair indicates this layout.
            # Ignore unrelated earlier ZIPs in titles and body text.
            if not starts and re.search(r'\b6[0-2]\d{3}(?:-\d{4})?\s*(?:(?:phone|tel|call):?\s*)?$',
                                        text[max(0, m.start() - 32):m.start()], re.I):
                return False
            # A single office may repeat its address beside two separate
            # lines for new and existing patients.
            starts.add(street[0].casefold())
            if len(starts) == 2:
                return True
    return False


def contact_matches(addr, tel, page):
    """An office number and its address on the same dental page. No domain-only match."""
    return bool(tel and tel in page['phones'] and tel in matching_phones(addr, page))


def matching_phones(addr, page):
    """Scan a branch directory once per address, even if the page has hundreds of phone numbers."""
    if not (addr.valid and page['phones'] and page['dental'] and not page['blocked']):
        return
    if page['zips'] and addr.zip not in page['zips']:
        return
    text = visible_contact(page)
    for m in address_expression(addr).finditer(text):
        tail = text[m.end():m.end() + 92]
        unit, _ = unit_label(tail)
        if addr.unit and unit and unit != addr.unit:
            continue
        code = ZIP.search(tail)
        if page['zips'] and (not code or code[0] != addr.zip):
            continue
        if len(page['phones']) > 1 or len(page['zips']) > 1:
            # Look forward from the office, stopping before another location. A number
            # immediately preceding this address may belong to the previous branch.
            after = re.sub(r'\s+\|\s+(?=(?:phone|tel|call)\b)', ' ', text[m.end():m.end()+190],
                           flags=re.I).split(' | ')[0]
            if code:
                after = ZIP.split(after[code.end():], maxsplit=1)[0]
            candidates = set(contact_numbers(after))
            before = text[max(0, m.start() - 90):m.start()].split(' | ')[-1]
            if page['zips'] and precedes_addresses(text):
                # In phone-first layouts the number following a ZIP belongs to the NEXT branch.
                previous = list(PHONE.finditer(before))
                candidates = set()
                if previous and _BEFORE_STREET.fullmatch(before[previous[-1].end():]):
                    n = ''.join(previous[-1].groups())
                    if n in set(contact_numbers(before)):
                        candidates.add(n)
            elif not candidates and len(page['zips']) <= 1:
                candidates = set(contact_numbers(before))
            yield from candidates.intersection(page['phones'])
        else:
            number = page['phones'][0]
            if number in contact_numbers(text) or not PHONE.search(text):
                yield number
            return


class Evidence:
    """Indexes are built once. No transitive merges via a provider, chain, domain or shared phone."""

    def __init__(self, out, as_of, facility_rows=None, plans=('bcbsil', 'dominion')):
        self.as_of = as_of
        self.out = out
        self.dates = {}
        self.inputs = {}
        self.by_house = defaultdict(lambda: defaultdict(list))
        self.by_phone = defaultdict(lambda: defaultdict(list))
        self.pages = defaultdict(list)
        self.notices = defaultdict(list)
        self.results = {}
        self.plan_names = plans
        self.status = {}
        self.redirect_hosts = defaultdict(set)
        self.all_facilities = list(facility_rows if facility_rows is not None else lines(out / 'iema.jsonl'))
        self.add('iema', [r for r in self.all_facilities if r['status'] == 'Open' and r['active'] > 0
                          and not r['mobile'] and current(r['fetched'], as_of, 120)])
        self.add('nppes', lines(out / 'nppes.jsonl'))
        # A registry row can outlive a clinician's link to the practice. Exclude a conflicting
        # provider signal, not the office or other practitioners sharing its switchboard.
        qc = out / 'idfpr.jsonl'
        self.license_checks = {r['npi']: r['signal'] for r in lines(qc)} if qc.exists() else {}
        self.suppressed = {n for n, flag in self.license_checks.items() if flag == 'recheck'}
        self.check_scope = {n for n, flag in self.license_checks.items()
                            if flag in ('specialist', 'check_scope')}
        for name in plans:
            self.add(name, [r for r in lines(out / f'{name}.jsonl') if str(as_of.year) in r['years']])
        self.add('leads', lines(out / 'leads.jsonl') if (out / 'leads.jsonl').exists() else [])
        self.add('axle', lines(out / 'axle.jsonl') if (out / 'axle.jsonl').exists() else [])
        for name in ['iema', 'nppes', *plans]:
            path = out / f'{name}.meta.json'
            if path.exists():
                self.dates[name] = load(path)['completed'][:10]
        self.baseline = load(out / 'baseline.json')
        self.candidates = load(out / 'office_census_candidates.json')
        self.add('pilot', [r for r in self.candidates if r['queue_state'] == 'CONFIRMED_OPERATING_GP' and
                           current((r.get('decision') or {}).get('decided_at'), as_of)])
        self.add('checked', [r for r in self.baseline['visible'] if
                             (r.get('web_check') or {}).get('effect') in ('open_verified', 'open_corrected')])
        self.add('unresolved', [r for r in self.baseline['visible'] if
                                (r.get('web_check') or {}).get('effect') not in ('open_verified', 'open_corrected')])
        self.add('removed', self.baseline['removed'])
        context = out / 'change-checks.jsonl'
        rechecked = {p['url']: p for h in lines(context) for p in h['pages']} if context.exists() else {}
        freshest = {}
        visited = {}
        for path in sorted(out.glob('sites*.jsonl')):
            for host in lines(path):
                if not current(host['fetched'], as_of, 120) or DIRECTORY_DOMAIN.search(host['host']):
                    continue
                if host['fetched'] >= visited.get(host['host'], ''):
                    visited[host['host']] = host['fetched']
                    self.status[host['host']] = host['errors']
                for target in host.get('redirectHosts', []):
                    if normalize('https://' + target + '/') and target != host['host']:
                        self.redirect_hosts[host['host']].add(target)
                for p in host['pages']:
                    if p['change'] and 'changes' not in p and p['url'] in rechecked:
                        p = rechecked[p['url']]
                    if p['blocked'] or not p['dental'] or domain(p['url']) != host['host'] or withheld(p['url']):
                        continue
                    if p['url'] not in freshest or host['fetched'] > freshest[p['url']][0]:
                        freshest[p['url']] = (host['fetched'], p)
        cards = []
        for url, (stamp, p) in sorted(freshest.items()):
            p['date'] = stamp[:10]
            if p.get('change') and current(stamp, as_of, 45):
                self.notices[domain(url)].append(p)
            for n in p['phones']:
                self.pages[n].append(p)
            cards.extend({**card, 'date': p['date'], 'gp': bool(p['gp'])} for card in p.get('cards', [])
                         if card['url'] == url and card['phone'] in p['phones'])
        self.add('cards', cards)
        self.explicit_gp = {r['npi'] for r in self.inputs['nppes'] if r['primary_taxonomy'] == '1223G0001X'
                            and r['npi'] not in self.suppressed | self.check_scope}
        self.specialists = {r['npi'] for r in self.inputs['nppes']
                            if r['primary_taxonomy'].startswith('1223') and r['primary_taxonomy'] not in GP_TAXONOMY}
        self.plan_fanout = defaultdict(set)
        for name in plans:
            for r in self.inputs[name]:
                self.plan_fanout[r['npi']].add(site(r).building)

    def add(self, key, rows):
        self.inputs[key] = list(rows)
        for r in self.inputs[key]:
            a = site(r)
            if not a.valid or a.conflict:
                continue
            self.by_house[key][a.zip, a.house].append(r)
            if n := phone(r.get('phone')):
                self.by_phone[key][n].append(r)

    def at(self, key, addr):
        return [r for r in self.by_house[key][addr.zip, addr.house] if same_building(addr, site(r))]

    def tied(self, key, addr, n):
        if not n:
            return []
        return [r for r in self.by_phone[key][n] if compatible(addr, site(r), matched_phone=True)]

    def proof(self, addr, n):
        key = addr, n
        if key in self.results:
            return self.results[key]
        nppes = self.tied('nppes', addr, n)
        plans = {k: self.tied(k, addr, n) for k in self.plan_names}
        gp = {k: {r['npi'] for r in values if r['npi'] and set(r['specialties']) & GP_NETWORK
                  and r['npi'] not in self.specialists and r['npi'] not in self.suppressed
                  and r['npi'] not in self.check_scope and len(self.plan_fanout[r['npi']]) <= 12}
              for k, values in plans.items()}
        gp_ids = set().union(*gp.values())
        specific = {r['npi'] for r in nppes if r['npi'] in self.explicit_gp}
        general = {r['npi'] for r in nppes if r['primary_taxonomy'] in GP_TAXONOMY
                   and r['npi'] not in self.suppressed and r['npi'] not in self.check_scope}
        at_risk = {r['npi'] for r in nppes + sum(plans.values(), []) if r['npi'] in self.suppressed
                   or r['npi'] in self.check_scope}
        spec_npi = {r['npi'] for r in nppes if r['npi'] in self.specialists}
        spec_plan = {r['npi'] for k in plans for r in plans[k]
                     if (r['specialties'] and not set(r['specialties']) & GP_NETWORK) or r['npi'] in self.specialists}
        pages = [{**p, 'change': relevant_notice(p, addr)} for p in self.pages.get(n, [])
                 if contact_matches(addr, n, p)]
        pages.sort(key=lambda r: (not bool(r['gp']), len(r['zips']), len(r['phones']), len(r['url']), r['url']))
        # Mixed practices legitimately advertise both. Require explicit general/family dentistry
        # plus a second scope signal, not a cleaning or a single biography by itself.
        offers_general = any(('general dentistry' in p['gp'] or 'family dentistry' in p['gp'])
                             and len(set(p['gp'])) >= 2 for p in pages)
        specialty_site = not offers_general and any(SPECIALIST_SITE.search(
            p['title'] + ' ' + domain(p['url'])) for p in pages)
        leads = [r for r in self.tied('leads', addr, n) if r['status'] == 'open' and (r.get('confidence') or 0) >= .75]
        result = dict(leads=leads, facilities=self.tied('iema', addr, n), nppes=nppes, plans=plans, gp=gp, gp_ids=gp_ids,
                      specific=specific, general=general, spec_npi=spec_npi, spec_plan=spec_plan,
                      pages=pages, gp_page=any(p['gp'] for p in pages), specialty_site=specialty_site,
                      change=any(p['change'] for p in pages), check_providers=at_risk)
        self.results[key] = result
        return result



def relevant_notice(page, address):
    """Avoid attributing a testimonial, biography, or another branch's banner to this office."""
    if page.get('visits_ended'):
        return True
    if not page['change']:
        return False
    if not page.get('changes'):
        return True
    for text in page['changes']:
        text = compact(text)
        here = address_expression(address).search(text)
        if SHUT.search(text):
            if re.search(r'(?:after|when|once|if) (?:our |the )?office (?:has |is )?closed\b', text, re.I):
                continue
            # A closure banner shared across a group site requires the affected address.
            if here or (len(page['zips']) <= 1 and len(page['phones']) <= 2):
                return True
            continue
        m = re.search(r"\b(?:we(?:'ve| have)?|(?:practice|office|clinic|dentistry|dental)(?: has)?) "
                      r"(?:(?:just|recently) )?(?:moved|relocated|relocating)"
                      r"(?: to\b| locations?\b|(?=\s*[.!:,]))", text, re.I)
        if not m:
            continue
        if re.search(r'\b(?:when|since|before|after)\s*$', text[:m.start()], re.I):
            continue
        if re.search(r'\b(?:patient testimonial|patient review|customer review)\b', text[:m.start()], re.I):
            continue
        if re.search(r'\b(?:19\d{2}|20[01]\d)\b[^.]{0,50}\Z', text[:m.start()]):
            continue  # the practice is describing a historical relocation, not a fresh notice
        tail = text[m.end():]
        if address_expression(address).search(tail):
            continue  # this is the announced destination
        if here or re.search(r'\b\d{2,6}\s+[A-Za-z]', tail) or re.search(r"we've|office|clinic|practice", m[0], re.I):
            return True
    return False
