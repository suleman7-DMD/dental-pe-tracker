"""Render a self-contained, private job review. No network requests or writes to the edition."""
import base64
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from .sources import ROOT, load
from .store import encode

ADAPTER = ROOT / 'directory' / 'briefing'
MAX_SCANNER_BYTES = 96_000_000


def parse_private(path: Path):
    """Only pass parsed job sections to the export. Do not save chat text or print source errors."""
    if not shutil.which('node'):
        raise ValueError('Seeding a report from text needs Node. Use briefing without --file to paste locally.')
    if path.stat().st_size > MAX_SCANNER_BYTES:
        raise ValueError('Import one search state or daily report under 96 MB.')
    try:
        result = subprocess.run(
            ['node', '--input-type=module', '-e',
             "import {readFileSync} from 'node:fs';import {parseInput} from './scanner.mjs';"
             "process.stdout.write(JSON.stringify(parseInput(readFileSync(0,'utf8'))))"],
            input=path.read_bytes(), cwd=ADAPTER, capture_output=True, timeout=20, check=True)
        parsed = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ValueError('Unable to read this state or report. Check the download and use Node 20 or newer.') from exc
    if not parsed.get('reports'):
        raise ValueError('No dated employment sections recognized. Include the daily headings.')
    return parsed


def snapshot(edition):
    """Only the public fields needed for a match and its evidence belong in the private review."""
    fields = ('id', 'name', 'phone', 'city', 'address', 'zip', 'website')
    return dict(revision=encode(edition)[0], asOf=edition['asOf'], offices=[
        {**{k: office.get(k) for k in fields}, 'notes': (office.get('profile') or {}).get('notes', [])}
        for office in edition['offices']])


def render(directory, seed):
    layout = (ADAPTER / 'review.html').read_text(encoding='utf-8')
    modules = [(ADAPTER / filename).read_text(encoding='utf-8')
               for filename in ('index.mjs', 'scanner.mjs', 'review.mjs')]
    # The portable file runs on file:// without a module loader or adjacent resources.
    scanner = modules[1].splitlines()
    if not scanner[1].startswith('import { ') or not scanner[1].endswith(" from './index.mjs';"):
        raise ValueError('Check the local search state adapter imports.')
    modules[1] = '\n'.join(scanner[:1]+scanner[2:])
    script = '\n'.join(modules)
    if '</script' in script.lower():
        raise ValueError('Unexpected closing tag in module')
    code_hash = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    # Inert JSON needs escaping even when placed in a non-executable script element.
    payload = json.dumps(dict(directory=directory, seed=seed), ensure_ascii=False, separators=(',', ':'))
    payload = payload.replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')
    return layout.replace('__CODE_HASH__', code_hash).replace('__MODULE__', script).replace('__DATA__', payload)


def write(out, source=None, target=None):
    edition = load(out / 'edition.json')
    directory = snapshot(edition)
    seed = parse_private(source) if source else dict(version=1, reports=[], warnings=[])
    target = target or out / 'briefings' / ('review-' + directory['revision'][:12] + '.html')
    if target.suffix.lower() != '.html':
        raise ValueError('Use an .html file for the private review.')
    html = render(directory, seed)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open('x', encoding='utf-8') as dest:
            dest.write(html)
    except FileExistsError as exc:
        raise ValueError('Review exists. Open it locally, or select a new --draft filename.') from exc
    print('Private job review', target.absolute())
    print(len(directory['offices']), 'office contacts available. No data published.')
