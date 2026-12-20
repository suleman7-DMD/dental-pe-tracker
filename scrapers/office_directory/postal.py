"""USPS mail-only ZIPs need different interpretation from gaps in street coverage."""
from __future__ import annotations

import re
import zipfile
from urllib.parse import urljoin

import openpyxl
import requests
from bs4 import BeautifulSoup

from .sources import UA, digest, dump, load, now

INDEX = 'https://postalpro.usps.com/ZIP_Locale_Detail'
# October 2026 release of the ZIP Locale Detail workbook, checked on Dec 19.
# Do not use the physical city of a sorting office as a ZIP's city. For instance,
# mail for Kenilworth passes through Wilmette. These are individual postal city fixes.
CITIES = {'60122': 'Carol Stream', '60144': 'Kaneville', '60161': 'Melrose Park',
          '60412': 'Chicago Heights', '60454': 'Oak Lawn',
          '60465': 'Palos Hills', '60526': 'La Grange Park'}
FALLBACK = {**{z: 'po_box' for z in ('60017', '60121', '60138', '60144', '60161', '60186',
                                     '60412', '60434', '60454', '60519', '60536', '60537')},
            '60038': 'unique', '60122': 'unique'}
CODES = {'P': 'po_box', 'U': 'unique'}


def extract(path, zips):
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    seen = {}
    try:
        for sheet in workbook:
            for row in sheet.values:
                if len(row) < 5:
                    continue
                z = str(row[3]).strip()
                if z in zips:
                    code = str(row[4] or '').strip()
                    if code not in ('', *CODES) or (z in seen and seen[z] != code):
                        raise ValueError('Ambiguous USPS classification for ' + z)
                    seen[z] = code
    finally:
        workbook.close()
    if set(seen) != set(zips):
        raise ValueError('Incomplete US postal geography')
    return {z: CODES[code] for z, code in sorted(seen.items()) if code}


def collect(out, zips):
    meta = out / 'postal.meta.json'
    if meta.exists() and set(load(meta)['scope']) == set(zips):
        return
    try:
        r = requests.get(INDEX, headers={'User-Agent': UA}, timeout=25)
        r.raise_for_status()
        links = [urljoin(INDEX, a['href']) for a in BeautifulSoup(r.content, 'html.parser').select('a[href]')]
        url = next((u for u in links if re.fullmatch(
            r'https://postalpro\.usps\.com/[\w/-]+/zip_locale_detail\.xlsx', u, re.I)), None)
        if not url:
            raise ValueError('USPS file moved')
        r = requests.get(url, headers={'User-Agent': UA}, timeout=45)
        r.raise_for_status()
        path = out / 'postal.xlsx'
        path.write_bytes(r.content)
        classes = extract(path, zips)
        dump(meta, dict(scope=sorted(zips), source=url, sha256=digest(path), completed=now(),
                        rows=len(zips), classes=classes))
        print(f'USPS ZIP classification: {len(classes)} PO Box or unique ZIPs')
    except (requests.RequestException, ValueError, KeyError, OSError, zipfile.BadZipFile,
            openpyxl.utils.exceptions.InvalidFileException) as exc:
        # This classification only guides review. It cannot exclude a clinic.
        print('ZIP annotations using October 2026 reference:', type(exc).__name__)


def annotations(out):
    path = out / 'postal.meta.json'
    if not path.exists():
        return FALLBACK
    return load(path)['classes']
