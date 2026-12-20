"""A ZIP study preserves the external denominator, including unresolved rows."""
import datetime as dt
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scrapers.office_directory import coverage as c
from scrapers.office_directory.sources import dump, emit


class CoverageTest(TestCase):
    def setUp(self):
        self.today = dt.date(2026, 1, 3)
        self.watched = {'60601', '60602'}
        self.urls = ['https://example.org/contact']
        self.ref = dict(reference='ref-1', office='Example Dental', address='86 W Lake St, Ste 300',
                        city='Chicago', zip='60601', phone='3125550100', alsoCall=['3125550101'],
                        lookedUp='2026-01-03', evidence='practice', links=self.urls)
        self.row = dict(id='office-1', address='86 West Lake Street #300', zip='60601', phone='(312) 555-0100')
        self.bundle = dict(zips=[dict(zip=z) for z in sorted(self.watched)] + [dict(zip='60043', nearby=True)],
                           offices=[self.row, dict(self.row, zip='60043', id='extra')])
        self.protocol = dict(seed='test', scope=2, sample=c.draw(self.watched, 'test', 2),
                             edition=c.encode(self.bundle)[0])
        self.decision = dict(reference='ref-1', checked='2026-01-03', result='present',
                             match='office-1', note='Corresponding contact.')

    def test_frame_and_coverage_inputs(self):
        c.validate_inputs(self.protocol, [self.ref], self.watched, self.today)
        with self.assertRaises(ValueError):
            c.validate_inputs(dict(self.protocol, sample=self.protocol['sample'][::-1]),
                              [self.ref], self.watched, self.today)
        for change in (dict(zip='60043'), dict(alsoCall=['3125550100']), dict(phone='invalid'),
                       dict(links=[]), dict(links=['https://api.solsticebenefits.com/']),
                       dict(lookedUp='2026-01-04'), dict(evidence='listing')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                c.validate_inputs(self.protocol, [dict(self.ref, **change)], self.watched, self.today)

    def test_scope_changes_do_not_create_two_practices(self):
        other = dict(self.ref, reference='ref-2', phone='3125550101', alsoCall=[])
        with self.assertRaisesRegex(ValueError, 'Repeated patient contact'):
            c.validate_inputs(self.protocol, [self.ref, other], self.watched, self.today)
        other['address'] = '97 West Lake St'
        c.validate_inputs(self.protocol, [self.ref, other], self.watched, self.today)

    def test_shared_phone_building_and_alternate_are_separate(self):
        offices = [self.row, dict(self.row, id='other', address='86 W Lake St Ste 301'),
                   dict(self.row, id='branch', address='89 W Lake St'),
                   dict(self.row, id='old', phone='3125550101')]
        result = c.candidates(self.ref, offices)
        self.assertEqual(result['primary'], ['office-1'])
        self.assertEqual(result['alternate'], ['old'])
        self.assertEqual(result['building'], ['office-1', 'other', 'old'])
        self.assertEqual(result['phone'], ['office-1', 'other', 'branch', 'old'])

    def test_reverse_check_and_unresolved(self):
        second = dict(self.ref, reference='ref-2', address='49 S State St')
        unknown = dict(self.decision, reference='ref-2', result='unresolved', match=None)
        data = c.score(self.protocol, [self.ref, second],
                       [self.row, dict(self.row, zip='60602', id='other')],
                       [self.decision, unknown], self.today)
        self.assertEqual(data['totals']['unresolved'], 1)
        self.assertEqual(data['totals']['directoryOnly'], 1)
        self.assertEqual(data['byZip']['60602']['reference'], 0)
        self.assertEqual(data['adjudicatedOverlap']['fraction'], 0.5)

    def test_every_reference_reviewed_once_and_matches_distinct(self):
        second = dict(self.ref, reference='ref-2')
        for choices in ([self.decision], [self.decision, self.decision],
                        [self.decision, dict(self.decision, reference='ref-2')]):
            with self.subTest(choices=choices), self.assertRaises(ValueError):
                c.score(self.protocol, [self.ref, second], [self.row], choices, self.today)

    def test_review_only_requires_source(self):
        other = dict(self.row, phone='3125550199')
        with self.assertRaisesRegex(ValueError, 'Source'):
            c.score(self.protocol, [self.ref], [other], [self.decision], self.today)
        report = c.score(self.protocol, [self.ref], [other], [dict(self.decision, links=self.urls)], self.today)
        self.assertEqual(report['totals']['reviewOnly'], 1)
        self.assertEqual(report['primaryOverlap']['matches'], 0)

    def test_reverse_search_cannot_credit_an_additional_match(self):
        rows = [dict(self.row, website=self.urls[0]), dict(self.row, id='other'),
                dict(self.row, id='outside', zip='60500')]
        follow = dict(id='other', zip='60601', savedWebsite=False, checked='2026-01-03',
                      contactEvidence='other_index', links=self.urls)

        def check(records):
            return c.check_reverse(self.protocol['sample'], rows, [self.decision], records, self.today)

        result = check([follow])
        self.assertEqual(result['withoutWebsite'], dict(directory=1, present=0, directoryOnly=1))
        self.assertEqual(result['withWebsite'], dict(directory=1, present=1, directoryOnly=0))
        for changed in ([], [follow, follow], [dict(follow, id='outside')], [dict(follow, id='office-1')],
                        [dict(follow, savedWebsite=True)], [dict(follow, links=[])],
                        [dict(follow, contactEvidence='unverified')]):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                check(changed)

    def test_frozen_listing_and_edition(self):
        with TemporaryDirectory() as root, redirect_stdout(StringIO()):
            folder = Path(root)
            dump(folder / 'protocol.json', self.protocol)
            for name, row in [('reference', self.ref), ('crosswalk', self.decision)]:
                with (folder / (name + '.jsonl')).open('w') as f:
                    emit(f, row)
            c.seal(folder, self.watched, self.today)
            with self.assertRaises(FileExistsError):
                c.seal(folder, self.watched, self.today)
            path = folder / 'manifest.json'
            dump(folder / 'edition.json', self.bundle)
            self.assertEqual(c.compare(folder, path)['totals']['present'], 1)
            dump(folder / 'edition.json', dict(self.bundle, offices=[]))
            with self.assertRaisesRegex(ValueError, 'original frozen edition'):
                c.compare(folder, path)
            with (folder / 'reference.jsonl').open('a') as f:
                emit(f, self.ref)
            with self.assertRaisesRegex(ValueError, 'changed after sealing'):
                c.compare(folder, path)
