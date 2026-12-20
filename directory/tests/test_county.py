"""County points are location evidence only. Synthetic rows exercise the risky cases."""
import datetime as dt
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from scrapers.office_directory.county import index_targets, resolve_points
from scrapers.office_directory.geo import reviewed_points
from scrapers.office_directory.identity import site
from scrapers.office_directory.resolve import Resolver


def office(name='420 W Sample St', zip_code='60045'):
    return dict(address=name, zip=zip_code)


def point(name='420 W Sample St', unit=None, lat=42.224, lon=-87.875):
    return ('60045', name, unit, lat, lon)


def resolve(target, cards=(), **geo):
    dummy = SimpleNamespace(tied=lambda group, *_: list(cards) if group == 'cards' else [])
    ctx = SimpleNamespace(geo=geo, reviewed_points={}, clusters={}, geo_warnings=[], estimates={}, e=dummy)
    return Resolver.geocode(ctx, site(target), '8475550111')


class CountyPointsTest(TestCase):
    def test_kendall_review_restricted_to_address_layer_suite_and_office(self):
        record = dict(address='4781 IL Rte 71, Ste 3', zip='60543', office='sample',
                      lat=41.675, lon=-88.356, source='county_point',
                      date='2026-12-20', note='Synthetic address match.')
        base = 'https://maps.co.kendall.il.us/server/rest/services/Hosted/'
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'points.json'

            def read(layer):
                path.write_text(json.dumps([dict(record, url=base + layer + '/FeatureServer/0')]))
                return reviewed_points(path, dt.date(2026, 12, 20))

            addr = site(record)
            self.assertEqual(set(read('Address_Points')), {(addr.building, addr.unit, 'sample')})
            with self.assertRaises(ValueError):
                read('Other')

    def test_crestwood_corrected_zip_keeps_only_reviewed_direction_variant(self):
        census = {'60418|13442|cicero ave': dict(source='census_range', lat=41.648, lon=-87.738)}
        self.assertEqual(resolve(office('13442 S Cicero Ave', '60418'), census=census),
                         dict(source='map_variant', lat=41.648, lon=-87.738))
        for other in ('13442 N Cicero Ave', '13440 S Cicero Ave', '13442 S Cicero Ct'):
            self.assertFalse(resolve(office(other, '60418'), census=census))

    def test_changed_street_wrong_house_wrong_zip_and_bad_coordinates(self):
        targets = index_targets([office()])
        self.assertEqual(resolve_points(targets, {'lake_county': [
            point('421 W Sample St'), point('420 E Sample St'), point('420 W Other St'),
            ('60046', '420 W Sample St', None, 42.3, -87.8), point(lat='N/A'), point(lon=-89.1),
        ]}), ({}, {}, {}))

    def test_suite_cannot_geocode_another_building_in_a_large_plaza(self):
        targets = index_targets([office()])
        exact, units, aliases = resolve_points(targets, {'lake_county': [
            point(unit='Suite 100'), point(unit='104', lat=42.227),
            point(unit='104', lat=42.228), point(unit='Floor 1', lat=42.223),
        ]})
        self.assertFalse(exact or aliases)
        self.assertEqual(len(units), 1)
        self.assertEqual(resolve(office('420 W Sample St, Ste 100'), local_unit=units),
                         dict(source='lake_county', lat=42.224, lon=-87.875))
        for label in ('', ', Ste 104', ', Ste 10', ', Ste 1'):
            self.assertFalse(resolve(office('420 W Sample St' + label), local_unit=units))

    def test_variant_needs_support_nearby(self):
        short = office('420 Sample St')
        key = site(short).building
        exact, units, variants = resolve_points(index_targets([short]), {'cook_county': [point()]})
        self.assertFalse(exact or units)
        self.assertEqual(variants[key]['source'], 'county_variant')
        self.assertFalse(resolve(short, county_variant=variants))
        for delta, source in [(0.00005, 'county_variant'), (0.001, 'national_variant')]:
            other = {key: dict(lat=42.224 + delta, lon=-87.875, source='national_variant')}
            self.assertEqual(resolve(short, county_variant=variants, aliases=other)['source'], source)
        self.assertEqual(resolve_points(index_targets([short]), {'cook_county': [
            point(), point('420 E Sample St', lon=-87.865),
        ]}), ({}, {}, {}))

    def test_nearby_business_does_not_outvote_distant_address_variant(self):
        short = office('420 Sample St')
        key = site(short).building
        national = {key: dict(lat=42.225, lon=-87.875, source='national_variant')}
        alias = {key: dict(lat=42.224, lon=-87.875, source='county_variant')}
        result = resolve(short, cards=[dict(lat=42.22405, lon=-87.875)],
                         aliases=national, county_variant=alias)
        self.assertEqual(result, national[key])

    def test_tight_building_but_distant_cross_source_disagreement(self):
        key = site(office()).building
        exact, units, _ = resolve_points(index_targets([office()]), {'kane_county': [
            point(unit='102'), point(unit='103', lat=42.22401),
        ]})
        self.assertFalse(units)
        self.assertEqual(resolve(office(), county=exact)['source'], 'kane_county')
        other = {key: dict(lat=42.228, lon=-87.875, source='national_address')}
        self.assertFalse(resolve(office(), county=exact, national=other))
        other[key]['lat'] = 42.2244
        self.assertEqual(resolve(office(), county=exact, national=other)['source'], 'kane_county')
