"""Regression cases for operator prompts and branch-specific source evidence."""
import unittest

from scrapers.office_directory.evidence import relevant_notice, unit_label
from scrapers.office_directory.identity import parse
from scrapers.office_directory.quality import (
    address_mismatch, house_expression, published_units, service_question, suggested_unit, title_mismatch,
)
from scrapers.office_directory.resolve import public_name
from scrapers.office_directory.sites import summarize


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.here = parse('60602', '112 N Sample St')
        self.next = parse('60602', '115 N Sample St')
        self.old_text = 'Dental practice at 112 N Sample St, Chicago IL 60602, 312-555-0111.'
        self.new_text = '115 North Sample Street Chicago IL 60602, 312-555-0111.'
        self.url = 'https://prairie.org/contact'

    def page(self, notice):
        return summarize('<title>Prairie Dental</title><p>' + notice + '</p>', self.url)[0]

    def test_a_different_suite_with_same_office_phone_surfaces_for_review(self):
        p = self.page('112 N Sample St, Suite #301, Chicago IL 60602. 312-555-0111 '
                      '115 N Sample St, Suite 41, Chicago IL 60602. 312-555-0133')
        a = parse('60602', '112 N Sample Street Suite 300')
        self.assertEqual(published_units(p, a, '3125550111'), {'301'})
        self.assertFalse(published_units(p, a, '3125550133'))
        self.assertFalse(published_units(p, parse('60603', '112 N Sample St'), '3125550111'))
        self.assertFalse(published_units(p, self.next, '3125550111'))

    def test_never_take_a_zip_or_floor_as_the_unit(self):
        for text in ('112 N Sample St Second Floor Chicago IL 60602',
                     '112 N Sample St Suite Chicago IL 60602',
                     '112 N Sample St, Chicago IL 60602 Suite 31'):
            self.assertFalse(published_units(self.page(text + ' 312-555-0111'), self.here, '3125550111'))

    def test_compound_and_leading_zero_units(self):
        for raw, cleaned in [('C-1B', 'C-1B'), ('A-1', 'A1'), ('001', '001'), ('101 C', '101C'),
                             ('1-W', '1W'), ('K&L', 'K-L'), ('A101-103', 'A101-103')]:
            self.assertEqual(unit_label(' Suite ' + raw + ', Chicago, IL 60602')[0], cleaned)

    def test_only_fill_uncontested_suites_from_the_cited_visible_page(self):
        row = dict(address='112 N Sample St', zip='60602', phone='3125550111',
                   grade='direct', rule='prior_web', website=self.url)
        page = self.page('112 N Sample Street, #302, Chicago IL 60602 312-555-0111')
        proof = dict(pages=[page], nppes=[], facilities=[], plans={}, change=False, specialty_site=False)
        self.assertEqual(suggested_unit(row, proof), '302')
        for patch in [dict(address='112 N Sample St, Ste 102'), dict(website='https://prairie.org'),
                      dict(rule='manual'), dict(grade='supported')]:
            self.assertFalse(suggested_unit(dict(row, **patch), proof))
        alt = dict(row, address='112 N Sample St, Ste 303')
        for patch in [dict(nppes=[alt]), dict(plans={'plan': [alt]}), dict(specialty_site=True),
                      dict(change=True), dict(pages=[dict(page, visible_only=False)])]:
            self.assertFalse(suggested_unit(row, dict(proof, **patch)))

    def test_nearby_relocation_banner_holds_only_the_old_address(self):
        for move in ('We moved to ', 'We have moved locations and our new address is ',
                     'We’ve recently moved locations. Visit us at ', 'Our clinic has relocated to '):
            with self.subTest(move=move):
                page = self.page(self.old_text + ' ' + move + self.new_text)
                self.assertTrue(relevant_notice(page, self.here))
                self.assertFalse(relevant_notice(page, self.next))

    def test_relocation_in_a_patient_story_or_history_isnt_an_office_move(self):
        for note in ('A patient review: We moved to 115 N Sample St.',
                     'In 2005, we moved to 115 N Sample St.',
                     'Since we moved to 115 N Sample St.',
                     'We have moved 40 minutes away and still return.'):
            with self.subTest(note=note):
                self.assertFalse(relevant_notice(self.page(note), self.here))

    def test_closure_at_another_branch(self):
        p = self.page('Our dental office is now closed. 112 N Sample St, Chicago IL 60602. '
                      'Please call 312-555-0144. Or visit our 60604 location.')
        self.assertTrue(relevant_notice(p, self.here))
        self.assertFalse(relevant_notice(p, parse('60604', '21 W Front St')))

    def test_same_postcode_new_street_number(self):
        p = self.page('Prairie Dental, ' + self.new_text)
        self.assertEqual(address_mismatch([p], self.here, '3125550111'), [self.url])
        self.assertFalse(address_mismatch([p], self.next, '3125550111'))
        self.assertFalse(address_mismatch([p], self.here, '3125550112'))
        self.assertFalse(address_mismatch([p, self.page(self.old_text)], self.here, '3125550111'))
        self.assertFalse(address_mismatch([dict(p, blocked=True)], self.here, '3125550111'))
        zip_only = self.page('Prairie Dental | Serving 60602 | Call 312-555-0111')
        self.assertFalse(address_mismatch([zip_only], self.here, '3125550111'))

    def test_grid_number_variants(self):
        match = house_expression('2S631').search
        for text in ('2 S 631', '2S631', '2 South 631', '2 S. 631'):
            self.assertTrue(match(text))
        for text in ('12S631', '12 South 631', '2N631', '2S6310', '2S631A'):
            self.assertFalse(match(text))

    def test_brand_drift_requires_distinctive_terms(self):
        page = self.page(self.new_text)
        office = dict(name='Meadow Dentistry', city='Chicago')
        self.assertTrue(title_mismatch(office, [page], []))
        self.assertFalse(title_mismatch(office, [page], [dict(name='Meadow Dental')]))
        self.assertFalse(title_mismatch(dict(office, name='Prairie Dental'), [page], []))
        self.assertFalse(title_mismatch(dict(office, name='Family Dental'), [page], []))
        self.assertFalse(title_mismatch(dict(office, note='Reviewed'), [page], []))

    def test_practice_scope_requires_service_evidence_at_the_office(self):
        office = dict(name='Prairie Dentures')
        p = dict(zips=['60602'], gp=['general dentist'])
        evidence = dict(pages=[p], specialty_site=False)
        self.assertTrue(service_question(office, evidence))
        p['gp'] = ['general dentistry', 'preventive dentistry']
        self.assertFalse(service_question(office, evidence))
        p['zips'].append('60453')
        self.assertTrue(service_question(office, evidence))
        self.assertFalse(service_question(dict(office, note='Checked services'), evidence))


class DisplayNameTests(unittest.TestCase):
    def test_credentials_and_compound_surnames(self):
        for raw, expected in (
            ('De Sample, Jane A., D.D.S.', 'Jane A. De Sample, DDS'),
            ('Sample, John J., Jr., DDS', 'John J. Sample Jr., DDS'),
            ('John a Sample Dds', 'John A. Sample, DDS'),
            ('Sample & Friends, P. C.', 'Sample & Friends'),
            ('Sample, A.B. & C.D., DDS', 'Sample, A.B. & C.D., DDS'),
            ('A Family Dentist', 'A Family Dentist'),
            ('The Art of a Smile', 'The Art of a Smile'),
            ("TODAY'S FAMILY DENTISTRY", "Today's Family Dentistry"),
            ("O'BRIEN’S FAMILY DENTAL", "O'Brien's Family Dental"),
            ("DRs. Chin and Lee", "Drs. Chin and Lee"),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(public_name(raw), expected)
                self.assertEqual(public_name(expected), expected)
