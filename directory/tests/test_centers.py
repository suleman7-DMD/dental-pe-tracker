import datetime as dt
import unittest

from scrapers.office_directory import centers, notes


def page(**changes):
    fields = dict.fromkeys(centers.FIELDS, '')
    fields.update(HCC_STATUS_DESC='Active', HCC_TYP_DESC='Service Site', HCC_LOC_DESC='Permanent',
                  BPHC_SITE_NUM='BPS-H80-001234', SITE_NM='Clinic', SITE_ADDRESS='400 Main St Suite 6',
                  SITE_ZIP_CD='60601-1234', SITE_DATA_SOURCE='ESR_SCP',
                  GRANTEE_NM='Health center', GRANT_NUM='H80CS00000')
    fields.update(changes)
    return dict(features=[dict(attributes=fields)])


def fact(kind, tags, text='An office describes its care model.', scope='office'):
    return dict(kind=kind, tags=tags.split(), text=text, scope=scope, date='2026-12-20',
                link='https://example.org/services/')


def claim(unit=6, key='office'):
    return dict(id=key, zip='60601', address=f'400 Main St Ste {unit}', profile=dict(notes=[
        fact('affiliation', 'community_clinic fqhc', 'The clinic offers adult care at BPS-H80-001234.')]))


class CentersTest(unittest.TestCase):
    def test_no_automatic_clinic_label_for_building_or_suite(self):
        data = centers.decode(page(), 1)
        offices = [dict(id='same', zip='60601', address='400 Main St Ste 6'),
                   dict(id='another', zip='60601', address='400 Main St Ste 7')]
        rows, proofs = centers.compare(data, offices, {'60601'})
        self.assertEqual(proofs, [])
        self.assertEqual(rows[0]['compatibleUnits'], 'same')
        self.assertEqual(rows[0]['otherUnits'], 'another')
        self.assertEqual(rows[0]['reviewed'], '')

    def test_proof_links_organization_and_dental_source(self):
        rows, proofs = centers.compare(centers.decode(page(), 1), [claim()], {'60601'})
        self.assertEqual(rows[0]['reviewed'], 'office')
        self.assertEqual(proofs[0]['award'], 'H80CS00000')
        self.assertEqual(proofs[0]['link'], 'https://example.org/services/')

    def test_site_conflicts_cannot_verify_claim(self):
        for offices, changes in [([claim(7)], {}), ([claim(), claim(key='other')], {}),
                                 ([claim()], dict(HCC_LOC_DESC='Seasonal')),
                                 ([claim()], dict(BPHC_SITE_NUM='BPS-H80-001235'))]:
            with self.assertRaises(ValueError):
                centers.compare(centers.decode(page(**changes), 1), offices, {'60601'})

    def test_incomplete_or_mixed_source_fails(self):
        for obj in [dict(page(), exceededTransferLimit=True), dict(error='busy'), page(SITE_DATA_SOURCE=''),
                    page(GRANT_NUM=''), page(HCC_STATUS_DESC='Closed'), page(SITE_ZIP_CD=''),
                    page(BPHC_SITE_NUM='BPS-LAL-001234')]:
            with self.assertRaises(ValueError):
                centers.decode(obj, 1)
        with self.assertRaises(ValueError):
            centers.decode(page(), 2)
        with self.assertRaises(ValueError):
            centers.decode(dict(features=page()['features'] * 2), 2)

    def test_look_alike_has_its_own_program(self):
        records = centers.decode(page(SITE_DATA_SOURCE='FQHC_LKL', BPHC_SITE_NUM='BPS-LAL-001234',
                                      FQHC_ORG_NM='Health center B', FQHC_LAL_NUM='LAL00000',
                                      GRANT_NUM='', GRANTEE_NM=''), 1)
        self.assertEqual(records['BPS-LAL-001234']['program'], 'look_alike')
        self.assertEqual(records['BPS-LAL-001234']['organization'], 'Health center B')

    def test_specific_claims_reject_wrong_tags_and_scopes(self):
        day = dt.date(2026, 12, 20)
        for note in [fact('team', 'owner_associate'), fact('team', 'solo multi_dentist'),
                     fact('team', 'multi_site single_site'), fact('work', 'dentist_role'),
                     fact('work', 'dentist_role recruitment', scope='practice'),
                     fact('work', 'workload', scope='practice'), fact('affiliation', 'local_brand'),
                     fact('affiliation', 'affiliation dentist_owned_group'),
                     fact('affiliation', 'multi_site dentist_owned_group'),
                     fact('affiliation', 'affiliation multi_site dentist_owned_group', scope='practice'),
                     fact('team', 'dentist_owned_group'),
                     fact('affiliation', 'affiliation local_brand national_brand dso'),
                     fact('affiliation', 'fqhc community_clinic'),
                     fact('affiliation', 'fqhc community_clinic', 'Review of BPS-LAL-003456.')]:
            with self.assertRaises(ValueError):
                notes.check_public(note, day)
        for note in [fact('work', 'dentist_role recruitment'), fact('team', 'owner_associate multi_dentist'),
                     fact('work', 'operatories'), fact('affiliation', 'affiliation dso local_brand'),
                     fact('affiliation', 'affiliation multi_site dentist_owned_group'),
                     fact('affiliation', 'affiliation dso multi_site local_brand dentist_owned_group'),
                     fact('affiliation', 'fqhc fqhc_look_alike community_clinic', 'Site BPS-LAL-003456.'),
                     claim()['profile']['notes'][0]]:
            notes.check_public(note, day)
