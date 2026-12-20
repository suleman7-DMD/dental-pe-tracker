"""Scope protections for reviewed employment offers and plan products."""
import datetime as dt
import unittest

from scrapers.office_directory import notes


class PracticeEvidence(unittest.TestCase):
    def check(self, tags, *, kind='work', scope='office', **other):
        today = dt.date(2026, 12, 20)
        notes.check_public(dict(kind=kind, tags=tags.split(), date=today.isoformat(), scope=scope,
                                text='Check eligibility and terms with the practice.',
                                link='https://example.com/careers/', **other), today)

    def test_terms_need_the_reviewed_dentist_ad(self):
        for term in ('new_grad', 'daily_minimum'):
            with self.assertRaises(ValueError):
                self.check('careers training recruitment ' + term)
            with self.assertRaises(ValueError):
                self.check('recruitment dentist_role ' + term, scope='practice')
            self.check('recruitment dentist_role ' + term)

    def test_group_development_is_allowed_with_explicit_review(self):
        for tags in ('mentorship', 'partnership_path', 'training partnership_path'):
            with self.assertRaises(ValueError):
                self.check(tags)
        for tags in ('training mentorship', 'careers partnership_path'):
            self.check(tags, scope='practice')
            with self.assertRaises(ValueError):
                self.check(tags, scope='practice', method='website')

    def test_plan_specific_claims_need_review(self):
        for tags in ('delta_ppo', 'medicare_advantage'):
            with self.assertRaises(ValueError):
                self.check(tags, kind='payment')
        for tags in ('ppo delta_ppo', 'medicare medicare_advantage', 'delta_premier', 'dmo'):
            self.check(tags, kind='payment')
            with self.assertRaises(ValueError):
                self.check(tags, kind='payment', method='website')
