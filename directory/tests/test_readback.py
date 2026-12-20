from copy import deepcopy
import unittest
from unittest.mock import patch

import requests

from scrapers.office_directory.readback import check_note_links, projection
from scrapers.office_directory.workflow import profile_changes


class ReadbackTest(unittest.TestCase):
    def setUp(self):
        row = dict(id='a', name='Office', zip='60601', phone='3125551234', address='1 Lake St',
                   city='Chicago', grade='direct', rule='manual', sources={'review': '2026-12-19'},
                   geo=dict(lat=41.8, lon=-87.6, source='point'),
                   profile=dict(notes=[dict(kind='payment', text='Office policy')], listings=[dict(ref='plan')]))
        self.bundle = dict(asOf='2026-12-20', plans={'plan': {}}, offices=[row, dict(row, id='b', zip='60561')],
                           zips=[dict(zip='60601'), dict(zip='60561', nearby=True)])
        displayed = dict(location_id='a', practice_name='Office', zip='60601', phone='3125551234',
                         address='1 Lake St', city='Chicago', grade='direct', latitude=41.8, longitude=-87.6,
                         coord_source='point', proof=dict(rule='manual', grade='direct', sources=deepcopy(row['sources'])),
                         profile=dict(notes=deepcopy(row['profile']['notes']), paymentConflict=True))
        self.response = dict(visible=[displayed], zips=[dict(zip='60601')], plans={'plan': {}},
                             edition=dict(asOf='2026-12-20', revision='abc'))

    def test_explained_plan_suppression_and_scope(self):
        result = projection(self.bundle, 'abc', self.response, False)
        self.assertEqual((result['notes'], result['suppressedListings']), (1, 1))
        with self.assertRaises(ValueError):
            projection(self.bundle, 'abc', self.response, True)
        with self.assertRaises(ValueError):
            projection(self.bundle, 'other', self.response, False)

    def test_missing_or_changed_proof_phones_and_pins(self):
        for changes in [dict(phone='3125554321'), dict(latitude=42.01), dict(proof={}),
                        dict(profile={}), dict(profile=dict(notes=[], paymentConflict=True)),
                        dict(profile=dict(notes=self.response['visible'][0]['profile']['notes'])),
                        dict(profile=dict(notes=self.response['visible'][0]['profile']['notes'],
                                          listings=[dict(ref='unknown')]))]:
            payload = deepcopy(self.response)
            payload['visible'][0].update(changes)
            with self.assertRaises(ValueError):
                projection(self.bundle, 'abc', payload, False)

    def test_profile_projection_reports_multiple_offices_without_exposing_text(self):
        payload = deepcopy(self.response)
        payload['visible'][0]['profile']['notes'] = []
        payload['visible'].append(dict(payload['visible'][0], location_id='b', zip='60561'))
        payload['zips'] = self.bundle['zips']
        with self.assertRaisesRegex(ValueError, r'\(2\): notes for a, notes for b') as error:
            projection(self.bundle, 'abc', payload, True)
        self.assertNotIn('Office policy', str(error.exception))

    @patch('scrapers.office_directory.readback.requests.head')
    def test_preflight_catches_job_key_note_before_publication(self, head):
        head.return_value.status_code = 200
        head.return_value.headers = {}
        office = self.bundle['offices'][1]
        key = '0123456789abcdef'
        note = dict(kind='work', link='https://www.indeed.com/viewjob?jk=' + key)
        office['profile'] = dict(notes=[note])
        with self.assertRaisesRegex(ValueError, 'Indeed job-key notes for b') as error:
            check_note_links(self.bundle)
        self.assertNotIn(key, str(error.exception))
        head.return_value.headers['X-Directory-Job-Key'] = 'v1'
        check_note_links(self.bundle)
        head.return_value.status_code = 302
        with self.assertRaises(ValueError):
            check_note_links(self.bundle)
        head.side_effect = requests.Timeout
        with self.assertRaises(ValueError):
            check_note_links(self.bundle)
        check_note_links(self.bundle, preview=True)
        original = note['link']
        for bad in (original + '&session=secret', original + '#', original + '#apply',
                    original.replace('jk=', 'job='), original.replace('viewjob?', 'viewjob2?'),
                    original[:-1], original[:-1] + 'F'):
            note['link'] = bad
            with self.assertRaises(ValueError):
                check_note_links(self.bundle, preview=True)
        for link in ('https://www.indeed.com/cmp/Example/jobs',
                     'https://careers.smilebrands.com/jobs/39740'):
            note['link'] = link
            check_note_links(self.bundle)

    def test_municipal_query_stays_out_of_contacts_and_profiles(self):
        link = 'https://riverforest.onlama.com/Dashboard.aspx?report=activeBusLic'
        for change in [dict(links=[link]), dict(website=link), dict(profile=dict(notes=[dict(link=link)])),
                       dict(profile=dict(resources=dict(links=dict(team=link)))),
                       dict(profile=dict(planStatements=[dict(link=link)]))]:
            test = deepcopy(self.bundle)
            test['offices'][1].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'River Forest report link'):
                check_note_links(test)

    def test_topic_delta_separates_identity_changes_and_dropped_notes(self):
        row = self.bundle['offices'][0]
        other = deepcopy(row)
        other['profile']['notes'] = [dict(kind='care', text='Accepts new patients')]
        result = list(profile_changes({'a': row}, {'a': other}))
        self.assertEqual([(r['field'], r['change'], r['contact']) for r in result],
                         [('note.care', 'added', 'same'), ('note.payment', 'lost', 'same')])
        other.update(phone='3125554321', profile={})
        result = list(profile_changes({'a': row}, {'a': other}))
        self.assertEqual({(r['field'], r['contact']) for r in result},
                         {('note.payment', 'rebound'), ('listings', 'rebound')})
