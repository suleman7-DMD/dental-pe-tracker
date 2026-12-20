"""Offline importer tests use only fictional addresses and messages."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scrapers.office_directory import briefings


class BriefingsTest(unittest.TestCase):
    def test_render_escapes_data_and_omits_private_office_fields(self):
        edition = dict(asOf='2026-12-20', offices=[
            dict(id='a', name='</script><img src=x>', private='excluded', profile=dict(notes=[], raw='excluded'))])
        data = briefings.snapshot(edition)
        self.assertNotIn('private', data['offices'][0])
        html = briefings.render(data, dict(version=1, reports=[]))
        self.assertNotIn('excluded', html)
        self.assertNotIn('</script><img', html)
        self.assertIn("connect-src 'none'", html)
        self.assertNotIn('__CODE_HASH__', html)
        self.assertIn('sha256-', html)
        self.assertNotIn('script src=', html)
        self.assertNotIn('innerHTML', html)

    def test_does_not_overwrite_or_change_the_edition(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            path = Path(folder)
            entry = json.dumps(dict(asOf='2026-12-20', offices=[]))
            (path / 'edition.json').write_text(entry)
            to = path / 'review.html'
            briefings.write(path, target=to)
            before = to.read_bytes()
            with self.assertRaises(ValueError):
                briefings.write(path, target=to)
            self.assertEqual(before, to.read_bytes())
            self.assertEqual(entry, (path / 'edition.json').read_text())

    @unittest.skipUnless(shutil.which('node'), 'Node is needed for the optional private import tests')
    def test_source_text_is_not_exported_and_js_suite_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'report.md'
            path.write_text('Unrelated personal conversation\n2026-12-20\n1. Your conversations\n'
                            '🟡 Private reply\nHi. Unrelated letter.\n2. Everything that changed\n'
                            '🟠 Test Dental — Exampleton\nAddress: 5 South Example Street\n')
            report = briefings.parse_private(path)
            self.assertEqual(report['reports'][0]['changes'][0]['title'], 'Test Dental')
            self.assertNotIn('Unrelated', str(report))
            self.assertNotIn('Private reply', str(report))
        subprocess.run(['node', '--test', 'index.test.mjs', 'scanner.test.mjs'], cwd=briefings.ADAPTER,
                       capture_output=True, timeout=25, check=True)
