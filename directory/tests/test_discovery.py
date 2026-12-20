"""Patient-facing contact extraction. These are private leads, never a license to publish."""
import unittest
from unittest.mock import patch

from scrapers.office_directory.discovery import contacts
from scrapers.office_directory.sites import summarize, visit


class ContactTest(unittest.TestCase):
    zips = {'60602': 'Chicago', '60527': 'Willowbrook', '60181': 'Oakbrook Terrace',
            '60077': 'Skokie', '60604': 'Chicago', '60035': 'Highland Park'}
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
