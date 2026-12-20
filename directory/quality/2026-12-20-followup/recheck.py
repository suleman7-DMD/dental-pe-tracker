"""Offline consistency and evidence overlaps for an edition. Emits aggregate counts only."""
from collections import Counter
import json
from pathlib import Path
import sys

from scrapers.office_directory import identity, notes, release, sites, store
from scrapers.office_directory.sources import load, NEARBY


def repeated(keys):
    counts = [n for k, n in Counter(keys).items() if k and n > 1]
    return dict(groups=len(counts), offices=sum(counts))


def count_contacts(rows):
    points = [(identity.site(r), identity.phone(r['phone'])) for r in rows]
    return dict(
        offices=len(rows),
        sameSiteAndPhone=repeated(points),
        sameBuildingAndPhone=repeated((a.building, n) for a, n in points),
        sameBuildingAndName=repeated((a.building, identity.compact(r['name']).casefold())
                                     for (a, _), r in zip(points, rows)),
        sameRegistration=repeated(r.get('facility') for r in rows),
        sameSiteIncludingUnit=repeated(a for a, _ in points),
        sameBuilding=repeated(a.building for a, _ in points),
        samePhone=repeated(n for _, n in points),
    )


def report(bundle):
    release.validate(bundle)
    rows = bundle['offices']
    release.check_office_links(rows)
    market = [r for r in rows if r['zip'] not in NEARBY]
    by_office = {r['id']: {t for n in r.get('profile', {}).get('notes', []) for t in n['tags']}
                 for r in rows}
    tests = [*notes.DISPUTES, {'single_site', 'multi_site'}, {'solo', 'owner_associate'},
             {'independent', 'dso'}]
    # These are review prompts. Distinct plan/product scopes can explain apparent disagreements.
    review = sum(any(pair <= labels for pair in tests) for labels in by_office.values())
    tags = [by_office[r['id']] for r in market]
    counts = {}
    for parent, others in [('fee_for_service', ['network', 'out_of_network', 'claims']),
                           ('dso', ['local_brand', 'national_brand']),
                           ('solo', ['single_site', 'multi_site'])]:
        subset = [s for s in tags if parent in s]
        counts[parent] = dict(offices=len(subset), alsoTagged={t: sum(t in s for s in subset) for t in others})
    # A host identifies a website, not an organization. Restrict this test to office-level payment evidence.
    yes, no = set(), set()
    for r in market:
        if not r.get('website'):
            continue
        for fact in r.get('profile', {}).get('notes', []):
            if fact['kind'] != 'payment' or fact['scope'] != 'office':
                continue
            if set(fact['tags']) & {'medicaid', 'adult_medicaid', 'kids_medicaid'}:
                yes.add(sites.domain(r['website']))
            if 'no_medicaid' in fact['tags']:
                no.add(sites.domain(r['website']))
    return dict(revision=store.encode(bundle)[0], asOf=bundle['asOf'],
                includingNearby=count_contacts(rows), watched=count_contacts(market),
                passedReleaseAndWithheldLinkChecks=True, conflictingLabelSetsIncludingNearby=review,
                watchedTagOverlap=counts, watchedDomainsWithBothMedicaidPolicies=len(yes & no))


if __name__ == '__main__':
    print(json.dumps(report(load(Path(sys.argv[1]))), indent=2))
