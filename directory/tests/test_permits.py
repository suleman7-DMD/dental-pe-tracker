import csv
import datetime as dt
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from scrapers.office_directory import permits, sources


START = dt.date(2023, 1, 1)
END = dt.date(2026, 12, 20)
P = dict(id='N0012', permit_='101000001', permit_type='RENOVATION', issue_date='2023-01-01T00:00:00.000',
         street_number='210', street_direction='N', street_name='MAIN ST', work_description='New dental office')
Q = dict(P, id='2783', permit_='101000002', issue_date='2026-12-20T00:00:00.000',
         work_description='Convert former dentist office to retail', permit_status='COMPLETE')
OFFICE = dict(id='contact', address='210 N Main Street, Suite 104', zip='60609', city='Chicago')
NPI = dict(OFFICE, npi='1000000011', address='210 N Main', suite='109', city='CHICAGO')


class TestPermits(TestCase):
    def test_inclusive_window_and_substrings(self):
        matches = permits.permits_by_place([P, Q, dict(Q, issue_date='2026-12-21'),
                                           dict(P, issue_date='2022-12-31'),
                                           dict(P, work_description='Residential incidental work')], START, END)
        project, = matches
        self.assertEqual([item[0] for item in project], [Q, P])

    def test_building_only_no_suburban_crossovers_and_no_automatic_edits(self):
        offices = [OFFICE, dict(OFFICE, city='Cicero', id='out'), dict(OFFICE, address='210 Main St', id='other'),
                   dict(OFFICE, address='210 S Main St', id='south'),
                   dict(OFFICE, address='210 N Main Street, Suite 5', id='colocated')]
        a, b = permits.compare(permits.permits_by_place([P, Q], START, END), offices, [NPI])
        self.assertEqual([a['office_ids'], b['office_ids']], ['colocated contact'] * 2)
        self.assertEqual((b['latest'], b['permit'], b['npis']), (Q['permit_'], P['permit_'], NPI['npi']))
        self.assertEqual(a['source'], permits.permit_url(Q['permit_']))
        self.assertEqual(a['status'], 'COMPLETE')
        self.assertIsNone(b['status'])
        self.assertNotIn('permit', offices[0])

    def test_number_suffix_is_distinct_and_no_direction_can_be_a_name(self):
        north = dict(P, street_name='North Ave', street_direction='')
        office = dict(OFFICE, address='210 North Avenue')
        similar = dict(OFFICE, id='annex', address='210A North Avenue')
        record, = permits.compare(permits.permits_by_place([north], START, END), [office, similar], [])
        self.assertEqual(record['office_ids'], 'contact')
        self.assertEqual(record['address'], '210 North Ave')

    @patch.object(permits.requests, 'get')
    def test_reject_truncated_or_empty_input(self, get):
        for value in ([], [P] * permits.MAX_ROWS):
            get.return_value.json.return_value = value
            with self.assertRaisesRegex(ValueError, 'extract'):
                permits.collect(START, END)
        fields = get.call_args.kwargs['params']['$select']
        self.assertNotIn('contact', fields)
        self.assertNotIn('contractor', fields)

    @patch.object(permits, 'encode', return_value=('edition',))
    @patch.object(permits, 'collect', return_value=[P, Q])
    def test_replay_and_no_silent_merge_with_stale_npis(self, collect, encode):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work)
            registry = out / 'registry'
            registry.mkdir()
            dest = out / 'permits'
            sources.dump(out / 'edition.json', dict(asOf=str(END), offices=[]))
            sources.dump(registry / 'overview.json', dict(edition='old'))
            permits.report(registry / 'recent.csv', [NPI], list(NPI))
            permits.write(out)
            first = sources.load(dest / 'overview.json')
            self.assertIsNone(first['registry'])
            self.assertIsNone(first['unmatchedWithRegistration'])
            self.assertEqual((first['permits'], first['addresses'], first['unmatched']), (2, 1, 1))
            sources.dump(registry / 'overview.json', dict(edition='edition'))
            permits.write(out, offline=True)
            self.assertEqual(sources.load(dest / 'overview.json')['unmatchedWithRegistration'], 1)
            with (dest / 'addresses.csv').open(encoding='utf-8-sig') as f:
                row, = csv.DictReader(f)
            self.assertEqual(row['npis'], NPI['npi'])
            self.assertEqual(row['permit'], Q['permit_'])
            sources.dump(out / 'edition.json', dict(asOf='2026-12-21', offices=[]))
            with self.assertRaisesRegex(ValueError, 'differ'):
                permits.write(out, offline=True)
            collect.assert_called_once_with(START, END)
