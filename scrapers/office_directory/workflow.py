"""Resumable collection, comparisons and integrity reports for the Chicago office edition."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
from pathlib import Path

from . import benefits, children, county, equipment, exchange, fieldwork, geo, licenses, notes, overture, postal, rosters, sites, sources, store
from .identity import GP_NETWORK, phone, site
from .release import build, report, validate
from .sources import ROOT, digest, dump, load, lines, now


def complete(out, name):
    data = out / (name + '.jsonl')
    meta = out / (name + '.meta.json')
    return data.exists() and meta.exists() and digest(data) == load(meta)['sha256']


def fetch_places(out, zips):
    if complete(out, 'leads'):
        return load(out / 'leads.meta.json')['release']
    version = overture.release()
    print('Downloading regional places from Overture', version)
    overture.extract(out, version, 'places')
    overture.prepare_places(out, zips, version)
    return version


def fetch_sites(out, workers):
    (out / 'sites.meta.json').unlink(missing_ok=True)
    sites.crawl(out, workers=workers)
    sites.crawl(out, workers=workers, urls=sites.discover(out), cache='sites-more.jsonl')
    sites.branches(out, workers)
    sites.retry_network(out, workers)
    sites.revisit_changes(out)
    sites.seal(out)


def enrich(out, today, workers):
    """Run optional passes after resolution. No API models or paid services."""
    from .evidence import Evidence
    from .resolve import Resolver
    e = Evidence(out, today)
    offices = Resolver(e, load(out / 'zips.json')).run()
    with ThreadPoolExecutor(max_workers=4) as pool:
        sites_task = pool.submit(fieldwork.collect, out, offices, min(12, workers))
        tasks = {}
        if not complete(out, 'plans'):
            tasks['plans'] = pool.submit(benefits.collect, out, today)
        if not complete(out, 'children'):
            tasks['children'] = pool.submit(children.collect, out)
        for name in exchange.INDEX:
            tasks[name] = pool.submit(exchange.collect_optional, out, name, today)
        for name, task in tasks.items():
            try:
                task.result()
            except (ImportError, ValueError) as exc:
                print(f'Optional {name} source unavailable. {exc} Rerun enrich to resume.')
        sites_task.result()
    rosters.collect(out, today)


def collect(out: Path, axle: Path | None, workers: int):
    zips = store.previous(out)
    live, _ = store.read_active()
    dump(out / 'published-sites.json', sorted({r['website'] for r in live['offices'] if r.get('website')})
         if live else [])
    if axle:
        sources.axle(out, zips, axle)
    elif (out / 'axle.jsonl').exists():
        print('Reusing staged commercial records in this run. Use a new run to omit them.')
    else:
        print('Public sources and prior research. No commercial import needed.')
    if not 1 <= workers <= 16:
        raise ValueError('Choose between 1 and 16 web workers')
    # Each source writes its own resumable files. No database edits here.
    with ThreadPoolExecutor(max_workers=5) as pool:
        post = pool.submit(postal.collect, out, zips)
        facilities = None if complete(out, 'iema') else pool.submit(sources.facilities, out, zips)
        plans = pool.submit(sources.networks, out, zips, dt.date.today().year)
        providers = None if complete(out, 'nppes') else pool.submit(sources.nppes, out, zips)
        places = pool.submit(fetch_places, out, zips)
        places.result()
        fetch_sites(out, workers)
        plans.result()
        if providers:
            providers.result()
        if (not complete(out, 'idfpr') or load(out / 'idfpr.meta.json')['nppes'] != digest(out / 'nppes.jsonl')):
            licenses.collect(out)
        if facilities:
            facilities.result()
        post.result()


def map_addresses(out: Path):
    version = load(out / 'leads.meta.json')['release']
    plans = [r for name in ('bcbsil', 'dominion') for r in lines(out / (name + '.jsonl'))
             if set(r['specialties']) & GP_NETWORK]
    old = [r for r in load(out / 'baseline.json')['visible']
           if (r.get('web_check') or {}).get('effect', '').startswith('open')]
    facility = list(lines(out / 'iema.jsonl'))
    pilot = [r for r in load(out / 'office_census_candidates.json') if r['queue_state'] == 'CONFIRMED_OPERATING_GP']
    reviews = [r for r in lines(ROOT / 'directory/reviews.jsonl') if r['action'] == 'include']
    primary = plans + old + facility + pilot + reviews
    wider = primary + list(lines(out / 'leads.jsonl')) + list(lines(out / 'nppes.jsonl'))
    alternatives = geo.address_variants(wider)
    wider += alternatives
    # The open-data join requests house numbers and ZIPs, never names or phones.
    target_keys = {(a.zip, a.house) for r in wider if (a := site(r)).valid}
    target_hash = out / 'target-keys.json'
    keys = dict(release=version, gridNumbers=True, units=True, targets=sorted('|'.join(pair) for pair in target_keys))
    if not (out / 'om_geo.jsonl').exists() or not target_hash.exists() or load(target_hash) != keys:
        overture.extract(out, version, 'addresses', wider)
        dump(target_hash, keys)
    overture.national_points(out, wider, version)
    geo.national_variants(out, wider)
    geo.county_points(out, wider)
    county.collect(out, wider)
    geo.geocode(out, primary + alternatives)


def profile_changes(before, after):
    """Include expiring or rebound observations even when contacts stayed identical."""
    def parts(row):
        profile = row.get('profile', {})
        items = {key: value for key, value in profile.items() if key != 'notes'}
        items.update({'note.' + v['kind']: v for v in profile.get('notes', ())})
        return items

    for key in sorted(before.keys() | after.keys()):
        left, right = before.get(key, {}), after.get(key, {})
        a, b = parts(left), parts(right)
        for field in sorted(a.keys() | b.keys()):
            if a.get(field) == b.get(field):
                continue
            yield dict(id=key, name=(right or left)['name'], zip=(right or left)['zip'], field=field,
                       change='added' if field not in a else 'lost' if field not in b else 'changed',
                       contact='entered' if not left else 'left' if not right else
                               'rebound' if notes.binding(left) != notes.binding(right) else 'same',
                       old=json.dumps(a[field], ensure_ascii=False, sort_keys=True) if field in a else '',
                       new=json.dumps(b[field], ensure_ascii=False, sort_keys=True) if field in b else '')


def compare(out, bundle, before):
    """Diff actual editions by stable ID. An exit is a change in listing status, never a closure claim."""
    if before is None:
        print('No previous edition to compare.')
        return
    a = {r['id']: r for r in before['offices']}
    b = {r['id']: r for r in bundle['offices']}
    events = []
    for key in sorted(a.keys() | b.keys()):
        old, new = a.get(key), b.get(key)
        if not old:
            kind = 'entered'
        elif not new:
            kind = 'left'
        else:
            changes = [field for field in ('name', 'address', 'city', 'zip', 'grade', 'website', 'geo')
                       if old.get(field) != new.get(field)]
            if phone(old['phone']) != phone(new['phone']):
                changes.append('phone')
            if not changes:
                continue
            kind = 'changed ' + ', '.join(changes)
        entry = dict(id=key, change=kind)
        for prefix, row in [('old', old), ('new', new)]:
            if row:
                entry.update({prefix + '_' + f: row[f] for f in ['zip', 'name', 'address', 'phone', 'grade']})
        events.append(entry)
    report(out / 'changes.csv', events, ['id', 'change'] + [
        prefix + '_' + field for field in ('zip', 'name', 'address', 'phone', 'grade') for prefix in ('old', 'new')])
    counts = Counter(e['change'].split()[0] for e in events)
    print(f"Compared with {before['asOf']}: {counts['entered']} entered, {counts['left']} left, "
          f"{counts['changed']} changed. See changes.csv.")
    deltas = list(profile_changes(a, b))
    report(out / 'profile-changes.csv', deltas, ['id', 'name', 'zip', 'field', 'change', 'contact', 'old', 'new'])
    counts = Counter(r['change'] for r in deltas)
    print(f"Profile fields: {counts['added']} added, {counts['lost']} lost, "
          f"{counts['changed']} changed. See profile-changes.csv.")


def inventory(out, bundle, as_of):
    files = [p for p in out.iterdir() if p.suffix in ('.jsonl', '.json') and
             (p.name in ('baseline.json', 'checks.json', 'zips.json', 'published-sites.json', 'office_census_candidates.json',
                         'job_hunt_verification.json', 'edition.json') or p.name.endswith('_geocodes.json')
              or p.suffix == '.jsonl' or p.name.endswith('.meta.json'))]
    files += [ROOT / 'directory/reviews.jsonl', ROOT / 'directory/map-points.json']
    files.extend(path for path in (notes.JOURNAL, equipment.LEDGER) if path.is_file())
    source_dates = {}
    for family in ['iema', 'nppes', 'idfpr', 'bcbsil', 'dominion', 'leads', 'axle', 'postal',
                   'plans', 'children', 'fieldwork', 'cook', 'county', 'census']:
        path = out / (family + '.meta.json')
        if path.exists():
            item = load(path)
            source_dates[family] = {k: item[k] for k in ('source', 'rows', 'completed', 'release', 'file') if k in item}
    key, _ = store.encode(bundle)
    dump(out / 'run.json', dict(edition=key, ranAt=now(), asOf=as_of.isoformat(), sources=source_dates,
                                summary=bundle['summary'], market=bundle['market'], review=len(bundle['review']),
                                files={p.name: digest(p) for p in sorted(files)}))
    print('Edition', key)
    print('Private reports in', out)


def prepare(out, as_of, publish=False, offline=False, previous_state=None):
    if publish:
        from .release import verify_collection
        verify_collection(out, as_of)
    if not offline:
        previous, current_id = previous_state or store.read_active()
    bundle = build(out, as_of)
    from .readback import check_note_links
    check_note_links(bundle, preview=True)  # store.publish checks the live projection before activation
    inventory(out, bundle, as_of)
    if not offline:
        compare(out, bundle, previous)
        if publish:
            validate(bundle, publish=True)
            store.publish(bundle, expected=current_id or '')
            store.verify(bundle)
            return bundle
    print('Preview only. The live directory is unchanged.')
    return bundle
