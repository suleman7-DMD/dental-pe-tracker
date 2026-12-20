"""Cache recovery, release integrity and narrow review exceptions."""
import datetime as dt
import json
import tempfile
from collections import defaultdict
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from scrapers.office_directory import decisions, sites
from scrapers.office_directory.identity import site
from scrapers.office_directory.release import verify_collection
from scrapers.office_directory.resolve import Resolver, signature
from scrapers.office_directory.sources import dump, lines, resume_log

TODAY = dt.date(2026, 12, 20)


def row(host, errors=(), ok=False, date=TODAY):
    return dict(host=host, errors=list(errors), pages=[dict(url='https://' + host + '/')] if ok else [],
                fetched=date.isoformat())


class CollectionTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.file = self.out / 'sites.jsonl'
        quiet = redirect_stdout(StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def test_retries_exclude_refusals_redirects_responses_and_partial_success(self):
        for reason in ['403', '404', '429', 'blocked', 'robots', 'external_redirect', 'SSLError', 'time_limit']:
            with self.subTest(reason=reason):
                records = [row('a.org', ['ReadTimeout']), row('b.org', ['ConnectTimeout']),
                           row('b.org', [reason]), row('c.org', ['ConnectionError'], True),
                           row('d.org', ['ConnectTimeout', reason])]
                self.assertEqual(sites.retry_hosts(records), {'a.org'})
                self.assertEqual(sites.retry_hosts(reversed(records)), {'a.org'})

    def test_an_interrupted_last_line_can_be_retried_but_interior_corruption_fails(self):
        resume_log(self.file)
        base = b'{"ok":true}' + b' ' * 18000
        for suffix in (b'', b'\n', b'\n{"unfinished":', b'\n{"utf":"\xc3'):
            with self.subTest(suffix=suffix):
                self.file.write_bytes(base + suffix)
                resume_log(self.file)
                self.assertEqual(self.file.read_bytes(), base + b'\n')
                self.assertEqual(list(lines(self.file)), [{'ok': True}])
        self.file.write_bytes(b'{"missing":\n' + base + b'\n')
        resume_log(self.file)
        with self.assertRaises(json.JSONDecodeError):
            list(lines(self.file))

    def test_only_missing_hosts_are_retried_once(self):
        self.file.write_text(json.dumps(row('a.org', ['ReadTimeout'])) + '\n')
        for name in sites.CHECKS[1:-1]:
            (self.out / name).touch()
        with (patch.object(sites, 'seeds', return_value=['https://a.org/', 'https://b.org/']),
              patch.object(sites, 'discover', return_value=[]),
              patch.object(sites, 'locator_urls', return_value=[]),
              patch.object(sites, 'visit', return_value=row('a.org', ['ReadTimeout'])) as visit):
            sites.retry_network(self.out, 12)
            sites.retry_network(self.out, 12)
        visit.assert_called_once_with('a.org', ['https://a.org/'], 0)

    def test_failure_in_a_worker_is_not_cached_as_unreachable(self):
        with (patch.object(sites, 'visit', side_effect=RuntimeError('test failure')),
              self.assertRaisesRegex(ValueError, 'interrupted')):
            sites.crawl(self.out, 1, urls=['https://a.org/'])
        self.assertEqual(list(lines(self.file)), [])

    def test_prior_branch_links_are_seeded_without_reusing_the_assessment(self):
        dump(self.out / 'published-sites.json', ['https://a.org/practice/'])
        dump(self.out / 'baseline.json', dict(visible=[]))
        dump(self.out / 'office_census_candidates.json', [])
        dump(self.out / 'job_hunt_verification.json', [])
        (self.out / 'directory').mkdir()
        (self.out / 'directory/reviews.jsonl').touch()
        with patch.object(sites, 'ROOT', self.out):
            self.assertEqual(list(sites.seeds(self.out)), ['https://a.org/practice/'])

    @patch.object(sites, 'now', return_value=TODAY.isoformat())
    def test_missing_changed_or_stale_passes_prevent_publication(self, _now):
        with self.assertRaises(ValueError):
            verify_collection(self.out, TODAY)
        with self.assertRaises(ValueError):
            sites.seal(self.out)
        for name in sites.CHECKS:
            (self.out / name).touch()
        for days in [-46, 1, 0]:
            self.file.write_text(json.dumps(row('a.org', ok=True, date=TODAY + dt.timedelta(days=days))) + '\n')
            sites.seal(self.out)
            if days:
                with self.assertRaises(ValueError):
                    verify_collection(self.out, TODAY)
        verify_collection(self.out, TODAY)
        for name in ['change-checks.jsonl', 'sites-retries.jsonl']:
            path = self.out / name
            path.write_text(json.dumps(row('a.org', ok=True)) + '\n')
            with self.assertRaises(ValueError):
                verify_collection(self.out, TODAY)
            sites.seal(self.out)
            verify_collection(self.out, TODAY)


class ReviewExceptionTests(TestCase):
    def setUp(self):
        self.office = dict(id='office-one', action='include', date='2026-12-20', name='General Care',
                           address='10 N Michigan Ave, Suite 200', zip='60602', city='Chicago',
                           phone='3125550111', website='https://example.org/chicago/',
                           links=['https://example.org/chicago/'], note='Confirmed the current patient page.')
        self.earlier = dict(self.office, shared_booking=True, prior_removal_reviewed=True,
                            independent_neighbors=['office-two'])

    def test_applicable_approvals_survive_a_routine_edit(self):
        item = dict(self.office, address='10 N Michigan Avenue #200', phone='(312) 555-0111',
                    supersedes=decisions.fingerprint(self.earlier))
        [saved] = decisions.proposals([item], [self.earlier], set(), TODAY)
        self.assertTrue(saved['prior_removal_reviewed'])
        self.assertTrue(saved['shared_booking'])
        self.assertEqual(saved['independent_neighbors'], ['office-two'])

    def test_no_approvals_transfer_to_another_contact_or_site(self):
        for change in [dict(address='10 N Michigan Ave, Suite 201'), dict(phone='3125550120'),
                       dict(action='hold')]:
            item = dict(self.office, **change)
            decisions.preserve_review(self.earlier, item)
            self.assertFalse(set(item).intersection({'independent_neighbors', 'shared_booking',
                                                     'prior_removal_reviewed'}))
        item = dict(self.office, website='https://example.org/new/')
        decisions.preserve_review(self.earlier, item)
        self.assertNotIn('shared_booking', item)
        self.assertTrue(item['prior_removal_reviewed'])

    def test_holds_follow_the_contact_but_allow_the_named_surviving_listing(self):
        a = site(self.office)
        number = self.office['phone']
        key = 'ext-' + signature(a.building + a.unit + number)
        ctx = SimpleNamespace(alias_holds={key: 'winner'}, omitted=set(), held_contacts=defaultdict(list), audit=[])
        self.assertTrue(Resolver.withheld(ctx, 'different-id', a, number))
        self.assertFalse(Resolver.withheld(ctx, 'winner', a, number))
        self.assertFalse(Resolver.withheld(ctx, 'new-line', a, '3125550120'))
        self.assertFalse(Resolver.withheld(ctx, 'new-suite',
                                           site(dict(self.office, address='10 N Michigan Ave Ste 300')), number))
