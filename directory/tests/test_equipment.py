"""Fictional facility pages. Only reviewed, bounded counts can enter the public projection."""
import datetime as dt
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from scrapers.office_directory import equipment as eq, notes, profiles, sources

DAY = dt.date(2026, 12, 20)
TIME = DAY.isoformat() + 'T12:00:00+00:00'
FAC = '9999901'
OFFICE = dict(id='example-dentist', name='Cypress Dental', address='100 E Lake St, Ste 101',
              zip='60601', city='Chicago', phone='3125550141', website=None, grade='reviewed',
              facility=FAC, sources={'iema': DAY.isoformat()})
REG = dict(OFFICE, id=FAC, name='Cypress Dental, P.C.', phone_profile='(312) 555-0141',
           address_full='100 E Lake St, Ste 101, Chicago, IL, 60601-1234',
           active=7, mobile=False, status='Open', category='Dentist', fetched=TIME)


def page(locations=None, kind='Dental Rad'):
    if locations is None:
        locations = ['Op 01', 'OP-1', 'room 2', 'Hygiene', 'CBCT', 'Portable', 'Pan']
    head = ''.join(f'<th>{s}</th>' for s in eq.HEADERS)
    rows = ''
    for i, loc in enumerate(locations):
        values = [f'item-{i}', kind, 'Device manufacturer', 'Private model', loc, 'Private serial', '1', '2']
        rows += '<tr>' + ''.join(f'<td>{s}</td>' for s in values) + '</tr>'
    labels = ''.join(f'<label>{name}: {value}</label>' for name, value in [
        ('Name', REG['name']), ('Facility ID', FAC), ('Status', REG['status']),
        ('Physical Address', REG['address_full']), ('Phone', REG['phone_profile'])])
    return labels + f'<table id="active-items"><thead>{head}</thead><tbody>{rows}</tbody></table>'


RAW = dict(checked=TIME, **eq.summarize(page(), FAC))
RECORD = dict(id=OFFICE['id'], bind=notes.binding(OFFICE), **RAW)


class Equipment(TestCase):
    def test_keeps_only_counts_and_distinguishes_location_labels(self):
        eq.check(RAW)
        self.assertEqual(RAW['signature'], eq.signature(REG))
        self.assertEqual([RAW[k] for k in ['dental', 'portable', 'opLabels', 'roomLabels',
                                          'hygiene', 'cbct', 'panoramic']], [7, 1, 1, 1, 1, 1, 1])
        text = eq.describe(RECORD)
        self.assertIn('1 operatory label', text)
        self.assertIn('1 room label', text)
        self.assertNotIn('7 operatories', text)
        self.assertNotRegex(json.dumps(RECORD), r'item-|Private|manufacturer|101, Chicago|OP-1|555-0141')
        self.assertEqual(eq.summarize(page(['Rm 2', 'Op 9'], kind='Non-dental'), FAC)['dental'], 0)

    def test_does_not_expand_ranges_or_count_portable_devices_as_rooms(self):
        r = eq.summarize(page(['Op 5-8', 'Rm 01', 'Room 1', 'OP 9', 'Op9', 'OP-9',
                               'Mobile OP 5', 'Handheld CBCT', 'Nomad Hyg', 'Hyg 1']), FAC)
        self.assertEqual((r['opLabels'], r['roomLabels'], r['portable'], r['cbct'], r['hygiene']),
                         (1, 1, 3, 0, 1))

    def test_rejects_schema_drift_and_duplicate_rows(self):
        data = page()
        for change in [data.replace('Equip ID', 'ID'), data.replace('item-1', 'item-2'),
                       data.replace('item-2', ''), data.replace(FAC, '9999922'),
                       data.replace('active-items', 'inactive-items'), data.replace('<td>Private model</td>', '')]:
            with self.assertRaises(ValueError):
                eq.summarize(change, FAC)

    def test_rejects_corrupt_counts_or_extra_fields(self):
        for change in [dict(serial='unwanted'), dict(dental=True), dict(roomLabels=-1), dict(portable=7),
                       dict(active=6), dict(active=8), dict(roomLabels=6), dict(hygiene=8), dict(dental=10000),
                       dict(bind='other'), dict(facility='1234'), dict(signature='x'), dict(checked='2026-12-20')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                eq.index([dict(RECORD, **change)], bound=True)
        for dup in [RECORD, dict(RECORD, id='other'), dict(RECORD, facility='9999933')]:
            with self.assertRaises(ValueError):
                eq.index([RECORD, dup], bound=True)

    def test_matching_rejects_name_phone_suite_and_registration_changes(self):
        def reason(o=OFFICE, r=REG, data=RAW):
            return eq.Matching([o], [r], DAY).exclude(o, data)
        self.assertFalse(reason(data=RECORD))
        for change in [dict(name='Cypress Family Dental'), dict(phone='3125550199'),
                       dict(address='100 E Lake St'), dict(address='100 E Lake St, Ste 102'),
                       dict(zip='60602'), dict(facility='9999931')]:
            self.assertTrue(reason(o=dict(OFFICE, **change)))
        for change in [dict(category='Hospital'), dict(status='Closed'), dict(active=9), dict(phone='3125550199'),
                       dict(mobile=True), dict(phone_profile=''), dict(address_full='100 E Lake St, Chicago, IL, 60601'),
                       dict(name='Cypress Clinic'), dict(fetched='2026-08-18')]:
            reg = dict(REG, **change)
            self.assertTrue(reason(r=reg, data=dict(RAW, signature=eq.signature(reg))))
        self.assertTrue(reason(r=dict(REG, name='Cypress Dental')))
        self.assertTrue(reason(data=dict(RAW, dental=6)))
        self.assertTrue(reason(data=dict(RAW, portable=7)))
        self.assertTrue(reason(o=dict(OFFICE, website='https://example.org/'), data=RECORD))
        self.assertTrue(reason(data=dict(RECORD, id='some-other-dentist')))

    def test_distinguishes_surname_order_from_changed_names(self):
        self.assertTrue(eq._name_match('Jane B. Smith, DDS', 'Smith, Jane B., D.D.S.'))
        self.assertFalse(eq._name_match('Jane B Smith, DDS', 'Smith Jane A DDS'))
        self.assertFalse(eq._name_match('Dental Center', 'Dental Center'))
        self.assertFalse(eq._name_match('A Dental Care', 'B Dental Care'))
        self.assertFalse(eq._name_match('Smile Lake Dental', 'Lake Smile Dental'))

    def test_shared_sites_require_two_distinct_suites(self):
        other = dict(OFFICE, id='other', facility='9999933')
        for addr in [OFFICE['address'], '100 E Lake St']:
            self.assertEqual(eq.Matching([OFFICE, dict(other, address=addr)], [REG], DAY)
                             .exclude(OFFICE, RECORD), 'shared')
            reg = dict(REG, id='9999933', address=addr)
            self.assertEqual(eq.Matching([OFFICE], [REG, reg], DAY).exclude(OFFICE, RECORD), 'shared')
        self.assertFalse(eq.Matching([OFFICE, dict(other, address='100 E Lake St, Ste 102')], [REG], DAY)
                         .exclude(OFFICE, RECORD))
        self.assertTrue(eq.Matching([OFFICE, dict(other, facility=FAC)], [REG], DAY).exclude(OFFICE, RECORD))

    def test_preserves_cautions_permits_and_existing_technology(self):
        for kind in ['contact', 'facility', 'technology']:
            self.assertFalse(eq.eligible([], {kind}))
            self.assertFalse(eq.eligible([dict(kind=kind, tags=['anything'])], set()))
        self.assertTrue(eq.eligible([eq.fact(RECORD)], set()))
        self.assertTrue(eq.eligible([], {'work'}))

    def test_technology_only_no_inferred_chairs_or_modality(self):
        fact = eq.fact(RECORD)
        self.assertEqual((fact['tags'], fact['kind'], fact['scope']), (['equipment'], 'technology', 'office'))
        def validate(value, date=DAY):
            profiles.validate(dict(OFFICE, profile={'notes': [value]}), {}, date)
        validate(fact, DAY + dt.timedelta(days=120))
        with self.assertRaises(ValueError):
            validate(fact, DAY + dt.timedelta(days=121))
        for change in [dict(link=eq.reference('9999999')), dict(link=fact['link'] + '#x'), dict(kind='facility'),
                       dict(link='https://example.org/'), dict(scope='practice'), dict(method='website'),
                       dict(tags=['equipment', 'cbct']), dict(tags=['equipment', 'operatories'])]:
            with self.assertRaises(ValueError):
                validate(dict(fact, **change))
        with self.assertRaises(ValueError):
            notes.latest([dict(fact, bind=RECORD['bind'], id=OFFICE['id'])], DAY)

    def test_projection_requires_reviewed_row_clean_identity_and_current_dates(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            path = out / 'reviewed.jsonl'
            data = SimpleNamespace(out=out, as_of=DAY, all_facilities=[REG], proof=lambda a, n: {})
            def build(row=OFFICE):
                obj = dict(row)
                profiles.enrich(data, [obj], observations=out/'manual.jsonl', hosts={})
                return obj.get('profile', {}).get('notes', [])
            with patch.object(eq, 'LEDGER', path), patch.object(profiles, 'directory_sources', return_value={}), \
                    patch.object(profiles, 'previous_zips', return_value={}), \
                    patch.object(profiles, 'listings', return_value=[]), \
                    patch.object(profiles, 'listed_dentists', return_value=[]):
                self.assertEqual(build(), [])
                path.write_text(json.dumps(RECORD))
                self.assertEqual(build(), [eq.fact(RECORD)])
                self.assertEqual(build(dict(OFFICE, name='New Dentist')), [])
                data.as_of = DAY + dt.timedelta(days=121)
                self.assertEqual(build(), [])
                data.as_of = DAY - dt.timedelta(days=1)
                self.assertEqual(build(), [])

    def test_offline_proposals_do_not_modify_live_input(self):
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            (out/'equipment').mkdir()
            (out/'equipment/state.jsonl').write_text(json.dumps(RAW))
            (out/'iema.jsonl').write_text(json.dumps(REG))
            sources.dump(out/'edition.json', {'offices': [OFFICE]})
            before = sources.digest(out/'edition.json')
            journal = out/'notes.jsonl'
            journal.touch()
            with patch.object(notes, 'JOURNAL', journal), patch.object(eq, 'LEDGER', out/'accepted.jsonl'), \
                    patch.object(eq, 'collect') as visit:
                eq.write(out, DAY, offline=True)
                visit.assert_not_called()
                self.assertFalse(eq.LEDGER.exists())
                self.assertEqual(journal.read_bytes(), b'')
            self.assertEqual(before, sources.digest(out/'edition.json'))
            self.assertEqual(list(sources.lines(out/'equipment/proposed.jsonl')), [RECORD])
