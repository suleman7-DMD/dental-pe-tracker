"""Operator reports keep evidence separate from inferences and respect market boundaries."""
from copy import deepcopy
from datetime import date
from unittest import TestCase

from scrapers.office_directory import handoff, notes


class HandoffTest(TestCase):
    def setUp(self):
        a = dict(id='a', zip='60601', phone='3125550123', name='Example', address='100 Main St, Ste 1',
                 website='https://www.example.org/location-a/', sources={}, geo=dict(source='cook_county'),
                 profile=dict(listings=[dict(ref='feed'), dict(ref='feed')], notes=[
                     dict(kind='payment', date='2025-01-02', scope='practice', link='https://example.org/info',
                          tags=['claims'], text='Files claims.')]))
        b = dict(a, id='b', phone='3125550124', address='100 Main St, Ste 2', website=None, profile={})
        c = dict(a, id='c', zip='60043', address='12 Broad St', geo=None, website='https://example.org/c/')
        self.bundle = dict(offices=[a, b, c], plans={'feed': dict(label='Plan A')},
                           zips=[dict(zip='60601'), dict(zip='60043', nearby=True)])
        self.packets = [dict(id=o['id'], bind=notes.binding(o), pending=[], stale=[]) for o in (a, b, c)]

    def test_specific_evidence_does_not_create_ownership_or_payer_inferences(self):
        old = deepcopy(self.bundle)
        _, dossiers, groups = handoff.prepare(self.bundle, self.packets, [])
        self.assertEqual(self.bundle, old)
        self.assertEqual(len(dossiers), 3)
        self.assertEqual({p['evidence'] for p in groups}, {'website_host', 'note_payment', 'directory_listing'})
        for row in groups:
            self.assertEqual((row['watched'], row['nearby'], row['watched_ids'], row['nearby_ids']), (1, 1, 'a', 'c'))
        self.assertEqual(next(p for p in groups if p['evidence'] == 'note_payment')['context'], 'practice')
        b = next(r for r in dossiers if r['id'] == 'b')
        self.assertIn('payment', b['missing'])
        self.assertNotIn('payment', b)

    def test_suite_neighbors_shared_phone_and_missing_pin_are_separate(self):
        locations, _, _ = handoff.prepare(self.bundle, self.packets, [dict(id='a', checks=['possible_move'])])
        self.assertEqual([p['id'] for p in locations], ['a', 'b', 'c'])
        self.assertEqual(locations[0]['neighbor_ids'], 'b')
        self.assertEqual(locations[0]['shared_line_ids'], 'c')
        self.assertEqual(locations[0]['task'], 'location')
        self.assertEqual(locations[1]['task'], 'neighbors')
        self.assertIn('missing_pin', locations[2]['flags'])

    def test_no_cross_edition_joins(self):
        with self.assertRaisesRegex(ValueError, 'Missing'):
            handoff.prepare(self.bundle, self.packets[1:], [])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            handoff.prepare(self.bundle, self.packets, [dict(id='a'), dict(id='a')])
        self.bundle['offices'][0]['phone'] = '3125550199'
        with self.assertRaisesRegex(ValueError, 'Stale'):
            handoff.prepare(self.bundle, self.packets, [])

    def test_active_cautions_surface_before_structural_checks(self):
        self.bundle['offices'][1]['profile'] = dict(notes=[dict(
            kind='contact', tags=['confirm_suite'], text='Ask about the suite.', scope='office')])
        locations, _, _ = handoff.prepare(self.bundle, self.packets, [dict(id='a', checks=['possible_move'])])
        self.assertEqual(locations[0]['id'], 'b')
        self.assertEqual(locations[0]['task'], 'confirm')
        self.assertEqual(locations[0]['question'], 'Ask about the suite.')

    def test_registration_number_in_id_does_not_override_matched_evidence(self):
        a, b, c = self.bundle['offices']
        a.update(id='iema-1234567', facility='5555555')
        b.update(id='iema-7654321', facility='7654321')
        c.update(facility='1234567')
        original = deepcopy(self.bundle)
        row = dict(id='1234567', name='Other Family Dental', address=b['address'], zip=a['zip'],
                   phone=b['phone'], status='Open', active=2, fetched='2025-01-02T09:00:00')
        result = handoff.registration_history(self.bundle, [row, dict(row, id='7654321')])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['matched_facility'], '5555555')
        self.assertEqual(result[0]['matched_ids'], c['id'])
        self.assertFalse(result[0]['related_name'])
        self.assertEqual(result[0]['matches'], 'neither')
        self.assertEqual(self.bundle, original)
        self.assertEqual(handoff.registration_history(self.bundle, [])[0]['matches'], 'missing')
        with self.assertRaisesRegex(ValueError, 'Duplicate state'):
            handoff.registration_history(self.bundle, [row, row])

    def test_compare_phone_location_and_suite_independently(self):
        a = self.bundle['offices'][0]
        a.update(id='iema-1234567', address='100 N Main St, Ste 1')
        reg = dict(a, id='1234567', status='Open', active=1, fetched='2025-01-02')
        for change, expected, unit in [
                ({}, 'both', True),
                (dict(address='100 Main St, Ste 1'), 'both', True),
                (dict(address='100 Main St, Ste 1', phone='3125550124'), 'neither', False),
                (dict(address='100 N Main St, Ste 2'), 'phone', False),
                (dict(address='100 N Main St', phone=None), 'address', False),
                (dict(zip='60043'), 'phone', False),
                (dict(phone='3125550124'), 'address', True)]:
            with self.subTest(change=change):
                row, = handoff.registration_history(self.bundle, [dict(reg, **change)])
                self.assertEqual(row['matches'], expected)
                self.assertEqual(row['same_unit'], unit)
                self.assertTrue(row['same_name'])

    def test_registration_assessment_tracks_both_sides_without_suppressing_flags(self):
        office = self.bundle['offices'][0]
        office.update(id='iema-1234567', facility='9999999')
        reg = dict(office, id='1234567', phone='3125559876', status='Open', active=1, fetched='2025-01-01')
        history = handoff.registration_history(self.bundle, [reg])
        before = deepcopy(history)
        key = handoff.evidence_key(history[0])
        review = dict(id=office['id'], checked='2025-01-02', assessment='other_branch', evidenceKey=key,
                      note='Use the local contact.', links=['https://example.org/a', 'https://example.org/b'])
        today = date(2025, 1, 2)
        result, = handoff.annotate_history(history, [review], today)
        self.assertEqual(result['review_state'], 'reviewed')
        self.assertEqual(result['assessment_links'], ' '.join(review['links']))
        self.assertEqual(result['matches'], 'address')
        self.assertEqual(before, history)
        for field, value in [('registered_phone', '3125559999'), ('registered_status', 'Closed'),
                             ('registered_active', 2), ('registered_address', '200 Ada St'),
                             ('phone', '3125559999'), ('website', 'https://www.example.org/location-b/'),
                             ('name', 'Example Group'), ('address', '100 N Main St, Ste 3'),
                             ('matched_facility', None), ('matched_ids', 'new-id')]:
            with self.subTest(field=field):
                changed, = handoff.annotate_history([dict(history[0], **{field: value})], [review], today)
                self.assertEqual(changed['review_state'], 'changed')
                self.assertEqual(changed['assessed_on'], review['checked'])
        refreshed = dict(history[0], registered_date='2025-02-01')
        self.assertEqual(key, handoff.evidence_key(refreshed))

    def test_registration_assessments_respect_review_date_and_open_questions(self):
        row = dict(id='iema-1234567', matches='missing')
        base = dict(id=row['id'], evidenceKey=handoff.evidence_key(row), checked='2025-01-02',
                    assessment='office_contact', note='First.', links=['https://example.org/a'])
        records = [dict(base, assessment='suite_unresolved', checked='2025-01-03'), base]
        for day, state in [(1, 'unreviewed'), (2, 'reviewed'), (3, 'unresolved')]:
            result, = handoff.annotate_history([row], iter(records), date(2025, 1, day))
            self.assertEqual(result['review_state'], state)
            self.assertEqual(result['matches'], 'missing')
        new, = handoff.annotate_history([dict(row, id='iema-1234568')], records, date(2025, 1, 4))
        self.assertEqual(new['review_state'], 'unreviewed')
