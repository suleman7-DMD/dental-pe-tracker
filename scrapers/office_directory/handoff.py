"""Create private, repeatable work lists. No network, journal updates or changes to an edition."""
from collections import Counter, defaultdict
from datetime import date
import re

from .decisions import fingerprint
from .evidence import related
from .identity import compact, compatible, phone, site, tel
from .notes import binding
from .release import report, validate
from .sites import domain
from .sources import FACILITIES, ROOT, digest, dump, lines, load
from .store import encode

LOCATION_FLAGS = {'possible_move', 'other_location', 'closed_listing', 'unit_conflict',
                  'map_conflict', 'missing_unit', 'branch_contact', 'shared_phone'}
CONTACT = ['id', 'name', 'address', 'city', 'zip', 'phone', 'website', 'nearby', 'grade', 'map_source']
BASIC = ('payment', 'team', 'affiliation', 'history')
REVIEW_COLUMNS = ['review_state', 'assessment', 'assessed_on', 'assessment_note', 'assessment_links']


def index(rows, offices, complete=False):
    result = {}
    for row in rows:
        key = row['id']
        if (key not in offices or key in result
                or (complete and row['bind'] != binding(offices[key]))):
            raise ValueError('Stale or duplicate packet for ' + key)
        result[key] = row
    if complete and result.keys() != offices.keys():
        raise ValueError('Missing profile packets. Rebuild the directory first.')
    return result


def prepare(bundle, packets, checks):
    """Group only the evidence actually present. Keep practice and office scope distinct."""
    nearby = {z['zip'] for z in bundle['zips'] if z.get('nearby')}
    offices = {o['id']: o for o in bundle['offices']}
    profiles = index(packets, offices, complete=True)
    alerts = index(checks, offices)
    buildings = defaultdict(set)
    numbers = defaultdict(set)
    for key, office in offices.items():
        buildings[site(office).building].add(key)
        numbers[phone(office['phone'])].add(key)
    locations, dossiers, groups = [], [], defaultdict(set)
    for key, o in offices.items():
        packet, alert = profiles[key], alerts.get(key, {})
        geo = (o.get('geo') or {}).get('source', '')
        contact = {k: o.get(k) for k in CONTACT}
        contact.update(map_source=geo, nearby=o['zip'] in nearby)
        building = buildings[site(o).building] - {key}
        shared = numbers[phone(o['phone'])] - {key}
        flags = set(alert.get('checks', []))
        caution = next((f for f in o.get('profile', {}).get('notes', []) if f['kind'] == 'contact'), None)
        if caution:
            flags.update(caution['tags'])
        if not geo:
            flags.add('missing_pin')
        elif geo == 'census_range' or geo.endswith('_estimate'):
            flags.add('estimated_pin')
        if building:
            flags.add('same_building')
        if shared:
            flags.add('shared_number')
        if flags:
            task = ('location' if 'missing_pin' in flags or flags & LOCATION_FLAGS else
                    'contact' if alert else 'neighbors' if building or shared else 'pin')
            locations.append(dict(contact, task='confirm' if caution else task, flags=' | '.join(sorted(flags)),
                                  question=caution['text'] if caution else None,
                                  neighbor_ids=' '.join(sorted(building)), shared_line_ids=' '.join(sorted(shared)),
                                  reviewed=o['sources'].get('review'), prior_reason=o.get('note'),
                                  compare_sources=' | '.join(alert.get('links', []))))
        profile = o.get('profile', {})
        facts = {f['kind']: f for f in profile.get('notes', [])}
        host = domain(o['website']) if o.get('website') else ''
        if host:
            groups['website_host', host, 'check relationship'].add(key)
        refs = {r['ref'] for r in profile.get('listings', [])}
        for ref in refs:
            groups['directory_listing', ref, bundle['plans'][ref]['label']].add(key)
        for f in facts.values():
            for tag in f['tags']:
                groups['note_' + f['kind'], tag, f['scope']].add(key)
        dossier = dict(contact, host=host, missing=' | '.join(k for k in BASIC if k not in facts),
                       topics=' | '.join(sorted(facts)), listing_refs=' | '.join(sorted(refs)),
                       pending=' | '.join(packet['pending']), stale=' | '.join(packet['stale']),
                       review_date=o['sources'].get('review'), reason=o.get('note'),
                       contact_sources=' | '.join(o.get('links', [])))
        for kind in BASIC:
            if kind in facts:
                f = facts[kind]
                dossier[kind] = ' | '.join([f['scope'], f['date'], f['text'], f['link']])
        dossiers.append(dossier)
    def place(r):
        return r['nearby'], r['zip'], r['name'], r['id']
    locations.sort(key=lambda r: (r['nearby'], ('confirm', 'location', 'contact', 'neighbors', 'pin').index(r['task']),
                                  bool(r['reviewed']), place(r)))
    dossiers.sort(key=lambda r: (r['nearby'], not r['stale'], bool(r['topics']), not r['pending'], place(r)))
    patterns = []
    for (kind, value, context), keys in groups.items():
        if kind == 'website_host' and len(keys) < 2:
            continue
        primary = {k for k in keys if offices[k]['zip'] not in nearby}
        patterns.append(dict(evidence=kind, value=value, context=context, watched=len(primary),
                             nearby=len(keys - primary), watched_ids=' '.join(sorted(primary)),
                             nearby_ids=' '.join(sorted(keys - primary))))
    patterns.sort(key=lambda r: (r['evidence'], -r['watched'], r['value'], r['context']))
    return locations, dossiers, patterns


def registration_history(bundle, facilities):
    """An office ID survives corrections. It must never substitute for the matched facility."""
    registry = {}
    for row in facilities:
        if row['id'] in registry:
            raise ValueError('Duplicate state registration ' + row['id'])
        registry[row['id']] = row
    links = defaultdict(list)
    nearby = {z['zip'] for z in bundle['zips'] if z.get('nearby')}
    for office in bundle['offices']:
        if office.get('facility'):
            links[office['facility']].append(office['id'])
    result = []
    for office in bundle['offices']:
        match = re.fullmatch(r'iema-([0-9]{7})', office['id'])
        if not match or match[1] == office.get('facility'):
            continue
        fid = match[1]
        item = {k: office.get(k) for k in CONTACT}
        item.update(nearby=office['zip'] in nearby, map_source=(office.get('geo') or {}).get('source'),
                    matched_facility=office.get('facility'), registered_id=fid,
                    matched_ids=' '.join(sorted(links[fid])), matches='missing',
                    review_date=office['sources'].get('review'), prior_reason=office.get('note'),
                    registered_link=FACILITIES + 'Facility?facilityId=' + fid)
        if fid in registry:
            row = registry[fid]
            a, b = site(office), site(row)
            n = phone(row.get('phone'))
            number = bool(n and n == phone(office['phone']))
            address = a.valid and b.valid and compatible(a, b, matched_phone=number)
            if address:
                matches = 'both' if number else 'address'
            else:
                matches = 'phone' if number else 'neither'
            item.update(registered_name=row['name'], registered_status=row['status'],
                        registered_active=row['active'], registered_date=row['fetched'][:10],
                        registered_address=row['address'], registered_zip=row['zip'], registered_phone=tel(n),
                        same_name=compact(row['name']).casefold() == compact(office['name']).casefold(),
                        related_name=related(office['name'], row['name']),
                        address_match=address, same_unit=bool(address and a.unit and a.unit == b.unit),
                        matches=matches)
        result.append(item)
    order = ('neither', 'missing', 'address', 'phone', 'both')
    return sorted(result, key=lambda r: (r['nearby'], order.index(r['matches']),
                                         bool(r.get('same_name') or r.get('related_name')), r['zip'], r['id']))


def evidence_key(item):
    """Compare the office, original registration and current matches, ignoring retrieval dates."""
    fields = ['id', 'name', 'address', 'city', 'zip', 'phone', 'website', 'registered_id',
              'registered_name', 'registered_address', 'registered_zip', 'registered_phone',
              'registered_status', 'registered_active', 'matched_facility', 'matched_ids', 'matches']
    return fingerprint({key: item.get(key) for key in fields})


def annotate_history(history, assessments, as_of):
    """Carry the prior explanation next to each flag. No automatic decision or suppression."""
    latest = {}
    for review in assessments:
        key = review['id']
        day = date.fromisoformat(review['checked'])
        if day > as_of:
            continue
        if key not in latest or review['checked'] >= latest[key]['checked']:
            latest[key] = review
    for item in history:
        row = latest.get(item['id'])
        if not row:
            yield dict(item, review_state='unreviewed')
            continue
        if evidence_key(item) != row['evidenceKey']:
            state = 'changed'
        elif row['assessment'].endswith('_unresolved'):
            state = 'unresolved'
        else:
            state = 'reviewed'
        yield dict(item, review_state=state, assessment=row['assessment'], assessed_on=row['checked'],
                   assessment_note=row['note'], assessment_links=' '.join(row['links']))


def write(out):
    run = load(out / 'run.json')
    for name in ('edition.json', 'recheck.jsonl', 'profile-research.jsonl'):
        if run['files'].get(name) != digest(out / name):
            raise ValueError('Run files changed. Rebuild the directory before creating work lists.')
    bundle = load(out / 'edition.json')
    validate(bundle)
    edition = encode(bundle)[0]
    if run['edition'] != edition:
        raise ValueError('Run manifest does not describe this edition')
    locations, dossiers, patterns = prepare(bundle, lines(out / 'profile-research.jsonl'),
                                             lines(out / 'recheck.jsonl'))
    facilities = out / 'iema.jsonl'
    if facilities.name in run['files'] and (
            not facilities.is_file() or digest(facilities) != run['files'][facilities.name]):
        raise ValueError('State registration file changed. Rebuild before comparing contacts.')
    history = registration_history(bundle, lines(facilities) if facilities.name in run['files'] else ())
    reports = sorted((ROOT / 'directory' / 'quality').glob('*/contact-history.jsonl'))
    assessments = (r for path in reports for r in lines(path))
    history = list(annotate_history(history, assessments, date.fromisoformat(bundle['asOf'])))
    dest = out / 'handoff' / edition
    dest.mkdir(exist_ok=True, parents=True)
    report(dest / 'locations.csv', locations, ['task', 'question', 'flags'] + CONTACT + [
        'neighbor_ids', 'shared_line_ids', 'reviewed', 'prior_reason', 'compare_sources'])
    report(dest / 'dossiers.csv', dossiers, CONTACT + [
        'missing', 'pending', 'stale', 'host', 'topics', *BASIC, 'listing_refs',
        'review_date', 'reason', 'contact_sources'])
    report(dest / 'patterns.csv', patterns, [
        'evidence', 'value', 'context', 'watched', 'nearby', 'watched_ids', 'nearby_ids'])
    report(dest / 'registration-history.csv', history, CONTACT + [
        'matches', 'address_match', 'same_unit', 'same_name', 'related_name', 'matched_facility', 'registered_id',
        'registered_name', 'registered_address', 'registered_zip', 'registered_phone', 'registered_status',
        'registered_active', 'registered_date', 'registered_link', 'matched_ids', 'review_date', 'prior_reason']
        + REVIEW_COLUMNS)
    counts = Counter(r['task'] for r in locations if not r['nearby'])
    dump(dest / 'summary.json', dict(edition=edition, asOf=bundle['asOf'], watched=bundle['market'],
         watchedChecks=counts, dossiers=len(dossiers), groups=len(patterns),
         registrationHistory=Counter(r['matches'] for r in history),
         registrationReviews=Counter(r['review_state'] for r in history),
         warning='Review prompts only. A flag can be explained by an existing decision. Shared hosts, '
                 'building addresses and provider listings cannot establish ownership, network status or volume.'))
    print('Private work lists', dest)
    print('Watched location prompts', dict(counts), 'All dossiers', len(dossiers), 'Evidence groups', len(patterns))
    return dest
