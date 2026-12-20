"""Fictional data for the citation, profile, scope and notice boundaries."""
import datetime as dt
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from scrapers.office_directory import (children, fieldwork, licenses, notes, notices, profiles, rosters,
                                        site_features, sites)
from scrapers.office_directory.decisions import fingerprint
from scrapers.office_directory.identity import site
from scrapers.office_directory.sources import dump, digest

DAY = '2026-12-20'
TODAY = dt.date.fromisoformat(DAY)
HOME = 'https://example.org/'
NUMBER = '3125550123'


def office(**fields):
    return {**dict(id='demo-101', name='Cypress Dental', address='100 E Lake St, Ste 102', phone=NUMBER,
                   zip='60601', city='Chicago', website=HOME, grade='direct', sources={'site': DAY}), **fields}


def page(body, url=HOME, title='Cypress Dental'):
    return sites.summarize(f'<title>{title}</title><body>{body}</body>'.encode(), url, extract=fieldwork.extract)[0]


def note(**fields):
    return {**dict(id=office()['id'], kind='payment', bind=notes.binding(office()), scope='office',
                   date=DAY, tags=['ppo'], text='The practice lists PPO plans.', link=HOME), **fields}


def summaries(body, extra='', skip=()):
    pages = [page(body)]
    if extra:
        pages.append(page(extra, HOME + 'booking'))
    return list(site_features.extract(pages, DAY, skip))


def labels(*args, **kwargs):
    return {k for item in summaries(*args, **kwargs) for k in item['tags']}


class PostalHistoryTest(TestCase):
    def setUp(self):
        self.entry = dict(id='demo-101', date=DAY, zip='60601', previousZip='60602',
                          bind=notes.binding(office()), link=HOME, note='Reviewed postal change.')

    def test_binds_office_and_expires(self):
        def check(row, day=TODAY):
            return profiles.previous_zips([dict(row, rule='manual')], day, [self.entry])
        self.assertEqual(check(office()), {'demo-101': '60602'})
        self.assertFalse(profiles.previous_zips([office()], TODAY, [self.entry]))
        for change in [dict(address='100 E Lake St, Ste 202'), dict(phone='3125550124'),
                       dict(zip='60603'), dict(name='New Dental'), dict(website=None)]:
            self.assertFalse(check(office(**change)))
        self.assertFalse(check(office(), TODAY + dt.timedelta(days=366)))

    def test_suppressed_if_former_contact_has_another_active_office(self):
        rows = [office(rule='manual'), office(id='demo-102', zip='60602')]
        self.assertFalse(profiles.previous_zips(rows, TODAY, [self.entry]))
        for change in (dict(previousZip='60601'), dict(link='file:///tmp/foo'), dict(bind='')):
            with self.assertRaises(ValueError):
                profiles.previous_zips(rows, TODAY, [{**self.entry, **change}])
        with self.assertRaises(ValueError):
            profiles.previous_zips(rows, TODAY, [self.entry] * 2)

    def test_preserves_current_plan_and_requires_older_branch_phone(self):
        catalog = {key: {'product': value} for key, value in
                   [('ppo', 'one'), ('old', 'one'), ('other', 'two')]}
        prior = [dict(ref='old', page=20), dict(ref='other', page=42)]
        e = SimpleNamespace(proof=lambda addr, number: {})
        menu = {'payment': HOME + 'payment'}
        with patch.object(profiles, 'listings', return_value=prior) as match, \
                patch.object(profiles, 'context') as context:
            for tel, expected in [('312-555-0123', menu), ('312-555-0154', {})]:
                context.return_value = [], menu, [page('General dentistry 100 E Lake St, Ste 102 '
                                                       'Chicago IL 60602 ' + tel)]
                result, paths = profiles.with_postal_history(office(), '60602', e, catalog, {}, 1,
                                                             [dict(ref='ppo', page=5)], {})
                self.assertEqual(paths, expected)
                self.assertEqual(match.call_args.args[1], site(office(zip='60602')))
                self.assertEqual(match.call_args.args[2], NUMBER)
                self.assertEqual(result, [dict(ref='ppo', page=5), dict(ref='other', page=42)])

    def test_restored_feed_includes_its_own_evidence_date(self):
        row = office(rule='manual')
        catalog = {'bcbsil': dict(product='bcbsil', kind='network', date='2026-12-12')}
        e = SimpleNamespace(proof=lambda *_: {'gp': {'bcbsil': {'1'}}}, tied=lambda *_: [])
        result, _ = profiles.with_postal_history(row, '60602', e, catalog, None, 1, [], {})
        row['profile'] = {'listings': result}
        self.assertEqual(row['sources'], {'site': DAY, 'bcbsil': '2026-12-12'})
        profiles.validate(row, catalog, TODAY)


class NotesTest(TestCase):
    def test_business_register_is_a_fixed_display_link(self):
        link = 'https://riverforest.onlama.com/Dashboard.aspx?report=activeBusLic'
        self.assertTrue(sites.public_url(link))
        self.assertIsNone(sites.normalize(link))
        for invalid in [link + '&id=5', link + '#details', link.replace('activeBusLic', 'applicants'),
                        link.replace('riverforest.', 'other.'), link.replace('Dashboard.', 'Edit.')]:
            with self.subTest(invalid=invalid):
                self.assertFalse(sites.public_url(invalid))

    def test_job_link_allows_only_the_public_posting_key(self):
        base = 'https://www.indeed.com/viewjob'
        link = base + '?jk=0123456789abcdef'
        self.assertTrue(sites.public_url(link))
        self.assertFalse(sites.normalize(link))
        for invalid in [base, link[:-1], link + '9', link + '#applicant', link + '&from=search',
                        link.replace('jk=', 'token='), link.replace('viewjob', 'apply'),
                        link.replace('indeed.com', 'indeed.com.example.org')]:
            with self.subTest(invalid=invalid):
                self.assertFalse(sites.public_url(invalid))

    def test_location_cautions_require_an_individually_reviewed_office(self):
        fact = notes.public(note(kind='contact', tags=['confirm_suite'], text='Ask about the suite.'))
        notes.check_public(fact, TODAY)
        for change in [dict(method='website'), dict(scope='practice'), dict(tags=['ppo'])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                notes.check_public({**fact, **change}, TODAY)

    def test_permit_is_only_evidence_of_an_address_specific_project(self):
        url = sites.permit_url('101234567')
        record = note(kind='facility', tags=['permit'], link=url,
                      text='A 2023 permit for this address specified five chairs.')
        self.assertTrue(notes.latest([record], TODAY))
        self.assertTrue(sites.public_url(url))
        for change in [dict(link=HOME), dict(scope='practice'), dict(kind='team', tags=['multi_dentist']),
                       dict(link=url + '&$limit=3'), dict(link=url.replace('101234567', '10123456')),
                       dict(link=url.replace('work_description', 'contact_name')),
                       dict(link=url.replace('chicago.org/', 'chicago.org.example.com/'))]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                notes.latest([{**record, **change}], TODAY)

    def test_office_reuse_move_suite_phone_and_domain_changes_block_old_notes(self):
        history = notes.latest([note()], TODAY)
        self.assertEqual(notes.active(office(), history, TODAY), [notes.public(note())])
        for change in (dict(address='100 E Lake St, Ste 202'), dict(address='101 E Lake St, Ste 102'),
                       dict(phone='(312) 555-0124'), dict(website='https://example.com/'),
                       dict(name='Other office'), dict(website=None), dict(id='demo-202')):
            with self.subTest(change=change):
                self.assertEqual(notes.active(office(**change), history, TODAY), [])
        self.assertTrue(notes.active(office(website=HOME + 'contact'), history, TODAY))

    def test_withdrawal_and_required_predecessor(self):
        prev = note()
        update = note(scope='practice', supersedes=fingerprint(prev))
        deletion = dict(id=prev['id'], kind=prev['kind'], date=DAY, bind=prev['bind'],
                        withdraw=True, supersedes=fingerprint(update))
        for data in ([prev, prev], [prev, deletion], [update], [prev, update, {**deletion, 'text': 'old'}]):
            with self.assertRaises(ValueError):
                notes.latest(data, TODAY)
        self.assertFalse(notes.active(office(), notes.latest([prev, update, deletion], TODAY), TODAY))

    def test_plan_and_work_observations_expire_faster_than_history(self):
        past = (TODAY - dt.timedelta(days=125)).isoformat()
        data = [note(date=past), note(date=past, kind='history', tags=['moved']),
                note(date=past, kind='work', tags=['recruitment'])]
        old = notes.latest(data, TODAY)
        self.assertEqual([r['kind'] for r in notes.active(office(), old, TODAY)], ['history'])
        task = notes.review_queue(office(), {}, old, TODAY)
        self.assertEqual(task['stale'], ['payment', 'work'])

    def test_invalid_notes_and_conflicting_tags(self):
        for change in (dict(bind='wrong'), dict(tags=['medicaid', 'no_medicaid']),
                       dict(tags=['adult_medicaid', 'no_medicaid']), dict(tags=['hmo', 'no_hmo']),
                       dict(tags=['ppo', 'ppo']), dict(text='likely solo'), dict(text='Medicaid mill'),
                       dict(text='contact@example.com'), dict(text='<i>billing</i>'), dict(date='2027-01-01'),
                       dict(text='First line\nsecond line'), dict(scope='zip'), dict(method='website'),
                       dict(link='https://example.org/patient?token=yes'), dict(link='javascript:alert(1)'),
                       dict(tags=['family_owned']), dict(kind='history', tags=[]), dict(unknown=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                notes.latest([note(**change)], TODAY)

    def test_stale_optional_file_is_ignored_and_damage_is_never_promoted(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            self.assertIsNone(profiles.optional(out, 'plans', TODAY))
            f = out / 'plans.jsonl'
            f.touch()
            with self.assertRaises(ValueError):
                profiles.optional(out, 'plans', TODAY)
            dump(out / 'plans.meta.json', dict(sha256=digest(f), completed='2023-01-01'))
            self.assertIsNone(profiles.optional(out, 'plans', TODAY))
            f.write_text('modified')
            with self.assertRaises(ValueError):
                profiles.optional(out, 'plans', TODAY)

    def test_preview_checks_entire_batch_without_saving(self):
        with tempfile.TemporaryDirectory() as folder, patch('scrapers.office_directory.release.build') as rebuild:
            out = Path(folder)
            journal = out / 'journal'
            batch = out / 'batch'
            batch.write_text(json.dumps(note()) + '\n')
            dump(out / 'edition.json', dict(offices=[office()]))
            rebuild.return_value = dict(offices=[office()])
            notes.apply(out, batch, TODAY, preview=True, journal=journal)
            self.assertFalse(journal.exists())
            rebuild.return_value = dict(offices=[office(name='Successor')])
            with self.assertRaises(ValueError):
                notes.apply(out, batch, TODAY, journal=journal)
            self.assertFalse(journal.exists())
            rebuild.return_value = dict(offices=[office()])
            notes.apply(out, batch, TODAY, journal=journal)
            self.assertEqual(json.loads(journal.read_text()), note())
            with self.assertRaises(ValueError):
                notes.apply(out, batch, TODAY, journal=journal)


class WebsiteTests(TestCase):
    def test_unrelated_pharmacy_links_and_late_promotions_block_extraction(self):
        for fragment in ('Buy tadalafil', 'Cialis for sale', 'Viagra, Cialis and Kamagra',
                         '<a href="/offers/sildenafil-online/">Offer</a>'):
            with self.subTest(fragment=fragment):
                result = page('Dental office in Chicago. ' * 100 + fragment)
                self.assertTrue(result['blocked'])
                self.assertNotIn('topics', result)
        self.assertFalse(page('Tell your dentist about all medications including tadalafil.')['blocked'])

    def test_entire_withheld_domain_including_unseen_paths(self):
        with patch.object(sites, 'WITHHELD', {('example.org', '*')}):
            for url in ('https://www.example.org', 'https://example.org/new/page?test=1'):
                self.assertTrue(sites.withheld(url))
            self.assertFalse(sites.withheld('https://notexample.org/new/page'))

    def test_unrelated_ad_after_contact_does_not_generate_an_office_profile(self):
        for fragment in ('Replica watches for sale', 'Swiss watch replica',
                         '<a href="/offers/fake-rolex-replica.html">Click here</a>'):
            with self.subTest(fragment=fragment):
                result = page('Dentist in Chicago. ' * 120 + fragment)
                self.assertTrue(result['blocked'])
                self.assertNotIn('topics', result)
        self.assertFalse(page('Watch our video on dental replicas and crowns.')['blocked'])

    def test_cached_page_exclusion_is_path_specific_and_checked_before_publish(self):
        from scrapers.office_directory.release import check_office_links
        url = HOME + 'team/'
        old = page('<h1>Dr. Jane Doe</h1>', url=url)
        contact = page('100 E Lake St, Ste 102, Chicago 60601 312-555-0123 <a href="/team/">Team</a>')
        host = dict(host='example.org', pages=[contact, old])
        with patch.object(sites, 'WITHHELD', {('example.org', '/team')}):
            self.assertTrue(sites.withheld('https://www.example.org/TEAM?view=1#staff'))
            self.assertFalse(sites.withheld(HOME + 'team/other'))
            self.assertFalse(sites.withheld('https://other.example.org/team/'))
            self.assertTrue(sites.public_url(url))  # Historical journal entries still parse.
            _, links, eligible = profiles.context(office(), host, 1)
            self.assertEqual(eligible, [contact])
            self.assertNotIn('team', links)
            check_office_links([office()])
            for fields in (dict(website=url), dict(links=[url]),
                           dict(profile=dict(resources=dict(links=dict(team=url)))),
                           dict(profile=dict(notes=[note(link=url)])), dict(profile=dict(roster=dict(link=url)))):
                with self.assertRaisesRegex(ValueError, 'demo-101'):
                    check_office_links([office(**fields)])

    def test_clean_sections_and_same_domain(self):
        data = page('<form>We accept PPO insurance.</form><section class="patient-reviews">Se habla español</section>'
                    '<blockquote>Our dental membership plan</blockquote><h1>Meet Dr. Jane Doe</h1>'
                    '<a href="/careers">Join our team</a><a href="https://another.example.com/team">Team</a>')
        self.assertEqual(data['heads'], ['Meet Dr. Jane Doe'])
        self.assertEqual(data['menus'], {'jobs': HOME + 'careers'})
        self.assertFalse(data['topics'].keys() & {'plans', 'language', 'club'})

    def test_hours_distinguish_closed_detached_and_partial(self):
        self.assertIn('saturday', labels('Monday 9am-7pm Saturday 09:30 a.m. – 2:00 p.m. Sunday Closed'))
        self.assertIn('sunday', labels('Sunday by appointment only'))
        self.assertIn('evening', labels('Monday 9am-7pm Saturday 8am-2pm'))
        for text in ('Sunday closed', 'Monday Tuesday Friday Saturday Sunday 8am-6pm 8am-5pm Closed',
                     'Saturday: Closed Sunday: Closed', 'We are not open Saturdays.',
                     'Open Saturdays?', 'Sunday - closed. Ask us about Saturday hours.'):
            with self.subTest(text=text):
                self.assertFalse(labels(text) & {'saturday', 'sunday'})
        self.assertNotIn('saturday', labels('Saturday 8am–2pm', 'Saturday Closed'))

    def test_no_positive_from_question_negation_or_mention(self):
        self.assertIn('ppo', labels('We accept most major PPO dental insurance plans.'))
        self.assertNotIn('network', labels('We accept PPO plans.'))
        for text in ('We do not accept PPO plans.', 'Do you accept PPO insurance?', 'If we accept PPO plans, check.',
                     'We are not in-network with most PPO plans.', 'We take Medicaid. We do not accept Medicaid.',
                     'What is fee-for-service?', 'We do not accept new patients.', 'Are you accepting new patients?',
                     'Dr. Doe has a membership in the ADA.', 'In-house membership plan (coming soon).',
                     'Past treatment with your dentist. We do not offer same-day crowns.'):
            with self.subTest(text=text):
                self.assertEqual(labels(text), set())
        self.assertFalse(labels('We accept PPO plans.', 'We are not contracted with any insurance company.'))
        self.assertFalse(labels('Accepting new patients', 'Not currently accepting new patients.'))

    def test_single_source_and_no_raw_html(self):
        a = summaries('Se habla español. <i>Very detailed private text.</i>', 'Our staff speaks Polish.')
        self.assertEqual(len(a), 1)
        self.assertEqual(a[0]['link'], HOME)
        self.assertEqual(a[0]['tags'], ['spanish'])
        self.assertNotIn('private text', a[0]['text'])
        self.assertFalse(summaries('Se habla español.', skip={'language'}))

    def test_explicit_technology_and_local_language(self):
        self.assertTrue({'cerec', 'same_day', 'itero'} <= labels(
            'Our CEREC technology offers same-day crowns. We use an iTero scanner.'))
        self.assertNotIn('in_house_lab', labels('Medical clinic with on-site lab testing.'))
        self.assertFalse(labels('Speak with us. Polish your teeth. Dr. Doe speaks some Polish.'))
        self.assertTrue({'spanish', 'polish'} <= labels('Our team speaks English, Spanish and Polish.'))
        self.assertIn('membership', labels('Join our in-house dental membership plan.'))

    def test_shared_sites_do_not_carry_branch_facts_to_siblings(self):
        local = page('100 E Lake St Ste 102 Chicago IL 60601 312-555-0123. Se habla español.', HOME+'east')
        sibling = page('200 N Clark Chicago IL 60602 312-555-0124. Our team speaks Polish.', HOME+'west')
        top = page('Our practice accepts PPO plans.', HOME)
        source = dict(host='example.org', pages=[top, local, sibling])
        self.assertEqual(profiles.context(office(), source, 2)[0], [])
        self.assertEqual(profiles.context(office(website=local['url']), source, 2)[0], [local])
        self.assertFalse(profiles.context(office(phone='3125550125'), source, 1)[0])

    def test_profile_and_domain_validation(self):
        data = summaries('Se habla español.')
        profiles.validate(office(profile=dict(notes=data)), {}, TODAY)
        for profile in (dict(notes=data+data), dict(sales=200), dict(notes=[dict(data[0], link='https://example.com/')]),
                        dict(roster=dict(link=HOME, count=True, date=DAY, scope='office')),
                        dict(resources=dict(date=DAY, links={'jobs': 'https://example.com/'}))):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                profiles.validate(office(profile=profile), {}, TODAY)


class TeamAndPlanTests(TestCase):
    def test_dentist_names_require_a_title_a_full_name_and_a_unique_match(self):
        registry = {('ERIN', 'STONE'): '01', ('CHRIS', 'LEE'): '02'}
        p = page('<h2>Dr. Erin Stone</h2><h3>Meet Erin A. Stone, DDS</h3>'
                 '<h2>Chris Lee, D.M.D.</h2><h3>Dr. Jane Doe</h3>')
        self.assertEqual(rosters.count(p, registry), 2)
        for value in ['Dr. Stone', 'Erin Stone', 'Dr. Chris Lee, retired', 'In memory of Dr. Erin Stone',
                      'ERIN STONE, RDH', 'Dr. Chris Lee and Dr. Erin Stone']:
            self.assertIsNone(rosters.clinician(value, registry))
        row = dict(first_name='Erin', last_name='Stone', license_status='ACTIVE', description=licenses.DENTIST,
                   license_number='019000000', expiration_date='09/30/2027')
        self.assertTrue(rosters.screening([row], TODAY))
        self.assertFalse(rosters.screening([row, dict(row, license_number='019000001')], TODAY))
        self.assertFalse(rosters.screening([dict(row, expiration_date='09/30/2024')], TODAY))

    def test_roster_no_summing_sites_or_unauthorized_scopes(self):
        pages = [page(f'<h1>Dr. Erin Stone</h1>', HOME+p) for p in ['team', 'other']]
        counts = {fingerprint([p['url'], p['heads']]): i+2 for i, p in enumerate(pages)}
        self.assertIsNone(rosters.choose([], pages, {}, counts, DAY))
        self.assertEqual(rosters.choose(pages, pages, {}, counts, DAY)['count'], 3)
        shared = rosters.choose([], pages, dict(team=HOME+'team'), counts, DAY)
        self.assertEqual(shared['scope'], 'practice')
        self.assertEqual(shared['count'], 2)

    def test_dual_directory_provider_requirements_and_deduplication(self):
        a, b, c = '1234567890', '2345678901', '3456789012'
        e = SimpleNamespace(license_checks={a:'active', b:'active', c:'recheck'})
        proof = dict(specific={a,b,c}, gp_ids={a,b,c}, nppes=[
            dict(org='', first='Avery', last='Doe', npi=a), dict(org='', first='Avery Jo', last='Doe', npi=b),
            dict(org='', first='Alex', last='Roe', npi=c)])
        self.assertEqual(profiles.listed_dentists(e, proof), [a])
        self.assertFalse(profiles.listed_dentists(e, dict(proof, gp_ids={c})))
        self.assertFalse(profiles.listed_dentists(e, dict(proof, specific={c})))

    def test_plan_pages_cannot_promise_acceptance_or_switch_source(self):
        k = 'ikn_aetna'
        catalog = {k: dict(product=k, label='Aetna', kind='children', link=children.URL, date=DAY)}
        profiles.check_catalog(catalog, TODAY)
        valid = dict(ref=k, checked=DAY)
        profiles.validate(office(profile=dict(listings=[valid])), catalog, TODAY)
        for data in ([dict(valid, accepting=True)], [valid, valid], [dict(valid, checked='2020-01-01')],
                     [dict(ref='unverified')], [dict(ref=k, page=1)]):
            with self.assertRaises(ValueError):
                profiles.validate(office(profile=dict(listings=data)), catalog, TODAY)
        with self.assertRaises(ValueError):
            profiles.check_catalog({k:dict(catalog[k], link=HOME)}, TODAY)

    def test_ambiguous_contact_units_are_ignored(self):
        rows = [dict(office(), doc='demo'), dict(office(address='100 E Lake St Ste 201'), doc='demo')]
        self.assertFalse(list(profiles.distinct_units(rows, 'doc', site(office(address='100 E Lake St')))))


class ClosureTests(TestCase):
    def test_branch_closure_can_remove_the_old_phone_even_from_an_older_manual_review(self):
        closed = page('Our West Park office has closed. We’ve moved! Now serving the Central office. '
                      '200 Clark Chicago IL 60602 312-555-0124', HOME+'west-park-dentists',
                      'West Park Office Closed | Cypress Dental')
        a, b = office(name='Cypress Dental - West Park'), office(id='demo-102', name='Cypress Dental - Central',
                                                                 address='200 Clark', zip='60602', phone='3125550124')
        self.assertTrue(notices.targets(a, closed, 2))
        self.assertFalse(notices.targets(b, closed, 2))
        resolver = SimpleNamespace(e=SimpleNamespace(notices={}), rows={a['id']:a, b['id']:b},
                                   queue={'x':dict(match=a['id'])}, audit=[])
        kept = notices.withhold(resolver, [a, b], {'example.org': dict(pages=[closed])})
        self.assertEqual(kept, [b])
        self.assertIsNone(resolver.queue['x']['match'])
        self.assertEqual(resolver.queue[a['id']]['reason'], 'operating_status')

    def test_retired_solo_practitioner_cancels_care(self):
        stop = page('312-555-0123. Retirement letter. All dental cleanings and treatment '
                    'appointments with this office will be canceled.')
        self.assertTrue(notices.targets(office(), stop, 1))
        self.assertFalse(notices.targets(office(), stop, 2))
        self.assertFalse(notices.targets(office(website='https://example.com/'), stop, 1))

    def test_after_hours_and_biographical_retirement_are_not_closures(self):
        for content in ('After our office has closed, patients are now advised to call.',
                        'This office is now closed for the holiday.', 'Dr. Stone retired in 2025.',
                        'The practice is closed until Friday. We have moved online for questions.'):
            with self.subTest(content=content):
                self.assertFalse(notices.targets(office(), page(content+' 312-555-0123.'), 1))
