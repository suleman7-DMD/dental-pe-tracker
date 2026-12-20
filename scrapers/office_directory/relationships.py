"""Offline, private research graph. No output is an input to the publisher."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import datetime as dt
import json
import os
from pathlib import Path
import re
import tempfile

from . import notes, sites, sources
from .decisions import NPI_PAGE
from .evidence import current
from .identity import compact, phone, site


def recruiting_tenant(url):
    """Never connect offices through a generic ATS hostname or an applicant URL."""
    if not sites.public_url(url):
        return None
    match = re.fullmatch(
        r'https://recruiting\.paylocity\.com/recruiting/jobs/(?:list|all)/'
        r'(\d{1,12}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})/([a-z0-9-]+)/?', url, re.I)
    if match:
        return 'paylocity/' + match[1].lower() + '/' + match[2].lower()
    return None


def named(organization, text):
    name = compact(organization)
    return bool(name and re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', compact(text), re.I))


def leads(groups, checked, known):
    """Rank follow-up only. Evidence from the same site can be correlated.

    Require a unique observed supporter and multiple reviewed peers for a
    signal. Never classify a generic domain, platform or roster as a DSO.
    """
    suggestions = defaultdict(list)
    for (kind, label), entries in sorted(groups.items()):
        if kind not in ('recruiter', 'copy'):
            continue
        anchors = entries.intersection(checked)
        if len(anchors) < 2 or len({checked[k] for k in anchors}) != 1:
            continue
        organization = checked[min(anchors)]
        for k in entries.difference(known):
            suggestions[k, organization].append(dict(kind=kind, label=label, anchors=len(anchors)))
    return [dict(office=k, candidate=org, signals=v, status=(
        'strong_lead' if {a['kind'] for a in v} == {'recruiter', 'copy'} else 'weak_lead'))
        for (k, org), v in sorted(suggestions.items())]


def metadata_street(a, b):
    """A one-letter spelling variant can trigger a prompt, never a contact merge."""
    if not (a.valid and b.valid) or (a.zip, a.house) != (b.zip, b.house):
        return None
    if a.street == b.street:
        return 'exact'
    left, right = a.street.split(), b.street.split()
    if len(left) != len(right):
        return None
    different = [(x, y) for x, y in zip(left, right) if x != y]
    if len(different) != 1:
        return None
    x, y = different[0]
    if (len(x) == len(y) and len(x) >= 7 and x.isalpha() and y.isalpha()
            and sum(i != j for i, j in zip(x, y)) == 1):
        return 'spelling'
    return None


def metadata_checks(page, ids, offices):
    """Conflicting structured contacts. Keep the displayed patient number."""
    if not page.get('visible_only') or not page.get('phones'):
        return
    for card in page.get('cards', []):
        number = phone(card.get('phone'))
        if not number or number in page['phones'] or not card.get('zip') or not card.get('address'):
            continue
        a = site(card)
        if a.conflict or not a.valid:
            continue
        local = [(k, level) for k in ids if (level := metadata_street(a, site(offices[k])))]
        if len(local) != 1:
            continue
        k, level = local[0]
        office = offices[k]
        b, line = site(office), phone(office.get('phone'))
        if b.conflict or (a.unit and b.unit and a.unit != b.unit) or not line or line not in page['phones']:
            continue
        yield k, number, level


def graph(bundle, *, supports=(), registrations=(), pages=(), observations=()):
    """Edges use stable office IDs. The source URL also serves as an evidence node.

    A brand or name is a label, never a unique person or a corporate identifier.
    A registry contact is historical even when its phone and suite agree.
    """
    today = dt.date.fromisoformat(bundle['asOf'])
    offices = {o['id']: o for o in bundle['offices']}
    by_host, contacts = defaultdict(list), defaultdict(list)
    edges, groups = [], defaultdict(set)
    support_notes, verified, archives = {}, {}, {}
    prompts = defaultdict(set)

    def connect(k, relation, target, status, url, date, **attributes):
        edges.append(dict(office=k, relation=relation, target=target, status=status,
                          evidence=url, date=date, **attributes))
        if relation in ('domain', 'recruiter', 'name_on_roster', 'copy', 'support', 'registered_entity',
                        'network_name', 'historical_affiliation'):
            groups[relation, target].add(k)

    for k, o in offices.items():
        a, number = site(o), phone(o.get('phone'))
        if a.valid and not a.conflict and number:
            contacts[a.building, a.unit, number].append(k)
        u = o.get('website')
        connect(k, 'practice_label', o['name'], 'directory', u, bundle['asOf'], bind=notes.binding(o))
        if u and sites.public_url(u):
            h = sites.domain(u)
            by_host[h].append(k)
            connect(k, 'domain', h, 'directory', u, bundle['asOf'])
        for n in (o.get('profile') or {}).get('notes', []):
            connect(k, 'citation', n['link'], n['scope'], n['link'], n['date'], topic=n['kind'])
            if n['kind'] == 'affiliation' and 'dso' in n['tags']:
                support_notes[k] = n

    for r in supports:
        k = r['id']
        n = support_notes.get(k)
        if (n and r['bind'] == notes.binding(offices[k]) and r['checked'] == n['date']
                and named(r['support'], n['text']) and sites.public_url(n['link'])
                and current(r['checked'], today, notes.MAX_AGE['affiliation'])
                and n['link'] in (r.get('branch'), r.get('group'), r.get('affiliation'))):
            if k in verified and verified[k] != r['support']:
                raise ValueError('Conflicting support records for ' + k)
            if k not in verified:
                connect(k, 'support', r['support'], 'documented', n['link'], n['date'], scope=n['scope'])
            verified[k], archives[k] = r['support'], r

    for r in registrations:
        a, number = site(r), phone(r.get('phone'))
        ids = contacts.get((a.building, a.unit, number), ())
        if a.conflict or len(ids) != 1 or not re.fullmatch(r'[12]\d{9}', r['npi']):
            continue
        relation = 'registered_entity' if r.get('org') else 'registered_clinician'
        connect(ids[0], relation, r['npi'], 'reference_only', NPI_PAGE + r['npi'], r.get('updated'),
                organization=r.get('org') or None)

    # Rare language is a way to find candidates, never a support assertion.
    for crawl in pages:
        if not current(crawl['fetched'], today, 90):
            continue
        for pg in crawl['pages']:
            if pg.get('blocked') or not sites.public_url(pg.get('url')) or sites.domain(pg['url']) != crawl['host']:
                continue
            for k, number, level in metadata_checks(pg, by_host.get(crawl['host'], ()), offices):
                prompts[k, number].add((pg['url'], crawl['fetched'][:10], level))
            text = (str(pg.get('contact', '')) + ' ' + str(pg.get('topics', {}))).lower()
            for token in ('orahh', 'devoted health (dd'):
                if token in text:
                    for k in by_host.get(crawl['host'], ()):
                        connect(k, 'copy', token, 'weak_lead', pg['url'], crawl['fetched'][:10])

    for r in observations:
        k = r['id']
        if (k not in offices or r['bind'] != notes.binding(offices[k]) or not sites.public_url(r['link'])
                or not current(r['checked'], today, 90)):
            continue
        if r['relation'] == 'recruiter':
            target = recruiting_tenant(r['target'])
            if not target or k not in by_host.get(sites.domain(r['link']), ()):
                continue
        elif r['relation'] in ('network_name', 'historical_affiliation'):
            # An archived URL alone cannot create a new relationship. Require
            # the named relationship in the current reviewed practice text.
            n = support_notes.get(k)
            target = compact(r['target'])
            if (k not in verified or not target or r['checked'] != n['date']
                    or r['link'] != archives[k].get('affiliation')
                    or not named(target, n['text'])):
                continue
            old = r['relation'] == 'historical_affiliation'
            attrs = dict(scope=n['scope'], support=verified[k])
            if old:
                y = r.get('year')
                if type(y) is not int or not 1900 <= y <= today.year or str(y) not in n['text']:
                    continue
                attrs['year'] = y
            connect(k, r['relation'], target, 'historical' if old else 'documented',
                    r['link'], r['checked'], **attrs)
            continue
        elif r['relation'] == 'name_on_roster':
            target = compact(r['target']).casefold()
            if len(target.split()) < 2:
                continue
        else:
            raise ValueError('Unsupported relationship type')
        connect(k, r['relation'], target, 'lead', r['link'], r['checked'])

    clusters = [dict(relation=rel, target=value, offices=sorted(keys)) for (rel, value), keys in sorted(groups.items())
                if len(keys) > 1]
    contact_checks = [dict(office=k, metadataNumber=n, status='check_only',
                           sources=[dict(url=u, fetched=d, street=level) for u, d, level in sorted(v)])
                      for (k, n), v in sorted(prompts.items())]
    return dict(asOf=bundle['asOf'], offices=len(offices), edges=edges, clusters=clusters,
                candidates=leads(groups, verified, support_notes), contactChecks=contact_checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--support', type=Path, required=True)
    parser.add_argument('--observations', type=Path)
    args = parser.parse_args()
    run = args.run.resolve()
    if not run.is_relative_to((sources.ROOT / 'data/office_directory').resolve()):
        parser.error('Use a local office directory run for private results.')
    pages = (r for name in ('sites', 'fieldwork') for r in sources.lines(run / (name + '.jsonl')))
    result = graph(sources.load(run / 'edition.json'), supports=sources.lines(args.support), pages=pages,
                   registrations=sources.lines(run / 'nppes.jsonl'),
                   observations=sources.lines(args.observations) if args.observations else ())
    with tempfile.NamedTemporaryFile('w', dir=run, delete=False) as f:
        json.dump(result, f, ensure_ascii=False)
    os.replace(f.name, run / 'research-graph.json')
    print('Offices', result['offices'], 'edges', len(result['edges']),
          'shared targets', dict(Counter(r['relation'] for r in result['clusters'])),
          'research leads', dict(Counter(r['status'] for r in result['candidates'])),
          'metadata checks', len(result['contactChecks']))


if __name__ == '__main__':
    main()
