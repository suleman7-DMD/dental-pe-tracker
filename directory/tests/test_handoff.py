"""Operator reports keep evidence separate from inferences and respect market boundaries."""
from copy import deepcopy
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
