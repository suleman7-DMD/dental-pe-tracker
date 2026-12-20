"""Patient-facing contact extraction. These are private leads, never a license to publish."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scrapers.office_directory.discovery import contacts, questions
from scrapers.office_directory.identity import parse
from scrapers.office_directory.sites import summarize, visit


class ContactTest(unittest.TestCase):
    zips = {'60602': 'Chicago', '60527': 'Willowbrook', '60181': 'Oakbrook Terrace',
            '60077': 'Skokie', '60604': 'Chicago', '60035': 'Highland Park', '60555': 'Warrenville',
            '60174': 'ST CHARLES', '60148': 'Lombard'}
    url = 'https://prairie.org/locations'

    def read(self, text):
        page = summarize('<title>Prairie Dental</title><p>' + text + '</p>', self.url)[0]
        return [(a.display, c, n) for a, c, n in contacts(page, self.zips)]

    def test_no_fax_or_competing_lines(self):
        text = '145 N. Main Street Suite #202, Chicago, IL 60602 Tel 312-555-0101'
        self.assertEqual(self.read(text + ' Fax: 312-555-0102'),
                         [('145 N Main St, Ste 202', 'Chicago', '3125550101')])
        self.assertFalse(self.read(text + ' Or call 312-555-0102'))
        self.assertFalse(self.read(text.replace('Tel', 'Fax:')))

    def test_location_cards_do_not_trade_numbers(self):
        first, second = '145 Main St Chicago, IL 60602', '205 State St Chicago, IL 60604'
        expected = [('145 Main St', 'Chicago', '3125550101'), ('205 State St', 'Chicago', '3125550102')]
        self.assertEqual(self.read(f'{first} (312) 555-0101 {second} 312-555-0102'), expected)
        self.assertEqual(self.read(f'312-555-0101 {first} 312-555-0102 {second}'), expected)

    def test_three_cards_and_booking_labels_preserve_layout(self):
        for middle in ('60604', '60602'):
            places = ['145 Main St Chicago IL 60602', '205 State St Chicago IL ' + middle,
                      '60 Lake St Chicago IL 60602']
            calls = ['312-555-0101', '312-555-0102', '312-555-0103']
            expected = [n.replace('-', '') for n in calls]
            for fmt in ('{a} {p}', '{p} {a}', 'Call {p} Schedule An Appointment {a}'):
                with self.subTest(middle=middle, fmt=fmt):
                    body = ' '.join(fmt.format(a=a, p=p) for a, p in zip(places, calls))
                    self.assertEqual([n for _, _, n in self.read(body)], expected)

    def test_repeated_booking_labels_do_not_approve_a_fax(self):
        body = ('Fax 312-555-0101 Schedule An Appointment 145 Main St Chicago IL 60602 '
                'Call 312-555-0102 Schedule An Appointment 205 State St Chicago IL 60604')
        self.assertEqual(self.read(body), [('205 State St', 'Chicago', '3125550102')])

    def test_practice_label_and_repeated_city_do_not_shift_directory_by_one(self):
        body = ('Call 312-555-0101 Schedule An Appointment Prairie Dental 145 Main St Chicago IL 60602 '
                'Call 312-555-0102 Schedule An Appointment 205 State St Chicago, IL Chicago, IL 60604 '
                'Call 312-555-0103 Schedule An Appointment 60 Lake St Chicago IL 60602')
        self.assertEqual(self.read(body), [('145 Main St', 'Chicago', '3125550101'),
                                          ('205 State St', 'Chicago', '3125550102'),
                                          ('60 Lake St', 'Chicago', '3125550103')])

    def test_suburban_address_formats(self):
        for text, exp in [
            ('1S. 224 Summit Avenue Suite 104 Oakbrook Terrace, IL 60181', '1S224 Summit Ave, Ste 104'),
            ('10 S. 640 Kingery Hwy., Willowbrook, IL 60527', '10S640 Kingery Hwy'),
            ('410 Village Center Dr, Willowbrook, IL 60527', '410 Village Center Dr'),
            ('4905 Old Orchard Shopping Center Suite #535 Skokie IL 60077', '4905 Old Orchard Center, Ste 535'),
            ('1770 First St., Highland Park 60035', '1770 First St')]:
            with self.subTest(text=text):
                self.assertEqual([a for a, _, _ in self.read(text + ' 847-555-0199')], [exp])

    def test_cache_cannot_invent_truncated_numbers(self):
        for i in range(134, 164):
            text = 'Family Dentist 1770 First Street ' + 'x' * i + ' 847-555-0199'
            page = summarize(text, self.url)[0]
            self.assertNotRegex(page['contact'], r'^(?:770|70|0) First')

    def test_split_digit_needs_a_complete_visible_address(self):
        split = '1 770 1st St. Suite 310 Highland Park, IL 60035 847-555-0199'
        self.assertFalse(self.read(split))
        self.assertEqual(self.read(split + ' ' + split.replace('1 770', '1770')),
                         [('1770 1st St, Ste 310', 'Highland Park', '8475550199')])
        self.assertTrue(self.read('312-555-0101 770 Main St Chicago IL 60602'))

    def test_full_grid_words_preserve_phone_boundaries_without_altering_cache(self):
        a = '2 South 631 Rt. 59, Suite D Warrenville IL 60555'
        b = '2 South 676 Route 59 Warrenville IL 60555'
        page = summarize('Prairie Dental ' + a + ' 630-555-0101 ' + b + ' 630-555-0102', self.url)[0]
        original = page.copy()
        self.assertEqual([(p.display, tel) for p, _, tel in contacts(page, self.zips)],
                         [('2S631 Rte 59, Ste D', '6305550101'), ('2S676 Rte 59', '6305550102')])
        self.assertEqual(page, original)
        self.assertFalse(self.read(a + ' Fax 630-555-0103'))
        self.assertEqual(self.read('12 South 47th St Chicago IL 60602 312-555-0101')[0][0],
                         '12 S 47th St')

    def test_saint_charles_is_part_of_a_name(self):
        for text, street, city in [
            ('1203 East Main Street St Charles IL 60174', '1203 E Main St', 'St. Charles'),
            ('1203 E Main St St. Charles IL 60174', '1203 E Main St', 'St. Charles'),
            ('233 West St. Charles Road Lombard IL 60148', '233 W St Charles Rd', 'Lombard'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(self.read(text + ' 630-555-0103'), [(street, city, '6305550103')])

    def test_out_of_scope_time_and_structured_metadata(self):
        self.assertFalse(self.read('Office hours 10:00 PM Main St Chicago IL 60602 312-555-0101'))
        self.assertFalse(self.read('400 Oak Rd Gary IN 60602 312-555-0101'))
        self.assertFalse(self.read('145 Main St Chicago IL 60605 312-555-0101'))
        self.assertFalse(self.read('<script type="application/ld+json">'
                                   '{"@type":"Dentist","telephone":"312-555-0101",'
                                   '"address":{"streetAddress":"145 Main St","addressLocality":"Chicago",'
                                   '"postalCode":"60602"}}</script>'))

    def test_malformed_metadata_does_not_discard_contact(self):
        self.assertTrue(self.read('<script type="application/ld+json">{"@graph":1}</script>'
                                  '<a href="https://[x/contact">Contact</a> '
                                  '145 Main St Chicago IL 60602 312-555-0101'))

    @patch('scrapers.office_directory.sites.is_public', return_value=True)
    @patch('scrapers.office_directory.sites.requests.Session')
    def test_external_redirect_is_a_domain_hint_only(self, session, public):
        reply = session.return_value.__enter__.return_value.get
        response = reply.return_value.__enter__.return_value
        response.is_redirect = True
        response.headers = {'Location': 'https://www.newpractice.org/old-office/?tracking=123'}
        result = visit('prairie.org', [self.url])
        self.assertEqual(result['errors'], ['external_redirect'])
        self.assertEqual(result['redirectHosts'], ['newpractice.org'])
        self.assertEqual(reply.call_count, 1)
        self.assertEqual({call.args[0] for call in public.call_args_list}, {'prairie.org'})
        self.assertFalse(result['pages'])


class SharedBuildingTest(unittest.TestCase):
    def leads(self, suite, number='3125550102', *, corroborated=False, host='prairie.org', omitted=()):
        neighbor = parse('60602', '255 Lake St', '160')
        page = summarize('<title>Prairie Dental</title>General dentistry 255 Lake St' + suite +
                         ' Chicago IL 60602 ' + number[:3] + '-' + number[3:6] + '-' + number[6:],
                         'https://' + host + '/locations')[0]
        proof = dict(facilities=corroborated, gp_ids=set(), specific=set(), leads=[], specialty_site=False)
        evidence = SimpleNamespace(pages={number: [page]}, proof=lambda a, n: proof, tied=lambda *a: [])
        old = dict(id='existing', website='https://meadow.org/')
        res = SimpleNamespace(rows={'existing': old}, e=evidence, zips=ContactTest.zips,
                              office_at=lambda a: [('existing', neighbor, '3125550101')],
                              by_phone={'3125550101': [('existing', neighbor)]}, omitted=set(omitted),
                              held_contacts={})
        return list(questions(res))

    def test_distinct_suite_makes_a_review_question(self):
        lead, = self.leads(' Suite 150')
        self.assertEqual(lead['address'], '255 Lake St, Ste 150')
        self.assertIn('shared_building', lead['checks'])
        self.assertFalse(self.leads(' Suite 150', omitted=[lead['id']]))

    def test_same_line_and_uncorroborated_aliases_are_suppressed(self):
        self.assertFalse(self.leads(' Suite 150', '3125550101', corroborated=True))
        self.assertFalse(self.leads(' Suite 160'))
        self.assertFalse(self.leads(''))
        self.assertFalse(self.leads('', corroborated=True, host='meadow.org'))
        self.assertIn('shared_building', self.leads('', corroborated=True)[0]['checks'])
