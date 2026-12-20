"""Rank the remaining questions and prepare small private, resumable research packets."""
from __future__ import annotations

import json
from collections import defaultdict
from urllib.parse import quote_plus

from .evidence import related
from .identity import compatible, phone, site, tel
from .sites import domain, normalize
from .sources import emit, lines, load

BUCKETS = ('evidence', 'conflict', 'unconfirmed', 'overlap')
CONFLICTS = {'possible_move', 'prior_removal', 'prior_phone_conflict', 'conflict', 'mixed_specialties',
             'phone_alias', 'suite_occupied', 'suite_uncertain', 'operating_status'}


def public_context(x):
    result = []
    if x['pages']:
        result.append('site')
    if x['specific']:
        result.append('general_npi')
    if x['gp_ids']:
        result.append('dental_plan')
    if x['facilities']:
        result.append('facility')
    if x['leads']:
        result.append('listing')
    return result


def alternatives(e, a, n):
    """Surface other published phones for a compatible office. Do not count them as evidence for n."""
    choices = defaultdict(set)
    for family in ('cards', 'leads', *e.plan_names, 'nppes'):
        for row in e.by_house[family][a.zip, a.house]:
            number = phone(row.get('phone'))
            if number and number != n and compatible(a, site(row), matched_phone=True):
                choices[number].add(family)
    result = []
    for number, families in sorted(choices.items()):
        x = e.proof(a, number)
        if not (x['pages'] or x['leads'] or (x['gp_ids'] and x['general'])):
            continue
        result.append(dict(phone=tel(number), matches=sorted(families), signals=public_context(x),
                           site=x['pages'][0]['url'] if x['pages'] else None))
    return sorted(result, key=lambda r: (not r['site'], -len(r['signals']), r['phone']))[:4]


def packet(res, item):
    e = res.e
    a, n = site(item), phone(item['phone'])
    x = e.proof(a, n)
    context = public_context(x)
    match = res.rows.get(item.get('match'))
    alt = [] if match else alternatives(e, a, n)
    if alt:
        context.append('different_contact')
    if match:
        bucket = 'overlap'
    elif item['reason'] in CONFLICTS or x['spec_npi'] or x['specialty_site']:
        bucket = 'conflict'
    elif (x['pages'] or item['source'] == 'lead' or
          (item['source'] == 'iema' and (alt or x['specific'] or x['leads'])) or
          (x['specific'] or x['gp_ids']) and (x['facilities'] or x['leads'])):
        bucket = 'evidence'
    else:
        bucket = 'unconfirmed'
    links = []
    for page in x['pages']:
        if not any(domain(link) == domain(page['url']) for link in links):
            links.append(page['url'])
    # A same-brand contact on another street is a lead about a move or a branch, never an automatic link.
    other = []
    for page in e.pages.get(n, []):
        if page['url'] in links or not related(item.get('name'), page['title']):
            continue
        if not any(domain(link) == domain(page['url']) for link in other):
            other.append(page['url'])
    query = ' '.join(v for v in [item.get('name'), a.display if a.valid else '', item['zip'], 'IL dentist'] if v)
    task = dict(id=item['id'], bucket=bucket, reason=item['reason'], source=item['source'], zip=a.zip,
                city=item['city'], name=item['name'], address=item['address'], phone=item['phone'],
                signals=context, sites=links[:4], differentContacts=alt, possibleOtherSites=other[:3],
                search='https://www.google.com/search?q=' + quote_plus(query))
    if item.get('url'):
        task['sourceLink'] = item['url']
    redirect_hosts = {target for row in x['leads'] for raw in row.get('websites', [])
                      if (url := normalize(raw)) for target in e.redirect_hosts.get(domain(url), ())}
    if redirect_hosts:
        task['redirectHosts'] = sorted(redirect_hosts)[:4]
    if match:
        task['compare'] = {k: match[k] for k in ('id', 'name', 'address', 'zip', 'phone', 'website')}
    if x['general']:
        task['dentistNpis'] = sorted(x['specific'] or x['general'])[:4]
    if x['spec_npi']:
        task['specialistNpis'] = sorted(x['spec_npi'])[:4]
    if x['check_providers']:
        task['checkPractitionerLinks'] = True
    return task


def order(p):
    return (BUCKETS.index(p['bucket']), not bool(p['sites']), -len(p['signals']),
            p['source'] != 'iema', p['zip'], p['id'])


def write(out, packets):
    with (out / 'research.jsonl').open('w') as f:
        for task in sorted(packets, key=order):
            emit(f, task)


def show(out, limit, zip_code=None, bucket=None, location=None, recheck=None, discover=False):
    path = out / ('discoveries.jsonl' if discover else 'recheck.jsonl' if recheck else 'research.jsonl')
    if not path.is_file():
        raise ValueError('Run build before requesting a research packet.')
    shown = []
    for task in lines(path):
        if recheck and recheck != 'all' and recheck not in task['checks']:
            continue
        if zip_code and task['zip'] != zip_code or bucket and task['bucket'] != bucket:
            continue
        if location and task['id'] != location:
            continue
        print(json.dumps(task, ensure_ascii=False))
        shown.append(task)
        if len(shown) >= limit:
            break
    if not shown and location and not recheck and not bucket and not discover:
        for row in load(out / 'edition.json')['offices']:
            if row['id'] == location and (not zip_code or row['zip'] == zip_code):
                task = {k: row.get(k) for k in ('id', 'name', 'address', 'city', 'zip', 'phone', 'website', 'links', 'sources')}
                shown.append(task)
                print(json.dumps(task, ensure_ascii=False))
                break
    if not shown:
        print('No remaining items for these filters.')
    return shown
