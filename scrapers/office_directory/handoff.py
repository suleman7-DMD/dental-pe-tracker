"""Create private, repeatable work lists. No network, journal updates or changes to an edition."""
from collections import Counter, defaultdict

from .identity import phone, site
from .notes import binding
from .release import report, validate
from .sites import domain
from .sources import digest, dump, lines, load
from .store import encode

LOCATION_FLAGS = {'possible_move', 'other_location', 'closed_listing', 'unit_conflict',
                  'map_conflict', 'missing_unit', 'branch_contact', 'shared_phone'}
CONTACT = ['id', 'name', 'address', 'city', 'zip', 'phone', 'website', 'nearby', 'grade', 'map_source']
BASIC = ('payment', 'team', 'affiliation', 'history')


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
    dest = out / 'handoff' / edition
    dest.mkdir(exist_ok=True, parents=True)
    report(dest / 'locations.csv', locations, ['task', 'question', 'flags'] + CONTACT + [
        'neighbor_ids', 'shared_line_ids', 'reviewed', 'prior_reason', 'compare_sources'])
    report(dest / 'dossiers.csv', dossiers, CONTACT + [
        'missing', 'pending', 'stale', 'host', 'topics', *BASIC, 'listing_refs',
        'review_date', 'reason', 'contact_sources'])
    report(dest / 'patterns.csv', patterns, [
        'evidence', 'value', 'context', 'watched', 'nearby', 'watched_ids', 'nearby_ids'])
    counts = Counter(r['task'] for r in locations if not r['nearby'])
    dump(dest / 'summary.json', dict(edition=edition, asOf=bundle['asOf'], watched=bundle['market'],
         watchedChecks=counts, dossiers=len(dossiers), groups=len(patterns),
         warning='Review prompts only. A flag can be explained by an existing decision. Shared hosts, '
                 'building addresses and provider listings cannot establish ownership, network status or volume.'))
    print('Private work lists', dest)
    print('Watched location prompts', dict(counts), 'All dossiers', len(dossiers), 'Evidence groups', len(patterns))
    return dest
