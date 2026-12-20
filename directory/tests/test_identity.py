"""Synthetic office contacts only. No database or network."""
from unittest import TestCase

from scrapers.office_directory.evidence import contact_matches
from scrapers.office_directory.identity import compatible, parse, phone, same_building, tel


class IdentityTests(TestCase):
    def test_grouping_keeps_suites_separate(self):
        first = parse('60602', '30 North Michigan Avenue #100')
        second = parse('60602', '30 N Michigan Ave., Ste 101')
        self.assertTrue(same_building(first, second))
        self.assertFalse(compatible(first, second, matched_phone=True))
        self.assertTrue(compatible(first, parse('60602', '30 N Michigan Ave', 'Suite 100')))
        self.assertFalse(compatible(first, parse('60602', '30 S Michigan Ave', 'Suite 100'), matched_phone=True))
        self.assertFalse(same_building(first, parse('60601', '30 N Michigan Ave #100')))

    def test_missing_direction_requires_phone(self):
        x = parse('60625', '800 W Example Ave')
        y = parse('60625', '800 Example Avenue')
        self.assertFalse(same_building(x, y))
        self.assertTrue(same_building(x, y, matched_phone=True))
        self.assertFalse(same_building(x, parse('60625', '800 N Example Ave'), matched_phone=True))

    def test_grid_and_street_aliases(self):
        self.assertEqual(parse('60181', '1S 132 Summit Avenue, Suite 302').display, '1S132 Summit Ave, Ste 302')
        self.assertTrue(compatible(parse('60532', '6040 State Route 53'), parse('60532', '6040 Rte 53')))
        self.assertTrue(compatible(parse('60602', '100 N. La Salle St'), parse('60602', '100 North LaSalle Street')))
        self.assertTrue(compatible(parse('60602', '215 W 18 th St'), parse('60602', '215 W 18th Street')))
        self.assertEqual(parse('60160', '1440 W North Ave').display, '1440 W North Ave')
        self.assertEqual(parse('60301', '1002 North Blvd Suite 3').display, '1002 North Blvd, Ste 3')
        self.assertEqual(parse('60586', '16302 S Boulevard Pl').display, '16302 S Boulevard Pl')
        self.assertEqual(parse('60175', '40 W 330 La Fox Road, Suite C-1'),
                         parse('60175', '40W330 LaFox Rd, Ste C1'))
        self.assertTrue(compatible(parse('60067', '632 N 1st Bank Dr'), parse('60067', '632 N First Bank Drive')))
        self.assertFalse(compatible(parse('60067', '632 N 1st Bank Dr'), parse('60067', '632 S First Bank Drive')))

    def test_upper_and_lower_and_separate_floor_field(self):
        address = '3334 W Peterson Ave'
        upper = parse('60659', address + ' UPPR LEVEL')
        lower = parse('60659', address, 'LOWR LEVEL')
        self.assertTrue(same_building(upper, lower))
        self.assertFalse(compatible(upper, lower))
        self.assertEqual(upper.display, address + ', Upper Level')
        self.assertEqual(lower.display, address + ', Lower Level')
        self.assertEqual(upper, parse(upper.zip, upper.display))
        self.assertEqual(lower, parse(lower.zip, lower.display))
        floor = parse('60659', address, 'Fl 2')
        self.assertEqual(floor, parse('60659', address + ' 2nd Floor'))
        self.assertEqual(floor.display, address + ', Fl 2')
        self.assertNotEqual(floor.unit, parse('60659', address, 'Ste 2').unit)
        self.assertEqual(parse('60659', address + ' Ste 206', '2nd Floor').unit, '206')

    def test_unit_variants_do_not_lose_ranges(self):
        def office(desc):
            return parse('60602', '30 N Michigan Ave, Ste ' + desc)
        for a, b in (('101-A', '101A'), ('101 B', '101B'), ('A-204', 'A204')):
            self.assertEqual(office(a), office(b))
        for a, b in (('101-102', '101102'), ('1-2', '12'), ('A-B', 'AB'), ('01', '1'), ('1-A', '1-B')):
            self.assertFalse(compatible(office(a), office(b)))
        self.assertTrue(parse('60602', '30 N Michigan Ave Suite 305', 'Ste 103').conflict)
        self.assertFalse(parse('60602', 'PO Box 221').valid)

    def test_phones(self):
        for raw in ['+1-312-555-0154 ext 40', '(312) 555-0154', '312.555.0154x33']:
            self.assertEqual(phone(raw), '3125550154')
        self.assertEqual(tel('3125550154'), '(312) 555-0154')
        for raw in ['1111111111', '000-000-0000', '312-155-0200', None, '', '312-555-123']:
            self.assertFalse(phone(raw))


class ContactTests(TestCase):
    def page(self, text, phones=None, zips=None):
        return dict(contact=text, dental=True, blocked=False, visible_only=True,
                    phones=phones or ['3125550154'], zips=zips or ['60602'])

    def test_suite_and_fax_cannot_substitute_for_direct_line(self):
        a = parse('60602', '30 North Michigan Ave Ste 101A')
        body = '30 N Michigan Ave. Suite 101-A Chicago IL 60602 (312) 555-0154'
        self.assertTrue(contact_matches(a, '3125550154', self.page(body)))
        self.assertFalse(contact_matches(a, '3125550154', self.page(body.replace('101-A', '101-B'))))
        self.assertFalse(contact_matches(a, '3125550154', self.page(body.replace('(312)', 'Fax: (312)'))))
        self.assertFalse(contact_matches(a, '3125550154', dict(self.page(body), blocked=True)))

    def test_do_not_borrow_the_next_branch_phone(self):
        a = parse('60602', '30 N Michigan Ave')
        b = parse('60611', '800 N Michigan Ave')
        p = self.page('30 N Michigan Ave Chicago IL 60602 312-555-0154 | '
                      '800 N Michigan Ave Chicago IL 60611 312-555-0155',
                      ['3125550154', '3125550155'], ['60602', '60611'])
        for item, number, other in [(a, '3125550154', '3125550155'), (b, '3125550155', '3125550154')]:
            self.assertTrue(contact_matches(item, number, p))
            self.assertFalse(contact_matches(item, other, p))

    def test_header_zip_does_not_reverse_a_phone_first_footer(self):
        a = parse('60602', '30 N Michigan Ave')
        b = parse('60611', '800 N Michigan Ave')
        p = self.page('Serving 60602 | Services About Us Locations '
                      'Loop 312-555-0154 30 N Michigan Ave Chicago IL 60602 '
                      'Gold Coast 312-555-0155 800 N Michigan Ave Chicago IL 60611',
                      ['3125550154', '3125550155'], ['60602', '60611'])
        self.assertTrue(contact_matches(a, '3125550154', p))
        self.assertFalse(contact_matches(a, '3125550155', p))
        self.assertTrue(contact_matches(b, '3125550155', p))

    def test_two_lines_at_one_repeated_office_are_not_a_branch_list(self):
        a = parse('60602', '30 N Michigan Ave')
        p = self.page(('New patients 312-555-0154 Existing patients 312-555-0155 '
                       '30 N Michigan Ave Chicago IL 60602 | ') * 2,
                      ['3125550154', '3125550155'])
        for number in p['phones']:
            self.assertTrue(contact_matches(a, number, p))

    def test_copyright_year_does_not_invent_a_second_branch(self):
        a = parse('60602', '30 N Michigan Ave')
        p = self.page('Call now 312-555-0154 30 N Michigan Ave Chicago IL 60602 '
                      'New patients 312-555-0154 Current patients 312-555-0155 '
                      '2026 North Michigan Dental', ['3125550154', '3125550155'])
        self.assertTrue(contact_matches(a, '3125550155', p))
