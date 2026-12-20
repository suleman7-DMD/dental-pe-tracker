"""Public projection and address-conflict regressions using fictional offices."""
import datetime as dt
from collections import defaultdict
from types import SimpleNamespace
from unittest import TestCase

from scrapers.office_directory.decisions import NPI_PAGE, check_neighbors, preserve_review, validate_decision
from scrapers.office_directory.identity import site, phone
from scrapers.office_directory.notices import withhold
from scrapers.office_directory.release import SCHEMA, safe_cell, summary, validate
from scrapers.office_directory.resolve import (
    Resolver, clinical_evidence, current_contact, independent_neighbors, preferred_page, separate_booking_pages,
    unresolved_neighbors, verify_suite_registration,
)
from scrapers.office_directory.sources import FACILITIES
from scrapers.office_directory.store import decode, encode


DATE = '2026-12-19'


def office(number, **kwargs):
    row = dict(
        id=f'office-{number}', name=f'Example{number} Dental', address='555 N Sample Ave',
        city='Chicago', zip='60602', phone=f'(312) 555-01{number:02d}', rule='manual',
        grade='reviewed', website=None, facility=str(100 + number), geo=None,
        sources={'iema': DATE, 'review': DATE, 'nppes': DATE},
        links=[f'https://example.org/address/{number}'],
    )
    return dict(row, **kwargs)


def bundle(*rows):
    zips = [dict(zip='60602', nearby=False, leads=0)]
    totals = summary(rows, zips)
    return dict(schema=SCHEMA, asOf=DATE, offices=list(rows), zips=zips,
                summary=totals, market=totals, review=[], sources={})


class PreviousReviewsTest(TestCase):
    def test_archive_is_not_a_source_of_facts(self):
        previous = office(1, rule='prior_web', legacy='old-id', links=[])
        validate(bundle(previous))
        for key in ('legacyDetail', 'year_established', 'ownership_tier', 'network', 'tier', 'established',
                    'web_check', 'network_id', 'note'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate(bundle(dict(previous, **{key: 'Legacy'})))

    def test_old_review_requires_current_contact_and_never_republishes_obsolete_links(self):
        for rule in ('prior_check', 'prior_web', 'pilot'):
            row = office(1, rule=rule)
            row.pop('links')
            validate(bundle(row))
            for bad in (dict(sources={'review': DATE}), dict(sources={'review': DATE, 'nppes': DATE}),
                        dict(website='https://example.org/'), dict(links=['https://example.org/'])):
                with self.subTest(rule=rule, bad=bad), self.assertRaises(ValueError):
                    validate(bundle(dict(row, **bad)))
            validate(bundle(dict(row, website='https://example.org/', grade='direct',
                                 sources={'review': DATE, 'site': DATE})))

    def test_no_inflation_from_duplicate_listings_within_one_source(self):
        proof = dict(pages=[], facilities=[], general=set(), gp={'a': {'a1', 'a2'}, 'b': set()})
        self.assertFalse(current_contact(proof))
        self.assertFalse(current_contact(dict(proof, pages=[{'change': True}])))
        self.assertTrue(current_contact(dict(proof, pages=[{'change': False}])))
        self.assertTrue(current_contact(dict(proof, facilities=[{'id': '123'}])))
        self.assertTrue(current_contact(dict(proof, general={'123'})))
        self.assertTrue(current_contact(dict(proof, gp={'a': {'123'}, 'b': {'123'}})))


class PatientPageTest(TestCase):
    def setUp(self):
        self.pages = [dict(url='https://prairie.org/' + path, gp=[] if path == 'contact-us/' else ['family dentistry'],
                           zips=['60004', '60602', '60467'])
                      for path in ['oak-lawn/', 'contact-us/', '', 'orland-park/contact-us/', 'old-town/']]

    def test_match_branch_before_footer_or_shortest_url(self):
        pick = preferred_page(self.pages, site(office(1, zip='60467')), 'Orland Park', 'Prairie')
        self.assertIs(pick, self.pages[3])
        self.assertIs(preferred_page(self.pages, site(office(1)), 'Chicago', 'Prairie - Old Town'), self.pages[4])

    def test_neutral_contact_page_beats_another_branch(self):
        self.assertIs(preferred_page(self.pages, site(office(1)), 'Chicago', 'Prairie'), self.pages[1])

    def test_city_substring_cannot_win_for_another_municipality_or_neighborhood(self):
        for city, other in (('Chicago', 'locations/chicago-heights'), ('Aurora', 'north-aurora'),
                            ('Chicago', 'location-chicago-lakeview')):
            pages = self.pages + [dict(self.pages[0], url='https://prairie.org/' + other)]
            with self.subTest(city=city, other=other):
                self.assertIs(preferred_page(pages, site(office(1)), city, 'Prairie'), self.pages[1])

    def test_recognized_domain_wins_over_similar_address(self):
        self.pages.append(dict(url='https://other.org/chicago/', gp=['general dentistry'], zips=['60602']))
        best = preferred_page(self.pages, site(office(1)), 'Chicago', 'Prairie', 'https://www.prairie.org/')
        self.assertIs(best, self.pages[1])


class SharedBuildingTest(TestCase):
    def setUp(self):
        self.first = office(1, independent_neighbors=['office-2'])
        self.other = office(2, independent_neighbors=['office-1'])

    def test_two_different_suites_need_no_special_handling(self):
        validate(bundle(office(1, address='555 N Sample Ave Ste 100'),
                        office(2, address='555 N Sample Ave Ste 101')))

    def test_confirming_a_suite_retires_only_the_obsolete_peer_exception(self):
        first = dict(self.first, address='555 N Sample Ave Ste 3')
        second = dict(self.other, address='555 N Sample Ave Ste 2', action='include', date=DATE)
        third = dict(office(3), action='include', date=DATE)
        index = {r['id']: r for r in (second, third)}
        today = dt.date.fromisoformat(DATE)
        self.assertEqual(unresolved_neighbors(first, list(index), index, today), ['office-3'])
        self.assertEqual(unresolved_neighbors(self.first, list(index), index, today), sorted(index))
        second['address'] = first['address']
        self.assertEqual(unresolved_neighbors(first, list(index), index, today), sorted(index))
        with self.assertRaises(ValueError):
            validate(bundle(first, self.other | {'address': first['address']}))

    def test_manual_decisions_must_identify_each_other(self):
        self.assertTrue(independent_neighbors(self.first, self.other))
        validate(bundle(self.first, self.other))
        for x, y in [(office(1), office(2)), (self.first, office(2)), (office(1), self.other)]:
            with self.subTest(x=x, y=y), self.assertRaises(ValueError):
                validate(bundle(x, y))
        with self.assertRaises(ValueError):
            validate(bundle(self.first))

    def test_three_offices_require_three_pairs(self):
        # A pair's approval does not extend to a third office in the same building.
        third = office(3, independent_neighbors=['office-1'])
        self.first['independent_neighbors'].append(third['id'])
        with self.assertRaises(ValueError):
            validate(bundle(self.first, self.other, third))
        third['independent_neighbors'].append(self.other['id'])
        self.other['independent_neighbors'].append(third['id'])
        validate(bundle(third, self.first, self.other))

    def test_cannot_bypass_suites_facilities_or_contact_checks(self):
        self.first.update(npi='1234567890', website='https://example.org/a',
                          clinicians=['1234567890'], address='555 N Sample Ave Ste 200')
        for changes in (
            {'phone': '312-555-0101'}, {'address': '555 N Sample Ave #200'},
            {'address': '555 S Sample Ave'}, {'facility': '101'}, {'facility': None},
            {'sources': {'review': DATE, 'iema': DATE}}, {'links': []},
            {'rule': 'facility_plan'}, {'name': 'Example1 Dentistry'},
            {'npi': '1234567890'}, {'clinicians': ['1234567890']},
            {'website': 'https://example.org/b'},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(bundle(self.first, dict(self.other, **changes)))

    def test_no_separate_facility_requires_a_registry_match_and_distinct_sites_with_citations(self):
        def public(row, domain, npi):
            url = f'https://{domain}.example.org/'
            return dict(row, npi=npi, website=url, grade='direct', sources={'review': DATE, 'nppes': DATE},
                        facility=None, links=[url, f'https://npiregistry.cms.hhs.gov/provider-view/{npi}'])
        one = public(self.first, 'a', '1234567890')
        two = public(self.other, 'b', '9876543210')
        validate(bundle(one, two))
        for changes in ({'grade': 'reviewed'}, {'npi': None}, {'sources': {'review': DATE}},
                        {'links': [two['website']] * 2}, {'links': one['links']}, {'npi': one['npi']},
                        {'website': one['website'], 'links': one['links']}, {'website': None}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(bundle(one, dict(two, **changes)))

    def test_invalid_peers_cannot_turn_the_rule_off(self):
        for bad in [True, 'any', [], ['*'], ['office-1'], ['office-2', 'office-2'], [{}]]:
            with self.subTest(value=bad), self.assertRaises(ValueError):
                check_neighbors(dict(self.first, independent_neighbors=bad))

    def test_resolver_prefers_exact_phone_over_an_earlier_missing_unit(self):
        a = site(self.first)
        ctx = SimpleNamespace(by_house=defaultdict(list), by_phone=defaultdict(list),
                              rows={self.first['id']: self.first, self.other['id']: self.other})
        for row in (self.first, self.other):
            n = phone(row['phone'])
            ctx.by_house[a.zip, a.house].append((row['id'], site(row), n))
            ctx.by_phone[n].append((row['id'], site(row)))
        self.assertEqual(Resolver.collision(ctx, a, n), ('office-2', 'shared_contact'))
        self.assertEqual(Resolver.collision(ctx, a, '3125550199')[1], 'suite_uncertain')
        ctx.by_house[a.zip, a.house].pop()
        ctx.by_phone[n].clear()
        self.assertEqual(Resolver.collision(ctx, a, n, review=self.other), (None, None))

    def test_shared_phone_requires_distinct_branch_pages(self):
        a = office(1, name='Prairie Dental', shared_booking=True,
                   website='https://example.org/a', links=['https://example.org/a'])
        b = office(2, name='Prairie Dental South', shared_booking=True,
                   phone=a['phone'], address='600 N Sample Ave',
                   website='https://example.org/b', links=['https://example.org/b'])
        self.assertTrue(separate_booking_pages(a, b))
        validate(bundle(a, b))
        for patch in [dict(website=a['website']), dict(website='https://other.org/b'),
                      dict(shared_booking=False), dict(name='Unrelated Dental')]:
            self.assertFalse(separate_booking_pages(a, dict(b, **patch)))
        with self.assertRaises(ValueError):
            validate(bundle(a, dict(b, address=a['address'])))


class SharedSuiteTest(TestCase):
    def setUp(self):
        self.records = [FACILITIES + 'Facility?facilityId=' + f for f in ('1234567', '7654321')]
        web = 'https://prairie.org/office/'
        ad = 'https://sample.org/program.pdf#page=6'
        addr = '555 N Sample Ave Ste 20'
        self.a = office(1, address=addr, independent_neighbors=['office-2'], facility='1234567',
                        grade='direct', website=web, suite_booking=web, links=[web, *self.records])
        self.b = office(2, address=addr, independent_neighbors=['office-1'], facility='7654321',
                        suite_booking=ad, links=[ad, *self.records])

    def test_two_agreeing_reviews_and_distinct_appointment_contacts(self):
        for one, two in ((self.a, self.b), (self.b, self.a)):
            validate(bundle(one, two))
            a = site(one)
            ctx = SimpleNamespace(rows={one['id']: one}, by_phone=defaultdict(list),
                                  by_house={(a.zip, a.house): [(one['id'], a, phone(one['phone']))]})
            n = phone(two['phone'])
            self.assertEqual(Resolver.collision(ctx, a, n, review=two), (None, None))
            self.assertEqual(Resolver.collision(ctx, a, n)[1], 'suite_occupied')
            self.assertEqual(Resolver.collision(ctx, a, phone(one['phone']), review=two)[1], 'shared_contact')
            review = {k: one[k] for k in ('id', 'address', 'phone', 'city', 'zip', 'name', 'website',
                                           'links', 'suite_booking', 'independent_neighbors')}
            review.update(action='include', date=DATE, note='Separate appointments')
            validate_decision(review, dt.date.fromisoformat(DATE))
            new = dict(review)
            new.pop('suite_booking')
            preserve_review(review, new)
            self.assertNotIn('suite_booking', new)
            with self.assertRaises(ValueError):
                validate_decision(dict(review, suite_booking=self.records[0]), dt.date.fromisoformat(DATE))

    def test_matching_suite_does_not_bypass_other_conflicts(self):
        self.a.update(npi='1234567890', clinicians=['1234567890'])
        for changes in (dict(phone=self.a['phone']), dict(website=self.a['website']),
                        dict(links=self.b['links'][:-1]), dict(links=self.b['links'][1:]),
                        dict(sources={'iema': DATE, 'review': DATE}),
                        dict(sources={'nppes': DATE, 'review': DATE}),
                        dict(sources=dict(self.b['sources'], review='2026-12-18')),
                        dict(facility=None), dict(facility=self.a['facility']), dict(facility='1111111'),
                        dict(clinicians=self.a['clinicians']), dict(npi=self.a['npi']),
                        dict(address='555 N Sample Ave'), dict(address='555 N Sample Ave Ste 30'),
                        dict(name=self.a['name']), dict(independent_neighbors=['office-3'])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(bundle(self.a, dict(self.b, **changes)))
        for key in ('suite_booking', 'independent_neighbors'):
            other = dict(self.b)
            other.pop(key)
            with self.assertRaises(ValueError):
                validate(bundle(self.a, other))

    def test_require_at_least_one_practice_page_and_a_cited_contact_per_office(self):
        for url in ('https://sample.org/', 'https://sample.org/program.pdf', 'https://sample.org/file.pdf#page=0',
                    'https://www.prairie.org/file.pdf#page=2', 'https://example.gov/plan.pdf#page=2',
                    'https://www.yellowpages.com/ads.pdf#page=2', self.records[1]):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate(bundle(self.a, dict(self.b, suite_booking=url, links=[url, *self.records])))
        url = 'https://another.org/day.pdf#page=3'
        with self.assertRaises(ValueError):
            validate(bundle(dict(self.a, suite_booking=url, grade='reviewed', website=None,
                                 links=[url, *self.records]), self.b))
        with self.assertRaises(ValueError):
            validate(bundle(self.a, dict(self.b, address='555 N Sample Ave', suite_booking=None)))
        other = dict(self.b, address='555 N Sample Ave')
        other.pop('suite_booking')
        with self.assertRaisesRegex(ValueError, 'same-suite peer'):
            validate(bundle(self.a, other))

    def test_closure_retires_a_surviving_peers_exception(self):
        page = dict(url=self.a['website'], phones=[phone(self.a['phone'])], zips=['60602'],
                    visits_ended=True, change=True, title='Office', dental=True, blocked=False)
        ctx = SimpleNamespace(rows={r['id']: r for r in (self.a, self.b)}, queue={}, audit=[],
                              e=SimpleNamespace(notices={'prairie.org': [page]}))
        kept = withhold(ctx, [self.a, self.b], {})
        self.assertEqual(kept, [self.b])
        self.assertNotIn('suite_booking', self.b)
        self.assertNotIn('independent_neighbors', self.b)
        validate(bundle(*kept))

    def cms_pair(self):
        numbers = ('1234567890', '2345678901')
        for row, number, host in zip((self.a, self.b), numbers, ('prairie', 'grove')):
            url = f'https://{host}.org/appointments/'
            row.pop('facility')
            row.update(suite_booking=url, website=url, grade='direct', suite_npi=number, npi=number,
                       sources={'review': DATE, 'nppes': DATE},
                       links=[url, *self.records, *(NPI_PAGE + n for n in numbers)])
        self.b['npi'] = '3456789012'

    def test_exact_primary_registration_with_two_booking_sites(self):
        self.cms_pair()
        validate(bundle(self.a, self.b))
        for changes in (dict(links=self.b['links'][:-2] + self.b['links'][-1:]),
                        dict(links=self.b['links'][:1] + self.b['links'][2:]),
                        dict(suite_npi=self.a['npi']), dict(suite_npi=2345678901),
                        dict(suite_npi='2345'), dict(suite_npi=None), dict(npi=None),
                        dict(sources={'review': DATE}), dict(grade='reviewed'),
                        dict(website=None), dict(phone=self.a['phone'])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(bundle(self.a, dict(self.b, **changes)))
        for key in ('suite_booking', 'suite_npi'):
            saved = self.b.pop(key)
            with self.assertRaises(ValueError):
                validate(bundle(self.a, self.b))
            self.b[key] = saved

    def test_primary_registration_requires_fresh_exact_evidence_on_both_sources(self):
        self.cms_pair()
        base = {k: self.a[k] for k in ('address', 'zip', 'phone')}
        npi = dict(base, site='primary', primary_taxonomy='261QD0000X', npi=self.a['npi'], updated='10/13/2025')
        state = dict(base, address='555 N Sample Ave Ste 21', id='1234567', status='Open',
                     active=1, fetched=DATE, mobile=True)
        e = SimpleNamespace(as_of=dt.date.fromisoformat(DATE), dates={'nppes': DATE}, suppressed=set(),
                            specialists=set(), check_scope=set(), all_facilities=[state])
        proof = dict(nppes=[npi])
        self.assertTrue(verify_suite_registration(e, proof, self.a))
        for changes in (dict(site='secondary'), dict(npi=self.b['suite_npi']), dict(updated='02/10/2019'),
                        dict(updated='unknown'), dict(phone=self.b['phone']), dict(address='555 N Sample Ave'),
                        dict(address=state['address']), dict(primary_taxonomy='1223P0300X')):
            with self.subTest(changes=changes):
                self.assertFalse(verify_suite_registration(e, dict(nppes=[dict(npi, **changes)]), self.a))
        for changes in (dict(id='9999999'), dict(phone=self.b['phone']), dict(status='Closed'),
                        dict(active=0), dict(fetched='2025-02-01'), dict(address='557 N Sample Ave')):
            with self.subTest(changes=changes):
                e.all_facilities = [dict(state, **changes)]
                self.assertFalse(verify_suite_registration(e, proof, self.a))
        e.all_facilities = [state]
        for prop in ('suppressed', 'specialists', 'check_scope'):
            with self.subTest(prop=prop):
                getattr(e, prop).add(npi['npi'])
                self.assertFalse(verify_suite_registration(e, proof, self.a))
                getattr(e, prop).clear()
        e.dates['nppes'] = '2025-02-01'
        self.assertFalse(verify_suite_registration(e, proof, self.a))


class ClinicalTest(TestCase):
    def rule(self, name='Sample Dental', **changes):
        evidence = dict(change=False, specialty_site=False, gp_page=False, spec_npi=set(),
                        spec_plan=set(), gp_ids=set(), general=set(), specific=set(),
                        pages=[], leads=[])
        return clinical_evidence(name, dict(evidence, **changes))

    def test_general_scope_needs_more_than_a_registration(self):
        self.assertEqual(self.rule(general={1}, specific={1}), (None, 'gp_unresolved'))
        self.assertEqual(self.rule(general={1}, specific={1}, leads=[1])[0], 'facility_gp')
        self.assertEqual(self.rule(gp_ids={2})[0], 'facility_plan')
        self.assertEqual(self.rule(gp_page=True)[0], 'facility_site')

    def test_plans_cannot_override_restricted_locations(self):
        for name in ['Sample High School', 'Mobile Dental', 'Sample Dental Laboratory',
                     'Sample County Jail', 'Sample Orthodontics', 'Sample Kids Dental']:
            with self.subTest(name=name):
                self.assertIsNone(self.rule(name, gp_ids={1}, gp_page=True)[0])
        self.assertEqual(self.rule(change=True, gp_page=True)[1], 'possible_move')

    def test_mixed_care_needs_additional_support(self):
        self.assertIsNone(self.rule(spec_npi={2}, gp_ids={1})[0])
        self.assertIsNone(self.rule(specialty_site=True, gp_page=True)[0])
        self.assertEqual(self.rule(spec_npi={2}, gp_ids={1}, specific={1})[0], 'facility_plan')
        self.assertEqual(self.rule(specialty_site=True, gp_page=True, gp_ids={1})[1], 'mixed_specialties')


class BundleTest(TestCase):
    def test_encoding_round_trip_order_and_integrity(self):
        data = bundle(office(1))
        key, packed = encode(data)
        self.assertEqual(encode(dict(reversed(list(data.items())))), (key, packed))
        self.assertEqual(decode(key, packed), data)
        with self.assertRaises(ValueError):
            decode('0' * 64, packed)
        with self.assertRaises(ValueError):
            encode(dict(data, bad=float('nan')))

    def test_summary_scope_and_crosswalk_are_checked(self):
        good = bundle(office(1))
        validate(good)
        for patch in [dict(market={}), dict(summary={}), dict(review=[{'id': 'office-1'}]),
                      dict(zips=[dict(zip='60602', nearby=True, leads=0)])]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate(dict(good, **patch))
        with self.assertRaises(ValueError):
            validate(good, publish=True)

    def test_stale_future_and_unsafe_links_are_rejected(self):
        for change in [dict(sources={'review': '2022-01-01'}),
                       dict(sources={'review': (dt.date.fromisoformat(DATE) + dt.timedelta(days=1)).isoformat()}),
                       dict(links=['http://localhost/']), dict(website='javascript:void(0)')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(bundle(office(1, **change)))

    def test_spreadsheet_exports_do_not_evaluate_text(self):
        for raw in ['=1+1', '+ABC', '-2', '@ABC', '  =NOW()', '\tvalue', '\rvalue']:
            self.assertEqual(safe_cell(raw), "'" + raw)
        self.assertEqual(safe_cell(None), '')
        self.assertEqual(safe_cell('(312) 555-0100'), '(312) 555-0100')


class ReviewedFacilityLinkTest(TestCase):
    def test_one_verified_contact_only(self):
        f = dict(id='9123456', address='100 N Lake St, Ste 108', phone='3125551000', zip='60602')
        prior = dict(f, location_id='0123456789abcdef', address='100 N Lake St')
        candidate = dict(f, id='iema-' + f['id'], retain_legacy=prior['location_id'],
                         links=[FACILITIES + 'Facility?facilityId=' + f['id']])
        rows = dict(unresolved=[prior], iema=[f])
        owner = SimpleNamespace(assigned={}, e=SimpleNamespace(tied=lambda k, *_: rows[k]))
        self.assertEqual(Resolver.retained_contact(owner, candidate, {}), prior)
        with self.assertRaises(ValueError):
            Resolver.retained_contact(owner, candidate, {prior['location_id']: {'action': 'hold'}})
        for source in ['iema', 'unresolved']:
            with self.subTest(source=source):
                rows[source].append(dict(rows[source][0]))
                with self.assertRaises(ValueError):
                    Resolver.retained_contact(owner, candidate, {})
                rows[source].pop()
        with self.assertRaises(ValueError):
            Resolver.retained_contact(owner, dict(candidate, links=[]), {})
        with self.assertRaises(ValueError):
            Resolver.retained_contact(owner, dict(candidate, address='100 N Lake St, Ste 111'), {})
        owner.assigned[prior['location_id']] = 'different-office'
        with self.assertRaises(ValueError):
            Resolver.retained_contact(owner, candidate, {})

    def test_no_alias_transfer_after_move_or_renaming(self):
        row = dict(office(1), action='include', retain_legacy='0123456789abcdef')
        same = dict(office(1), action='include')
        preserve_review(row, same)
        self.assertEqual(same['retain_legacy'], row['retain_legacy'])
        for changes in (dict(name='Other'), dict(phone='3125551234'), dict(address='22 Main St')):
            proposed = dict(office(1), action='include', **changes)
            preserve_review(row, proposed)
            self.assertNotIn('retain_legacy', proposed)
