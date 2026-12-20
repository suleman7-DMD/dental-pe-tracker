"""Fictitious supplemental directory tests."""
import datetime as dt
from types import SimpleNamespace
from unittest import TestCase

from scrapers.office_directory import exchange, profiles


class ExchangeTests(TestCase):
    product = '01234IL5678901'

    def test_index_requires_complete_supported_urls(self):
        host = exchange.GUARDIAN
        provider = host + 'Provider_2026-'
        plan = host + 'Plan_2026.json'
        index = dict(provider_urls=[provider + '2.json', provider + '1.json', 'https://example.org/file.json'],
                     plan_urls=[plan])
        self.assertEqual(exchange.urls('guardian', index, 2026), (plan, [provider + '1.json', provider + '2.json']))
        with self.assertRaises(ValueError):
            exchange.urls('guardian', index, 2027)
        with self.assertRaises(ValueError):
            exchange.urls('guardian', dict(index, provider_urls=[provider + '2.json']), 2026)

    def test_plan_year_geography_and_tier_must_match(self):
        plan = dict(plan_id=self.product, years=[2026], network_tier='IN-NETWORK')
        address = dict(address='123 Main Street', city='Chicago', zip='60601', phone='3125550102', state='IL')
        other = dict(plan, plan_id='01234IN5678901')
        future = dict(plan, years=[2027])
        outside = dict(plan, network_tier='DC--OUT-OF-NETWORK-VALUE-PLAN')
        ids = exchange.illinois([plan, other, future], 2026)
        self.assertEqual(ids, {self.product})
        person = dict(npi='1234567890', type='INDIVIDUAL', addresses=[address], specialty=['General Dentist'],
                      plans=[plan, other])
        rows = list(exchange.project(person, {'60601'}, ids, 2026))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['products'], [self.product])
        self.assertNotIn('name', rows[0])
        for change in (dict(plans=[other, future, outside]), dict(plans=[]), dict(specialty=['Endodontics']),
                       dict(type='FACILITY'), dict(addresses=[dict(address, zip='60602')])):
            with self.subTest(change=change):
                self.assertFalse(list(exchange.project(dict(person, **change), {'60601'}, ids, 2026)))

    def test_ambiguous_providers_and_excessive_fanout_skipped(self):
        e = SimpleNamespace(suppressed={'1000000000'}, specialists={'2000000000'}, check_scope={'3000000000'})
        row = dict(npi='4000000000', address='456 W Main St', zip='60601', products=[self.product])
        entries = [dict(row, npi=str(i*1000000000)) for i in range(1, 5)]
        self.assertEqual(list(exchange.eligible(entries, [self.product], e)), [row])
        self.assertFalse(list(exchange.eligible([dict(row, address=f'{i} Main St') for i in range(1, 14)],
                                                 [self.product], e)))

    def test_no_rollover_for_previous_years_plan(self):
        catalog = dict(bestlife=dict(product='bestlife', label=exchange.LABEL['bestlife'], kind='exchange',
                                    link=exchange.INDEX['bestlife'], date='2026-12-20'))
        profiles.check_catalog(catalog, dt.date(2026, 12, 21))
        with self.assertRaises(ValueError):
            profiles.check_catalog(catalog, dt.date(2027, 1, 1))
        with self.assertRaises(ValueError):
            profiles.check_catalog(dict(bestlife=dict(catalog['bestlife'],link='https://example.org/feed')),
                                   dt.date(2026, 12, 21))
