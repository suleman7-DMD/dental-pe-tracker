import unittest

from scrapers.office_directory import notes, relationships


class RelationshipsTest(unittest.TestCase):
    def setUp(self):
        self.day = '2026-12-20'
        self.one = dict(id='a', name='Dental', address='1415 W Lake St, Ste 101',
                        phone='3125551212', zip='60607', website='https://office.com/')
        self.two = dict(self.one, id='b', address='1415 W Lake St, Ste 102')
        self.bundle = dict(asOf=self.day, offices=[self.one, self.two])

    def test_same_building_different_suite_or_ambiguous_contact(self):
        row = dict(self.one, org='Sample Dental LLC', npi='1234567890')
        result = relationships.graph(self.bundle, registrations=[row])
        self.assertEqual([(e['office'], e['status']) for e in result['edges']
                          if e['relation']=='registered_entity'], [('a', 'reference_only')])
        self.two['address'] = self.one['address']
        result = relationships.graph(self.bundle, registrations=[row])
        self.assertFalse(any(e['relation'].startswith('registered_') for e in result['edges']))

    def test_support_requires_matching_live_note_date_link_and_contact(self):
        u = self.one['website']
        row = dict(id='a', checked=self.day, bind=notes.binding(self.one), support='Org', group=u)
        def count():
            return sum(e['relation'] == 'support' for e in relationships.graph(
                self.bundle, supports=[row])['edges'])
        self.assertEqual(count(), 0)
        note = dict(kind='affiliation', link=u, date=self.day, text='Org supports this practice.', tags=['affiliation','dso'], scope='practice')
        self.one['profile'] = dict(notes=[note])
        self.assertEqual(count(), 1)
        row['checked'] = '2026-12-19'
        self.assertEqual(count(), 0)
        row['checked'] = self.day
        row['group'] += 'different'
        self.assertEqual(count(), 0)
        row['group'] = u
        self.one['phone'] = '3125551234'
        self.assertEqual(count(), 0)

    def test_shared_roster_tenant_and_copy_never_prove_support(self):
        u = self.one['website']
        ats = 'https://recruiting.paylocity.com/recruiting/jobs/'
        rows = [dict(id=o['id'], relation=kind, checked=self.day, bind=notes.binding(o), link=u, target=value)
                for o in [self.one,self.two] for kind,value in [
                    ('recruiter', ats+'List/34/Team'), ('name_on_roster','Example Person')]]
        pages = [dict(host='office.com',fetched=self.day,pages=[dict(url=u,contact='Orahh')])]
        result = relationships.graph(self.bundle, observations=rows, pages=pages)
        self.assertEqual({c['relation'] for c in result['clusters']}, {'name_on_roster','domain','copy','recruiter'})
        self.assertFalse(any(e['status']=='documented' for e in result['edges']))
        for suffix in ('', 'List/34/Team?session=123', 'Details/345', 'List/34/Team#apply'):
            self.assertIsNone(relationships.recruiting_tenant(ats + suffix))
        self.assertNotEqual(relationships.recruiting_tenant(ats+'List/34/Team'),
                            relationships.recruiting_tenant(ats+'List/56/Team'))

    def test_research_leads_require_concordant_reviewed_anchors(self):
        groups = {('copy', 'same claim'): {'a', 'b', 'c', 'd'},
                  ('recruiter', 'list/42'): {'a', 'b', 'c'},
                  ('domain', 'agency.org'): {'a', 'b', 'd', 'e'},
                  ('name_on_roster', 'two names'): {'a', 'b', 'e'}}
        checked = {'a': 'Clinic Group', 'b': 'Clinic Group'}
        results = relationships.leads(groups, checked, checked)
        self.assertEqual([(r['office'], r['status']) for r in results],
                         [('c', 'strong_lead'), ('d', 'weak_lead')])
        self.assertEqual(relationships.leads(groups, {'a': 'X'}, checked), [])
        self.assertEqual(relationships.leads(groups, {'a': 'X', 'b': 'Y'}, checked), [])
        self.assertEqual(relationships.leads(groups, checked, {'a', 'b', 'c', 'd'}), [])

    def test_previous_group_name_and_network_never_replace_the_supporter(self):
        u = self.one['website']
        archive = dict(id='a', checked=self.day, bind=notes.binding(self.one),
                       support='Group Co', affiliation=u)
        self.one['profile'] = dict(notes=[dict(kind='affiliation', link=u, date=self.day,
            scope='practice', tags=['affiliation','dso'],
            text='Group Co supports Office Network. Former Group reported an affiliation in 2017.')])
        old = dict(archive, relation='historical_affiliation', year=2017, target='Former Group', link=u)
        brand = dict(archive, relation='network_name', target='Office Network', link=u)
        def observed(*rows):
            g = relationships.graph(self.bundle, supports=[archive], observations=rows)
            return [(r['target'], r['status']) for r in g['edges']
                    if r['relation'] in ('historical_affiliation','network_name','support')]
        self.assertEqual(observed(old, brand), [('Group Co', 'documented'), ('Former Group', 'historical'),
                                               ('Office Network', 'documented')])
        for changed in [dict(year=2018), dict(link=u+'other'), dict(target='Unrelated'),
                        dict(checked='2026-12-19'), dict(bind='different')]:
            self.assertEqual(observed(dict(old, **changed)), [('Group Co', 'documented')])
        archive['support'] = 'Different Group'
        self.assertEqual(observed(old, brand), [])

    def test_structured_phone_conflict_is_private_and_never_a_link(self):
        u = self.one['website']
        card = dict(address=self.one['address'], zip='60607', phone='3125552211')
        page = dict(visible_only=True, url=u, phones=[self.one['phone']], cards=[card])
        def check(offices, **edits):
            pages = [dict(host='office.com', fetched=self.day, pages=[dict(page, **edits)])]
            g = relationships.graph(dict(self.bundle, offices=offices), pages=pages)
            self.assertFalse(any(e['target'] == card['phone'] for e in g['edges']))
            return g['contactChecks']
        self.assertEqual(len(check([self.one])), 1)
        self.assertEqual(self.one['phone'], '3125551212')
        for edits in (dict(phones=[]), dict(phones=[card['phone'],self.one['phone']]),
                      dict(visible_only=False), dict(blocked=True), dict(url='https://other.org/'),
                      dict(cards=[dict(card, address=self.two['address'])])):
            self.assertEqual(check([self.one], **edits), [])
        self.assertEqual(check([self.one, self.two]), [])

    def test_long_street_typo_is_a_prompt_only(self):
        a = relationships.site(dict(zip='60194', address='2215 W Schaumburg Rd'))
        def check(address, zipcode='60194'):
            b = relationships.site(dict(zip=zipcode, address=address))
            return relationships.metadata_street(a, b)
        self.assertEqual(check('2215 W Schaumberg Rd'), 'spelling')
        self.assertEqual(check('2215 West Schaumburg Road'), 'exact')
        self.assertIsNone(check('2215 E Schaumburg Rd'))
        self.assertIsNone(check('2215 W Schaumberg Rd', '60195'))
        self.assertIsNone(check('2216 W Schaumburg Rd'))
        self.assertIsNone(check('2215 W Schaumburg St'))
        self.assertIsNone(check('2215 W Schoumberg Rd'))
