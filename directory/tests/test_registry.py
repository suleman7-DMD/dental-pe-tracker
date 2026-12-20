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
