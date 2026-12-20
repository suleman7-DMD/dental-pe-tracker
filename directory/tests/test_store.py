"""A verification failure after publication must never replay the write."""
from unittest import TestCase
from unittest.mock import MagicMock, call, patch

from scrapers.office_directory import store


class VerificationTests(TestCase):
    def setUp(self):
        def mock(target, **kwargs):
            p = patch(target, **kwargs)
            self.addCleanup(p.stop)
            return p.start()
        package = 'scrapers.office_directory.'
        self.db = mock(package + 'store.db')
        self.connects = [MagicMock(), MagicMock()]
        self.db.side_effect = self.connects
        self.check = mock(package + 'release.validate')
        self.sleep = mock('time.sleep')
        self.activate = mock(package + 'store.activate')
        mock(package + 'store.env', return_value='test')
        self.http = mock(package + 'store.requests.Session')
        self.data = {'test': 'read only'}
        self.key, self.payload = store.encode(self.data)

    def cursor(self, i, blocked=False):
        cur = self.connects[i].__enter__.return_value
        cur.fetchone.side_effect = [(self.key,), (self.payload,)] + [(True, False)] * 4 + [(1, 2, 3, 4)]

        def execute(query, *args):
            self.assertTrue(query.lower().startswith('select'))
            if blocked and 'practice_locations' in query:
                raise store.psycopg2.errors.LockNotAvailable()
        cur.execute.side_effect = execute
        return cur

    def test_lock_restarts_whole_read_before_public_check(self):
        self.cursor(0, blocked=True)
        self.cursor(1)
        get = self.http.return_value.__enter__.return_value.get
        get.return_value.json.side_effect = [[dict(edition=self.key)], [dict(edition=self.key, payload=self.payload)]]
        self.assertEqual(store.verify(self.data), self.data)
        self.assertEqual(self.db.call_args_list, [call(), call()])
        self.assertEqual(self.check.call_args_list, [call(self.data), call(self.data)])
        self.sleep.assert_called_once_with(1)
        self.activate.assert_not_called()

    def test_second_timeout_fails(self):
        for i in range(2):
            self.cursor(i, blocked=True)
        with self.assertRaises(store.psycopg2.errors.LockNotAvailable):
            store.verify(self.data)
        self.assertEqual(self.db.call_count, 2)
        self.http.assert_not_called()
        self.activate.assert_not_called()

    def test_mismatch_fails_immediately(self):
        self.cursor(0)
        with self.assertRaisesRegex(ValueError, 'differs from build'):
            store.verify({})
        self.db.assert_called_once_with()
        self.http.assert_not_called()

    def test_permission_error_on_retry_fails(self):
        self.cursor(0, blocked=True)
        self.cursor(1).fetchone.side_effect = [(self.key,), (self.payload,), (True, True)]
        with self.assertRaisesRegex(ValueError, 'Incorrect permissions'):
            store.verify()
        self.http.assert_not_called()
        self.activate.assert_not_called()
