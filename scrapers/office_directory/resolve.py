"""Construct a dated, reversible directory without altering provider, ownership, or check history."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import replace
from urllib.parse import urlsplit

from .decisions import NPI_PAGE, booking_evidence, latest
from .evidence import (DIRECTORY_DOMAIN, RESTRICTED, SPECIALTY, clean_name, current,
                       legacy_name, related)
from .geo import (UNIT_VARIANTS, business_anchors, corroborated_pins, meters,
                  representative, reviewed_points, variant_address)
from .identity import GP_TAXONOMY, compact, compatible, phone, same_building, site, tel
from .postal import CITIES
from .quality import suggested_unit
from .sites import domain, normalize
from .sources import FACILITIES, ROOT, lines, load


def signature(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def current_contact(proof):
    """Old reviews can help resolve identity, but never establish that the contact still exists."""
    if any(not p['change'] for p in proof['pages']):
        return True
    independent = sum([bool(proof['facilities']), bool(proof['general']),
                       *(bool(ids) for ids in proof['gp'].values())])
    return independent >= 2


def preferred_page(pages, address, city, name, prior=None):
    """Choose a patient link from pages that already passed the office contact check.

    Multi-location sites repeat all addresses in the footer. A shorter URL can
    point to a different branch, even with the right contact in its footer.
    """
    def slug(value):
        return re.sub(r'[^a-z0-9]+', '-', compact(value).lower()).strip('-')

    labels = {slug(city)}
    if branch := re.search(r'(?:\s+-\s+|\s+of\s+)([^,]{4,45})$', name, re.I):
        labels.add(slug(branch[1].split('(')[0]))
    labels.discard('')
    full_name = slug(name)
    contact_slugs = {'contact', 'contact-us', 'locations', 'our-locations', 'find-us',
                     'directions', 'contact-information', 'offices', 'office-hours'}

    def rank(page):
        url = page['url']
        raw = urlsplit(url).path
        path = slug(raw)
        # Only match a complete locality. "Chicago Heights" and "North Aurora"
        # are different municipalities from Chicago and Aurora.
        local = address.zip in path.split('-')
        for segment in raw.strip('/').split('/'):
            token = slug(segment)
            if not token:
                continue
            if token == full_name or token in labels:
                local = True
            token = re.sub(r'^(?:contact|our|locations?|dentist|office|us)-', '', token)
            token = re.sub(r'(?:-(?:il|illinois|dentist|dentists|office|location|dental|html))+$', '', token)
            if token in labels:
                local = True
        # Prefer the group's contact page or home page over an unrelated branch,
        # even when the latter mentions a service in a shared navigation menu.
        if local:
            scope = 0
        elif len(page['zips']) <= 1:
            scope = 1
        elif path in contact_slugs:
            scope = 2
        else:
            scope = 3 if not path else 4
        return (bool(prior and domain(url) != domain(prior)), scope, not page['gp'],
                len(page['zips']), len(url), url)

    return min(pages, key=rank)


def separate_booking_pages(left, right):
    """Exception for two reviewed branches in one ZIP using the same booking desk."""
    a, b = (normalize(r.get('website')) for r in (left, right))
    if not (a and b and left.get('shared_booking') is True and right.get('shared_booking') is True):
        return False
    if domain(a) != domain(b) or not related(left['name'], right['name']):
        return False
    paths = [urlsplit(url).path.casefold().strip('/') for url in (a, b)]
    return all(paths) and paths[0] != paths[1]


def unresolved_neighbors(row, peers, index, as_of):
    """Retire shared-building exceptions when later evidence supplies both units.

    The other office can still have the original peer in its signed review.
    Keep a same-unit collision in the validation path even after an edit.
    """
    a = site(row)
    pending = []
    for key in peers:
        other = index[key]
        if other['action'] != 'include' or not current(other['date'], as_of):
            continue
        b = site(other)
        if a.building == b.building and a.unit and b.unit and a.unit != b.unit:
            continue
        pending.append(key)
    return sorted(pending)


def suite_facilities(row):
    prefix = FACILITIES + 'Facility?facilityId='
    return {url for url in row.get('links', ()) if isinstance(url, str)
            and url.startswith(prefix) and url[len(prefix):].isdigit()}


def verify_suite_registration(e, proof, review):
    """Require an exact primary dental registration plus a separate state contact.

    A facility's equipment can be portable or registered in an adjacent suite.
    Here it corroborates only the building and telephone, never the unit.
    """
    a, n, number = site(review), phone(review['phone']), review['suite_npi']
    if (not current(e.dates.get('nppes'), e.as_of, 120) or number in e.suppressed
            or number in e.check_scope or number in e.specialists):
        return False
    for r in proof['nppes']:
        if (r['npi'] != number or r['site'] != 'primary' or site(r) != a or phone(r['phone']) != n
                or r['primary_taxonomy'] not in GP_TAXONOMY | {'261QD0000X'}):
            continue
        try:
            updated = dt.datetime.strptime(r['updated'], '%m/%d/%Y').date()
        except (KeyError, TypeError, ValueError):
            continue
        if current(updated.isoformat(), e.as_of, 730):
            break
    else:
        return False
    cited = suite_facilities(review)
    return len(cited) == 2 and sum(
        1 for r in e.all_facilities
        if FACILITIES + 'Facility?facilityId=' + r['id'] in cited and r['status'] == 'Open'
        and r['active'] > 0 and current(r['fetched'], e.as_of, 120)
        and phone(r['phone']) == n and site(r).building == a.building
    ) == 1


def independent_suite(left, right):
    """Additional evidence required when both contacts explicitly give the same unit."""
    if (not all(booking_evidence(r) for r in (left, right))
            or left['sources'].get('review') != right['sources'].get('review')
            or domain(left['suite_booking']) == domain(right['suite_booking'])):
        return False
    common = set(left['links']) & set(right['links'])
    if 'suite_npi' in left or 'suite_npi' in right:
        if not all(isinstance(r.get('suite_npi'), str) and r.get('website') and r['grade'] == 'direct'
                   and r.get('npi') and 'nppes' in r['sources']
                   and NPI_PAGE + r['suite_npi'] in common for r in (left, right)):
            return False
        return (len(suite_facilities(left)) == 2 and suite_facilities(left) == suite_facilities(right)
                and not ({left['npi'], left['suite_npi'], *left.get('clinicians', ())}
                         & {right['npi'], right['suite_npi'], *right.get('clinicians', ())}))
    records = set()
    for row in (left, right):
        if not (row.get('facility') and
                'iema' in row['sources'] and row['sources'].keys() & {'bcbsil', 'dominion', 'nppes'}):
            return False
        records.add(FACILITIES + 'Facility?facilityId=' + row['facility'])
    return (len(records) == 2 and records <= common
            and any(r.get('website') and r['grade'] == 'direct' for r in (left, right)))


def independent_neighbors(left, right):
    """Two separately reviewed general offices in one building.

    The two reviews must identify each other. During publication the registration
    and clinical evidence are derived from current inputs, never from reviewer fields.
    Identical units need additional reciprocal evidence. A repeated line always fails.
    """
    if (right['id'] not in left.get('independent_neighbors', ()) or
            left['id'] not in right.get('independent_neighbors', ())):
        return False
    a, b = site(left), site(right)
    if a.building != b.building or (a.unit and b.unit and
                                    (a != b or not independent_suite(left, right))):
        return False
    if not (left.get('facility') and right.get('facility')):
        # A separate practice can share an X-ray installation. If either office
        # lacks its own facility record, require separate patient-facing websites,
        # two citations per office and an exact, distinct registration per contact.
        for row in (left, right):
            if (row['grade'] != 'direct' or not row.get('website') or
                    len(set(row.get('links', ()))) < 2 or row['website'] not in row['links']):
                return False
    for row in (left, right):
        evidence = row['sources']
        registered = (row.get('facility') and 'iema' in evidence) or (row.get('npi') and 'nppes' in evidence)
        if (row['rule'] != 'manual' or not row.get('links') or not registered or
                'review' not in evidence or not phone(row.get('phone'))):
            return False
        if not (evidence.keys() & {'bcbsil', 'dominion', 'nppes'} or row['grade'] == 'direct'):
            return False
    if (phone(left['phone']) == phone(right['phone']) or
            (left.get('facility') and left['facility'] == right.get('facility'))
            or related(left['name'], right['name']) or compact(left['name']).casefold() ==
            compact(right['name']).casefold()):
        return False
    if left.get('npi') and left['npi'] == right.get('npi'):
        return False
    if set(left.get('clinicians', ())) & set(right.get('clinicians', ())):
        return False
    return not (left.get('website') and right.get('website') and
                domain(left['website']) == domain(right['website']))


def reviewed_source(r):
    wc = r.get('web_check') or {}
    for e in wc.get('evidence') or []:
        if e.get('kind') in ('first_party_site', 'dso_locator'):
            if (url := normalize(e.get('url'))) and not DIRECTORY_DOMAIN.search(domain(url)):
                return url
    return None


def nice(text):
    text = ' '.join((text or '').strip(' .,').split())
    if text.isupper() or text.islower():
        text = re.sub(r"\b(dmd|dds|ii|iii|pc|llc|ltd|uic|il|usa)\b", lambda m: m[0].upper(), text.title(), flags=re.I)
        text = re.sub(r'(?<=\d)(St|Nd|Rd|Th)\b', lambda m: m[0].lower(), text)
        text = re.sub(r'\bMc([a-z])', lambda m: 'Mc' + m[1].upper(), text)
    return text


def public_name(text):
    name = re.sub(r'\bD\.\s*([DM])\.\s*([SD])\.?', r'D\1\2', clean_name(text), flags=re.I)
    name = re.sub(r'\bD D S\b', 'DDS', name, flags=re.I)
    name = re.sub(r',(?=\w)', ', ', name)
    name = re.sub(r'\s+-\s+(?=D[DM][SD]$)', ', ', name)
    name = re.sub(r'(?<=[A-Za-z])-\s+(?=[A-Za-z])', '-', name)
    name = re.sub(r'(DDS|DMD)\.?,\s*S\.?C\.?$', r'\1', name, flags=re.I)
    name = re.sub(r'(?i)(?:[, ]+(?:p\.?\s?c\.?|p\.?l\.?l\.?c\.?|inc\.?|corp\.?|ltd\.?|llc))+$', '', name)
    # Facility registrations commonly list a surname first. Only invert an
    # unambiguous individual entry with credentials, preserving paired doctors.
    name = nice(name)
    name = re.sub(r"(?<=[A-Za-z])(['’])S\b", r"\1s", name)
    name = re.sub(r'(?i)^drs\.\s+', 'Drs. ', name)
    name = re.sub(r'\b(?:dds|dmd)\b', lambda m: m[0].upper(), name, flags=re.I)
    m = re.fullmatch(r"((?:(?:De|Del|La|Lo|Van|Von) )?[A-Za-z'-]+),\s+"
                     r"([A-Za-z .'-]+?)(?:, (Jr|Sr|II|III|IV)\.?)?,?\s+(DDS|DMD)", name, re.I)
    if m:
        suffix = {'jr': ' Jr.', 'sr': ' Sr.'}.get((m[3] or '').lower(), ' ' + m[3].upper() if m[3] else '')
        name = f'{m[2].strip()} {m[1]}{suffix}, {m[4]}'
    if re.fullmatch(r"[A-Z][A-Za-z'-]+ [a-zA-Z]\.? [A-Z][A-Za-z'-]+,? (?:DDS|DMD)", name):
        name = re.sub(r" ([a-zA-Z])\.? ", lambda m: ' ' + m[1].upper() + '. ', name)
    return re.sub(r'(?<=[a-zA-Z.]) (DDS|DMD)$', r', \1', name)


def city_name(value):
    """Normalize presentation, while preserving different municipalities in a shared ZIP."""
    text = re.sub(r'\bHg?ts$', 'Heights', nice(value), flags=re.I)
    text = re.sub(r'\bPk$', 'Park', text)
    return {'desplaines': 'Des Plaines', 'north brook': 'Northbrook',
            'oak brook terrace': 'Oakbrook Terrace', 'oak brook terrance': 'Oakbrook Terrace',
            'schaunburg': 'Schaumburg', 'jolietl': 'Joliet', 'rolling medows': 'Rolling Meadows',
            'elk grove': 'Elk Grove Village', 'elk grove vlg': 'Elk Grove Village',
            'n barrington': 'North Barrington', 'mt prospect': 'Mount Prospect',
            'saint charles': 'St. Charles', 'st charles': 'St. Charles', 'olympia flds': 'Olympia Fields',
            'w chicago': 'West Chicago', 'rome': 'Romeoville'}.get(text.casefold(), text)


def checked_conflict(r):
    wc = r.get('web_check') or {}
    flags = set(wc.get('signals') or [])
    if 'phone_belongs_elsewhere' in flags and not wc.get('observed', {}).get('phone'):
        return 'prior_phone_conflict'
    if 'home_address' in flags:
        return 'residential'
    return ''


def clinical_evidence(name, x):
    """Return the rule establishing likely general care, or a reason to abstain."""
    if RESTRICTED.search(name):
        return None, 'restricted_site'
    if x['change']:
        return None, 'possible_move'
    if SPECIALTY.search(name):
        return None, 'specialist_name'
    # A specialist may mention a referring family dentist or a prior GP residency.
    # Mixed practices with clear routine-care offerings were handled in Evidence.proof.
    # A specialty-only title plus an incidental phrase and network credential isn't enough.
    if x['specialty_site']:
        return None, 'mixed_specialties'
    if x['spec_npi'] and not x['gp_page'] and not (x['specific'] and x['gp_ids']):
        return None, 'mixed_specialties'
    if x['spec_plan'] and not (x['gp_ids'] or x['gp_page'] or x['specific']):
        return None, 'specialist_plan'
    if x['gp_page']:
        return 'facility_site', None
    if x['gp_ids']:
        return 'facility_plan', None
    if x['specific'] and (x['pages'] or x['leads'] or len(x['general']) > 1):
        return 'facility_gp', None
    if x['general'] and x['pages'] and not x['spec_npi'] and not x['spec_plan']:
        return 'facility_dental', None
    return None, 'gp_unresolved'


class Resolver:
    def __init__(self, evidence, zips):
        self.e = evidence
        self.zips = zips
        self.rows = {}
        self.by_house = defaultdict(list)
        self.by_phone = defaultdict(list)
        self.used_ids = set()
        self.assigned = {}
        self.queue = {}
        self.audit = []
        self.geo = {}
        self.geo_warnings = []
        self.estimates = corroborated_pins(evidence)
        self.reviewed_points = reviewed_points(ROOT / 'directory/map-points.json', evidence.as_of)
        self.rules = Counter()
        self.research = []
        for k in ('cook', 'county', 'national', 'aliases', 'census', 'unit', 'local_unit', 'county_variant'):
            p = evidence.out / f'{k}_geocodes.json'
            if p.exists():
                self.geo[k] = load(p)
        clusters = evidence.out / 'address_clusters.json'
        self.clusters = load(clusters) if clusters.exists() else {}
        self.omitted = set()
        self.alias_holds = {}
        self.held_contacts = defaultdict(list)
        self.manual = {}

    def withheld(self, key, a, n):
        """A reviewed exclusion must survive the same contact reappearing under another source ID."""
        if key in self.omitted:
            return True
        if n:
            # A lead may first appear on a practice website or network roster
            # without a legacy ID. Its stable key ties a hold to the same
            # contact if that office later acquires another ID.
            if self.alias_holds and a.valid:
                keys = ['site-' + signature(a.building + '|' + n),
                        'office-branch-' + signature(a.building + '|' + n),
                        'lead-' + signature(a.building + '|' + a.unit + '|' + n),
                        'ext-' + signature(a.building + a.unit + n)]
                if any(k in self.alias_holds and key != self.alias_holds[k] for k in keys):
                    self.omitted.add(key)
                    self.audit.append([key, 'review_hold_contact', None])
                    return True
            for addr, allowed in self.held_contacts[n]:
                if key != allowed and compatible(a, addr, matched_phone=True):
                    self.omitted.add(key)
                    self.audit.append([key, 'review_hold_alias', allowed])
                    return True
        return False

    def geocode(self, a, n, office=None):
        # Campus building assignments can be office-specific, even without a suite number.
        for scope in (office, None):
            if point := self.reviewed_points.get((a.building, a.unit, scope)):
                return point
        businesses = business_anchors(self.e, a, n)
        cards = [c for c in self.e.tied('cards', a, n) if 'lat' in c and 'lon' in c]
        anchors = businesses + cards
        estimate = self.estimates.get(a.building)

        def candidates(addr):
            result = []
            key = addr.building + '|' + a.unit
            if a.unit and (pt := self.geo.get('local_unit', {}).get(key)):
                result.append(pt)
            if a.unit and (pt := self.geo.get('unit', {}).get(key)):
                result.append(pt)
            elif key in UNIT_VARIANTS:
                other = addr.building + '|' + UNIT_VARIANTS[key]
                if pt := self.geo.get('unit', {}).get(other):
                    result.append(dict(pt, source='map_variant'))
            for table in ('cook', 'county', 'national', 'aliases', 'census'):
                pt = self.geo.get(table, {}).get(addr.building)
                if not pt or (pt.get('approximate') and not any(meters(pt, q) < 90 for q in anchors)):
                    continue
                result.append(pt)
            # A missing direction or road type can put two offices in the same
            # building slightly apart. Only snap a variant with a second source.
            variant = self.geo.get('county_variant', {}).get(addr.building)
            # One nearby business marker cannot veto a disagreeing address point.
            # At a plaza the business and the pin can belong to different entrances.
            if (variant and not any(p['source'] not in ('census_range', 'national_variant') for p in result)
                    and all(meters(variant, p) < 55 for p in result if p['source'] == 'national_variant')
                    and any(meters(variant, p) < 55 for p in result + anchors)):
                result.insert(0, variant)
            return result
        available = candidates(a)
        alternate = variant_address(a)
        if not available and alternate:
            pts = candidates(alternate)
            if pts and (not any(meters(pts[0], q) > 250 for q in pts)
                        or any(meters(pts[0], q) < 35 for q in pts[1:])):
                available.append(dict(pts[0], source='map_variant'))
        if a.building in self.clusters and not any(
                p['source'].endswith('_county') or p['source'] == 'national_address' for p in available):
            # Multiple points for a mall/campus. A matching public contact may identify a single group.
            close = [pt for pt in self.clusters[a.building] if any(meters(pt, other) < 55 for other in anchors)]
            candidate = representative(close)
            if not candidate:
                candidate = representative([pt for pt in close if any(meters(pt, other) < 25 for other in businesses)])
            if candidate and not any(p['source'] in ('national_unit', 'map_variant') for p in available):
                available.insert(0, candidate)
        if not available and cards:
            candidate = representative(cards)
            if candidate and any(meters(candidate, pt) < 90 for pt in businesses):
                return dict(source='site_estimate', lat=candidate['lat'], lon=candidate['lon'])
        if not available:
            return estimate or {}
        first = available[0]
        if first['source'] == 'census_range' and estimate and meters(first, estimate) > 350:
            self.geo_warnings.append(dict(building=a.building, positions=[first, estimate]))
            if any(meters(first, pt) < 90 for pt in anchors):
                return {k: first[k] for k in ('source', 'lat', 'lon')}
            if any(meters(estimate, pt) < 80 for pt in businesses):
                return estimate
            return {}
        conflicts = [pt for pt in available[1:] if meters(pt, first) > 350]
        if conflicts:
            self.geo_warnings.append(dict(building=a.building, positions=available))
            if not any(meters(pt, first) < 90 for pt in available[1:] + anchors):
                return {}
        return {k: first[k] for k in ('source', 'lat', 'lon')}

    def office_at(self, a):
        return [(k, b, n) for k, b, n in self.by_house[a.zip, a.house] if same_building(a, b, matched_phone=True)]

    def collision(self, a, n, *, review=None):
        """A missing directional can trigger review. It cannot establish identity by itself."""
        # In a shared building a new observation belongs with its own phone and
        # suite before another tenant's missing unit can raise an ambiguity.
        neighbors = self.by_house[a.zip, a.house]
        if len(neighbors) > 1:
            neighbors = sorted(neighbors, key=lambda row: (row[2] != n, row[1].unit != a.unit))
        for k, b, other in neighbors:
            if not same_building(a, b, matched_phone=True):
                continue
            if n and n == other:
                return k, 'shared_contact'
            if a.unit and b.unit and a.unit != b.unit:
                continue
            if review and independent_neighbors(review, self.rows[k]):
                continue
            if a.unit and b.unit:
                return k, 'suite_occupied'
            return k, 'suite_uncertain'
        if n:
            for k, other in self.by_phone[n]:
                # Never silently combine. Hold conflicting address variants for inspection.
                # Different ZIPs and house numbers can be legitimate branches sharing a switchboard.
                if a.house == other.house:
                    return k, 'phone_alias'
                if a.zip == other.zip and not (review and separate_booking_pages(review, self.rows[k])):
                    return k, 'phone_alias'
        return None, None

    def hold(self, r, source, reason, match=None, *, name=None):
        a = site(r)
        n = phone(r.get('phone'))
        if source == 'legacy':
            key = r['location_id']
        else:
            key = source + '-' + str(r.get('id') or r.get('candidate_id') or signature(a.building + a.unit + n))
        if key in self.assigned:
            return
        self.queue[key] = dict(id=key, source=source, reason=reason, match=match, zip=a.zip,
                               name=name or (legacy_name(r) if source == 'legacy' else r.get('name')),
                               address=a.display if a.valid else r.get('address'), phone=tel(n),
                               city=r.get('city'), url=r.get('url'))
        self.audit.append([key, 'hold', reason, match])

    def note(self, aid, key, how):
        self.assigned[aid] = key
        self.queue.pop(aid, None)
        self.audit.append([aid, how, key])

    def publish(self, *, key, a, n, name, city, rule, x, reviewed=None, date=None, url=None,
                note=None, prior=None, evidence_urls=None):
        if key in self.rows or not a.valid or not name or a.zip not in self.zips or a.conflict:
            raise ValueError('Invalid office ' + key)
        explicit = rule == 'manual'
        review = self.manual.get(key) if explicit else None
        if not compact(city) or '/' in city:
            city = CITIES.get(a.zip, self.zips[a.zip])
        name = public_name(name)
        matched_pages = [p for p in x['pages'] if not p['change']]
        if url:
            url = normalize(url)
        if matched_pages and not explicit:
            url = preferred_page(matched_pages, a, city, name, url)['url']
        if not explicit and not matched_pages:
            url = None
        if url and DIRECTORY_DOMAIN.search(domain(url)):
            url = None
        direct = bool(matched_pages and (x['gp_page'] or reviewed))
        grade = 'direct' if url and (direct or explicit) else 'reviewed' if reviewed else 'supported'
        iema = sorted(x['facilities'], key=lambda r: r['id'])
        sources = {}
        if matched_pages and any(p['url'] == url for p in matched_pages):
            sources['site'] = next(p['date'] for p in matched_pages if p['url'] == url)
        if date:
            sources['review'] = date
        if iema:
            sources['iema'] = iema[0]['fetched'][:10]
        for k in sorted(x['gp']):
            if x['gp'][k]:
                sources[k] = self.e.dates[k]
        if x['general']:
            sources['nppes'] = self.e.dates['nppes']
        if not sources:
            raise ValueError('No evidence for ' + key)
        row = dict(id=key, zip=a.zip, name=name, address=a.display, city=city_name(city),
                   grade=grade, rule=rule, sources=sources, geo=self.geocode(a, n, key) or None, phone=tel(n),
                   website=url)
        if iema:
            row['facility'] = iema[0]['id']
        if x['general']:
            row['npi'] = sorted(x['specific'] or x['general'])[0]
        if note:
            row['note'] = note
        if review and review.get('shared_booking') is True:
            row['shared_booking'] = True
        if evidence_urls:
            row['links'] = evidence_urls
        if review and review.get('independent_neighbors'):
            row['independent_neighbors'] = review['independent_neighbors']
            if 'suite_booking' in review:
                # A telephone match with a missing suite is insufficient here.
                if 'suite_npi' in review:
                    if not verify_suite_registration(self.e, x, review):
                        raise ValueError('Unverified shared-suite registration for ' + key)
                    row['suite_npi'] = review['suite_npi']
                elif len(iema) != 1 or site(iema[0]) != a or phone(iema[0]['phone']) != n:
                    raise ValueError('Expected one exact shared-suite facility match for ' + key)
                row['suite_booking'] = review['suite_booking']
        conflict, reason = self.collision(a, n, review=row if review else None)
        if conflict:
            raise ValueError(f'Unresolved {reason} between {key} and {conflict}')
        if prior:
            row['legacy'] = prior['location_id']
            row['priorCheck'] = (prior.get('web_check') or {}).get('checked_at')
            self.note(prior['location_id'], key, 'linked')
        self.rows[key] = row
        self.by_house[a.zip, a.house].append((key, a, n))
        if n:
            self.by_phone[n].append((key, a))
        for r in iema:
            self.note('iema-' + r['id'], key, 'facility')
        self.rules[rule] += 1
        self.audit.append([key, 'included', rule])
        return row

    def retained_contact(self, review, index):
        """Keep a reviewed facility crosswalk without claiming a prior name is current."""
        old = review['retain_legacy']
        a, n = site(review), phone(review['phone'])
        prior = self.e.tied('unresolved', a, n)
        registrations = self.e.tied('iema', a, n)
        fid = review['id'].removeprefix('iema-')
        if (old in self.assigned or old in index or len(prior) != 1 or prior[0]['location_id'] != old
                or site(prior[0]).building != a.building or site(prior[0]).conflict
                or len(registrations) != 1 or registrations[0]['id'] != fid or site(registrations[0]) != a
                or FACILITIES + 'Facility?facilityId=' + fid not in review['links']):
            raise ValueError('Recheck the old office link for ' + review['id'])
        return prior[0]

    def apply_reviews(self, path):
        """Local append-only, sourced adjudications. Re-evaluate after one year."""
        history = list(lines(path))
        index = latest(history, self.e.as_of)
        legacy = {r['location_id']: r for r in self.e.inputs['checked'] + self.e.inputs['unresolved']}
        known = {**legacy, **{'iema-' + r['id']: r for r in self.e.all_facilities},
                 **{'oc-' + signature(r['candidate_id']): r for r in self.e.inputs['pilot']}}
        previous = {r['id']: r for r in history if r['action'] == 'include'}
        for key, review in sorted(index.items()):
            if not current(review['date'], self.e.as_of):
                self.audit.append([key, 'expired_review', review['date']])
                continue
            self.omitted.add(key)
            if review['action'] == 'hold':
                for contact in (previous.get(key), known.get(key)):
                    if contact and (n := phone(contact.get('phone'))):
                        self.held_contacts[n].append((site(contact), review.get('match')))
                if key.startswith(('ext-', 'lead-', 'site-', 'office-branch-')):
                    self.alias_holds[key] = review.get('match')
                self.audit.append([key, 'review_hold', review['note']])
                continue
            a = site(review)
            n = phone(review['phone'])
            if not n or not a.valid or a.zip not in self.zips or not clean_name(review['name']):
                raise ValueError(f'Incomplete office review {key}')
            if review.get('website') and (review['website'] not in review['links'] or
                                          not normalize(review['website'])):
                raise ValueError(f'Unsourced website for {key}')
            if self.e.tied('removed', a, n) and not review.get('prior_removal_reviewed'):
                raise ValueError(f'Unaddressed removal for {key}')
            self.manual[key] = review
            if peers := review.get('independent_neighbors'):
                if set(peers) - index.keys():
                    raise ValueError('Unknown reviewed neighbor of ' + key)
                # A later hold or an expired review removes the exception with it.
                active = unresolved_neighbors(review, peers, index, self.e.as_of)
                self.manual[key] = dict(review, independent_neighbors=active)
                if not any(site(index[k]) == a for k in active):
                    self.manual[key].pop('suite_booking', None)
                    self.manual[key].pop('suite_npi', None)
            prior = self.retained_contact(review, index) if 'retain_legacy' in review else legacy.get(key)
            self.publish(key=key, a=a, n=n, name=review['name'], city=review['city'], rule='manual',
                         x=self.e.proof(a, n), reviewed=True, date=review['date'], url=review.get('website'),
                         note=review['note'], prior=prior, evidence_urls=review['links'])

    def prior(self):
        for r in sorted(self.e.inputs['pilot'], key=lambda r: r['candidate_id']):
            key = 'oc-' + signature(r['candidate_id'])
            a = site(r)
            n = phone(r.get('phone'))
            if self.withheld(key, a, n):
                continue
            match, reason = self.collision(a, n)
            if match or not a.valid or a.conflict or not n:
                self.hold(r, 'pilot', reason or 'identity', match)
                continue
            x = self.e.proof(a, n)
            if x['change'] and key not in self.manual:
                self.hold(r, 'pilot', 'possible_move')
                continue
            if not current_contact(x):
                self.hold(r, 'pilot', 'stale_listing')
                continue
            self.publish(key=key, a=a, n=n, name=r['name'], city=r.get('city'), rule='pilot',
                         x=x, reviewed=True, date=r['decision']['decided_at'][:10], url=r['website'])
        def rank(row):
            x = self.e.proof(site(row), phone(row.get('phone')))
            return not bool(x['pages']), not bool(x['facilities']), not bool(x['gp_ids']), row['location_id']
        for r in sorted(self.e.inputs['checked'], key=rank):
            key = r['location_id']
            a = site(r)
            n = phone(r.get('phone'))
            if key in self.assigned or self.withheld(key, a, n):
                continue
            wc = r['web_check']
            name = legacy_name(r)
            x = self.e.proof(a, n)
            direct = reviewed_source(r)
            problem = checked_conflict(r)
            if not current(wc['checked_at'], self.e.as_of):
                problem = 'expired'
            elif not a.valid or a.conflict or not name or a.zip not in self.zips:
                problem = 'identity'
            elif x['change']:
                problem = 'possible_move'
            elif RESTRICTED.search(name):
                problem = 'restricted_site'
            elif x['specialty_site'] and (x['spec_npi'] or x['spec_plan']) and not (x['specific'] or x['gp_ids']):
                problem = 'mixed_specialties'
            elif not direct and not (x['pages'] or x['facilities'] or (x['leads'] and x['gp_ids'])):
                problem = 'stale_listing'
            elif not direct and SPECIALTY.search(name) and not x['gp_page']:
                problem = 'specialist_name'
            if problem:
                self.hold(r, 'legacy', problem)
                continue
            if not a.unit and len(x['facilities']) == 1:
                unit = site(x['facilities'][0]).unit
                if unit:
                    a = replace(a, unit=unit)
                    x = self.e.proof(a, n)
            # Check the final suite too. An address-only match can disappear after unit resolution.
            if not current_contact(x):
                self.hold(r, 'legacy', 'stale_listing')
                continue
            match, reason = self.collision(a, n)
            if match:
                self.hold(r, 'legacy', reason, match)
                continue
            self.publish(key=key, a=a, n=n, name=name, city=r.get('city'), rule='prior_web' if direct else 'prior_check',
                         x=x, reviewed=True, date=wc['checked_at'][:10], url=direct, prior=r)

    def facilities(self):
        eligible = []
        for r in self.e.inputs['iema']:
            a = site(r)
            n = phone(r['phone'])
            key = 'iema-' + r['id']
            if key in self.assigned or self.withheld(key, a, n):
                continue
            if not a.valid or not n or a.conflict:
                self.hold(r, 'iema', 'identity')
                continue
            x = self.e.proof(a, n)
            rule, problem = clinical_evidence(r['name'], x)
            if not problem and self.e.tied('removed', a, n):
                problem = 'prior_removal'
            if problem:
                self.hold(r, 'iema', problem)
                continue
            eligible.append((not x['gp_page'], not x['gp_ids'], not a.unit, key, r, rule))
        for _, _, _, key, r, rule in sorted(eligible):
            if key in self.assigned:
                continue
            a, n = site(r), phone(r['phone'])
            x = self.e.proof(a, n)
            if not a.unit:
                # A single unanimous suite is preferable to an unlabelled point in a tower.
                units = Counter(site(t).unit for t in x['nppes'] + sum(x['plans'].values(), []) if site(t).unit)
                if len(units) == 1 and sum(units.values()) >= 2:
                    unit = next(iter(units))
                    if len(unit) <= 12:
                        a = replace(a, unit=unit)
                        x = self.e.proof(a, n)
                        rule, problem = clinical_evidence(r['name'], x)
                        if problem:
                            self.hold(r, 'iema', problem)
                            continue
            match, reason = self.collision(a, n)
            if match:
                self.hold(r, 'iema', reason, match)
                continue
            earlier = self.e.tied('unresolved', a, n)
            earlier = earlier[0] if len(earlier) == 1 else None
            if earlier and earlier['location_id'] in self.assigned:
                earlier = None
            self.publish(key=key, a=a, n=n, name=r['name'], city=r['city'], rule=rule, x=x, prior=earlier)

    def discover(self):
        """A provider, place or commercial record alone can never create an office."""
        seen = set()
        for group in ('leads', 'nppes', 'axle'):
            for r in self.e.inputs[group]:
                if group == 'leads' and r['status'] != 'open':
                    continue
                if group == 'nppes' and not r['org']:
                    continue
                if group == 'axle' and r['kind'] != '2':
                    continue
                a, n = site(r), phone(r.get('phone'))
                if not n or not a.valid or a.conflict or (a, n) in seen:
                    continue
                if self.collision(a, n)[0] or self.e.tied('iema', a, n):
                    continue
                x = self.e.proof(a, n)
                if not x['pages'] or x['change'] or x['specialty_site'] or not (x['gp_page'] or (x['specific'] and x['gp_ids'])):
                    continue
                if not (x['general'] or x['gp_ids']) or self.e.tied('removed', a, n):
                    continue
                orgs = [d for d in x['nppes'] if d.get('org')]
                names = [d['dba'] for d in orgs if d['dba']] + [d['name'] for d in x['leads']] + [d['org'] for d in orgs]
                names = [nm for nm in names if any(related(nm, p['title']) for p in x['pages'])]
                if not names or SPECIALTY.search(names[0]) or RESTRICTED.search(names[0]):
                    continue
                key = 'site-' + signature(a.building + '|' + n)
                if self.withheld(key, a, n):
                    continue
                seen.add((a, n))
                self.publish(key=key, a=a, n=n, name=names[0], city=r['city'], rule='site_registry', x=x)

    def reconcile(self):
        for r in self.e.inputs['unresolved'] + self.e.inputs['checked']:
            lid = r['location_id']
            if lid in self.assigned or lid in self.omitted:
                continue
            a, n = site(r), phone(r.get('phone'))
            if self.withheld(lid, a, n):
                continue
            match, reason = self.collision(a, n)
            if match and reason == 'shared_contact' and compatible(a, site(self.rows[match]), matched_phone=True):
                self.note(lid, match, 'matched_contact')
                continue
            if lid not in self.queue:
                wc = r.get('web_check') or {}
                self.hold(r, 'legacy', reason or checked_conflict(r) or wc.get('reason') or wc.get('effect') or 'building', match)

        # Some candidates were set aside before an accepted office was found. Classify
        # against the final inventory so an overlap can't masquerade as an uncovered area.
        for item in list(self.queue.values()):
            a, n = site(item), phone(item.get('phone'))
            k, reason = self.collision(a, n)
            if not k:
                continue
            item['match'] = k
            if reason == 'shared_contact' and compatible(a, site(self.rows[k]), matched_phone=True):
                self.note(item['id'], k, 'matching_office')

    def additional_leads(self):
        """Find potential gaps outside the equipment registry. Deliberately do not publish them."""
        grouped = set()
        for r in self.e.inputs['nppes'] + self.e.inputs['cards'] + self.e.inputs['leads']:
            a, n = site(r), phone(r.get('phone'))
            if not n or not a.valid or a.conflict or a.zip not in self.zips:
                continue
            if (n, a.zip) in grouped or self.collision(a, n)[0]:
                continue
            if any(self.e.tied(k, a, n) for k in ('iema', 'unresolved', 'checked', 'removed')):
                continue
            x = self.e.proof(a, n)
            if x['change'] or x['specialty_site'] or x['spec_npi'] and not (x['specific'] and x['gp_ids']):
                continue
            # Registry and plan alone could reflect a billing address. Require a third
            # public-facing source, or a matching dental site with explicit general care.
            if not ((x['gp_page'] and (x['leads'] or self.e.tied('cards', a, n))) or
                    (x['gp_ids'] and (x['general'] or len(x['gp_ids']) > 1) and x['leads'])):
                continue
            leads = x['leads'] + self.e.tied('cards', a, n)
            names = [clean_name(t['name']) for t in leads if clean_name(t['name'])]
            if not names or SPECIALTY.search(names[0]) or RESTRICTED.search(names[0]):
                continue
            candidate_id = signature(a.building + '|' + a.unit + '|' + n)
            key = 'lead-' + candidate_id
            if self.withheld(key, a, n):
                continue
            grouped.add((n, a.zip))
            self.hold(dict(id=candidate_id, name=names[0], address=a.display, zip=a.zip,
                           city=r['city'], phone=n), 'lead', 'additional_site')

    def run(self, reviews=ROOT / 'directory/reviews.jsonl'):
        if reviews is not None:
            self.apply_reviews(reviews)
        self.prior()
        self.facilities()
        self.discover()
        self.reconcile()
        self.additional_leads()
        # Complete addresses only after the office set is final. A website
        # hint cannot split a building, add a listing, or move the map pin.
        for row in self.rows.values():
            a = site(row)
            if a.unit or row['rule'] == 'manual' or len(self.office_at(a)) != 1:
                continue
            proof = self.e.proof(a, phone(row['phone']))
            if unit := suggested_unit(row, proof):
                row['address'] = replace(a, unit=unit).display
                self.audit.append([row['id'], 'visible_unit', unit])
        return sorted(self.rows.values(), key=lambda r: (r['zip'], r['name'].casefold(), r['id']))
