import datetime as dt
import json
import tempfile
import zipfile
from pathlib import Path
from unittest import TestCase

from scrapers.office_directory import registry, sources


TODAY = dt.date(2026, 12, 20)
OFFICE = dict(id='unit-2', name='Two', address='123 Main St', zip='60606', phone='3125550100')
NPI = dict(npi='1000000000', org='Example Group', enumerated='01/01/2026', site='primary',
           address='123 Main St', zip='60606', city='Chicago', phone='3125550123', fax='3125550100')


class RegistryTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def test_primary_and_secondary_fax_and_extension(self):
        head = [''] * 104
        head[28] = 'Provider First Line Business Practice Location Address'
        head[34:37] = ['Telephone Number', 'Fax Number', 'Provider Enumeration Date']
        head[39] = 'NPI Deactivation Date'
        head[47:51] = ['Healthcare Provider Taxonomy Code_1', 'Provider License Number_1',
                       'Provider License Number State Code_1', 'Healthcare Provider Primary Taxonomy Switch_1']
        head[103] = 'Healthcare Provider Taxonomy Code_15'
        row = [''] * 104
        row[0], row[4] = NPI['npi'], NPI['org']
        row[28:37] = ['123 Main St', '', 'Chicago', 'IL', '60606', '', NPI['phone'], NPI['fax'], '01/01/2026']
        row[47], row[50] = '1223G0001X', 'Y'
        with zipfile.ZipFile(self.out / 'nppes.zip', 'w') as z:
            z.writestr('pl_pfile_local.csv',
                       'NPI,Secondary,,City,State,Postal Code,,Telephone Number,Extension,Fax Number\n'
                       '1000000000,22 Elm St,,Chicago,IL,60606,,3125550150,123,3125550151\n')
            z.writestr('npidata_pfile_local.csv', ','.join(head) + '\n' + ','.join(row))
            z.writestr('othername_pfile_local.csv', 'NPI,Name,Type\n')
        sources.nppes(self.out, {'60606'}, 'test')
        output = list(sources.lines(self.out / 'nppes.jsonl'))
        self.assertEqual([(r['site'], r['phone'], r['fax'], r['enumerated']) for r in output],
                         [('primary', NPI['phone'], NPI['fax'], '01/01/2026'),
                          ('secondary', '3125550150', '3125550151', '01/01/2026')])

    def test_reextract_must_match_including_order_and_missing_rows(self):
        path = self.out / 'partial'
        other = self.out / 'full'
        path.write_text(json.dumps({k: v for k, v in NPI.items() if k not in ('fax', 'enumerated')}))
        other.write_text(json.dumps(NPI))
        self.assertEqual(list(registry.providers(path, other)), [NPI])
        for value in ('', json.dumps(dict(NPI, phone='3125550188')), (json.dumps(NPI) + '\n') * 2):
            other.write_text(value)
            with self.assertRaisesRegex(ValueError, 'frozen'):
                list(registry.providers(path, other))

    def test_fax_and_phone_can_overlap_and_different_buildings_do_not_trigger(self):
        contacts = {'offices': [OFFICE]}
        alerts, recent = registry.records(contacts, [NPI], TODAY)
        self.assertFalse(alerts[0]['also_phone'])
        self.assertEqual(recent[0]['overlap'], 'building')
        alternate = dict(NPI, npi='1000000001', phone=OFFICE['phone'], fax='', org='')
        alerts, recent = registry.records(contacts, [alternate, NPI], TODAY)
        self.assertTrue(alerts[0]['also_phone'])
        self.assertEqual(len(recent), 1)
        self.assertFalse(registry.records(contacts, [dict(NPI, address='124 Main St')], TODAY)[0])

    def test_trailing_year_uses_enumeration_and_keeps_other_phone_locations(self):
        rows = [dict(NPI, address='99 First St', phone=OFFICE['phone'], enumerated=x, updated='12/19/2026')
                for x in ('12/21/2025', '12/20/2025', '12/21/2026')]
        _, recent = registry.records({'offices': [OFFICE]}, rows, TODAY)
        self.assertEqual([r['enumerated'] for r in recent], ['2025-12-21'])
        self.assertEqual(recent[0]['overlap'], 'other_building')
        self.assertEqual(recent[0]['same_phone'], OFFICE['id'])
        with self.assertRaisesRegex(ValueError, 'predates'):
            registry.records({}, [{'phone': '3125550100'}], TODAY)

    def test_omitted_and_opposing_directions_remain_separate_from_strict_matches(self):
        west = dict(OFFICE, address='123 W Main St, Ste 8')
        sites = [dict(NPI, address='123 Main St', suite='8', phone=OFFICE['phone']),
                 dict(NPI, address='123 E Main St', suite='10')]
        _, recent = registry.records({'offices': [west]}, sites, TODAY)
        frozen = json.dumps(recent)
        hints = list(registry.address_flags([west], recent))
        self.assertEqual(json.dumps(recent), frozen)
        self.assertEqual({r['overlap'] for r in recent}, {'other_building', 'unlinked'})
        self.assertEqual({(x['reason'], x['phone_comparison'], x['unit_comparison']) for x in hints},
                         {('missing_direction', 'same', 'same'),
                          ('different_directions', 'different', 'different')})

    def test_compass_street_names_and_unrelated_addresses(self):
        north = dict(OFFICE, address='123 W North Ave')
        rejected = [dict(NPI, address='123 W South Ave'), dict(NPI, address='123 North St'),
                    dict(NPI, address='123 North Ave', zip='60604'), dict(NPI, address='125 North Ave'),
                    dict(NPI, address='PO Box 123'), dict(NPI, address='123 W North Avenue')]
        self.assertEqual(list(registry.address_flags([north], rejected)), [])
        item, = registry.address_flags([north], [dict(NPI, address='123 North Ave', phone=None)])
        self.assertEqual(item['reason'], 'missing_direction')
        self.assertEqual((item['phone_comparison'], item['unit_comparison']), ('unknown', 'unspecified'))

    def test_suffix_review_keeps_street_and_boulevard_separate(self):
        office = dict(OFFICE, address='123 N Main St Ste 9')
        rows = [dict(NPI, address='123 N Main Blvd', suite='9'),
                dict(NPI, address='123 N Main Mallard'), dict(NPI, address='123 S Main Ave')]
        _, recent = registry.records({'offices': [office]}, rows, TODAY)
        item, = registry.address_flags([office], recent)
        self.assertEqual((item['reason'], item['unit_comparison']), ('different_suffixes', 'same'))
        self.assertTrue(all(x['overlap'] == 'unlinked' for x in recent))

    def test_distinct_unit_at_the_same_building_and_phone_is_visible(self):
        practice = dict(OFFICE, address='123 Main St, Ste 02')
        registration = dict(NPI, address='123 Main St', suite='2', phone=OFFICE['phone'])
        item, = registry.address_flags([practice], [registration])
        self.assertEqual((item['reason'], item['phone_comparison'], item['unit_comparison']),
                         ('check_unit', 'same', 'different'))
        self.assertEqual(item['office_id'], practice['id'])
        self.assertEqual(list(registry.address_flags([practice], [NPI])), [])

    def test_matching_room_suppresses_unrelated_neighbors_but_keeps_shared_phone(self):
        first = dict(OFFICE, address='123 Main St Ste 1')
        second = dict(OFFICE, id='two', address='123 Main St Ste 2', phone='3125550169')
        reg = dict(NPI, suite='2', phone=second['phone'])
        self.assertEqual(list(registry.address_flags([first, second], [reg])), [])
        flag, = registry.address_flags([first, second], [dict(reg, phone=first['phone'])])
        self.assertEqual(flag['office_id'], first['id'])
        self.assertEqual(flag['reason'], 'check_unit')
