"""A published score remains attached to one draw, even after a corrected release."""
import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scrapers.office_directory import audit
from scrapers.office_directory.sources import dump, emit


class AuditTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Path(tmp.name)
        # A nearby ZIP must never enter the primary scoring denominator.
        office = dict(address='10 Main St', name='Example', city='Chicago', phone='3125550100', website=None)
        self.bundle = dict(asOf='2025-01-01', market={'total': 3},
                           zips=[dict(zip='60601'), dict(zip='60043', nearby=True)],
                           offices=[dict(office, id=str(i), zip='60601' if i < 3 else '60043') for i in range(4)])
        key, self.sample = audit.draw(self.bundle, 3)
        self.folder = self.run / 'audits' / key
        self.folder.mkdir(parents=True)
        self.manifest = dict(edition=key, method=audit.KEY, population=3, asOf=self.bundle['asOf'],
                             sample=[x['id'] for x in self.sample], rubric=audit.RUBRIC)
        self.votes = [dict.fromkeys(audit.FIELDS, 'yes') | dict(
            id=o['id'], date='2025-01-02', evidence='practice', note='Current listing',
            links=['https://example.org/dental']) for o in self.sample]
        self.votes[1]['address'] = 'no'
        self.votes[2].update(evidence='insufficient', links=[], general='unknown')
        dump(self.run / 'run.json', {'edition': key})
        dump(self.run / 'edition.json', self.bundle)
        dump(self.folder / 'edition.json', self.bundle)
        dump(self.folder / 'manifest.json', self.manifest)
        for name, rows in [('sample', self.sample), ('decisions', self.votes)]:
            with (self.folder / (name + '.jsonl')).open('w') as f:
                for row in rows:
                    emit(f, row)

    def test_nearby_excluded_and_every_unknown_counts(self):
        with redirect_stdout(StringIO()):
            report = audit.grade(self.run)
            self.assertEqual(report, audit.grade(self.folder))
        self.assertEqual(set(self.manifest['sample']), {'0', '1', '2'})
        self.assertEqual(report['allFields'], audit.rate(1, 3))
        self.assertEqual((report['discrepancies'], report['inconclusive']), (1, 1))

    def test_reject_missing_repeated_and_outside_votes(self):
        for votes in [self.votes[:2], self.votes + [self.votes[0]], [self.votes[0] | {'id': '3'}]]:
            with self.assertRaises(ValueError):
                audit.score(self.manifest, votes)

    def test_records_require_distinct_domains(self):
        self.votes[0].update(evidence='records', links=['https://example.org/a', 'https://www.example.org/b'])
        with self.assertRaisesRegex(ValueError, 'distinct sources'):
            audit.score(self.manifest, self.votes)

    def test_current_run_never_defaults_to_an_older_audit(self):
        self.bundle['offices'][0]['address'] = '15 Main St'
        dump(self.run / 'edition.json', self.bundle)
        with self.assertRaisesRegex(ValueError, 'Run manifest'):
            audit.grade(self.run)
        dump(self.run / 'run.json', {'edition': audit.draw(self.bundle, 3)[0]})
        with self.assertRaisesRegex(ValueError, 'No complete audit'):
            audit.grade(self.run)
        with redirect_stdout(StringIO()):
            self.assertEqual(audit.grade(self.folder)['audited'], 3)

    def test_detect_changed_sample_contacts_even_if_order_unchanged(self):
        path = self.folder / 'sample.jsonl'
        rows = list(map(json.loads, path.read_text().splitlines()))
        rows[0]['address'] = '42 Another Street'
        path.write_text(''.join(json.dumps(r) + '\n' for r in rows))
        with self.assertRaisesRegex(ValueError, 'no longer matches'):
            audit.grade(self.run)
