"""Deterministic address and phone keys for evidence linkage. A building isn't an office."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

from scrapers.office_census_address import DIRECTIONALS, SUFFIX_VALUES, parse_physical_address

_PUNCTUATION = str.maketrans({'’': "'", '‘': "'", '–': '-', '—': '-', '‑': '-'})
_NANP = re.compile('[2-9][0-9]{2}[2-9][0-9]{6}')


def phone(value):
    number = str(value or '')
    if not number.isdigit():
        raw = re.split(r'\bext\.?|[x#]', number, maxsplit=1, flags=re.I)[0]
        number = re.sub(r'\D', '', raw)
    if len(number) == 11 and number.startswith('1'):
        number = number[1:]
    if _NANP.fullmatch(number) and len(set(number)) > 2:
        return number
    return ''


def tel(number):
    return f'({number[:3]}) {number[3:6]}-{number[6:]}' if number else None


def compact(value):
    raw = str(value or '')
    if not raw.isascii():
        raw = unicodedata.normalize('NFKD', raw.translate(_PUNCTUATION)).encode('ascii', 'ignore').decode()
    return ' '.join(raw.split())


DIRECTIONS = frozenset(DIRECTIONALS.values())
AMBIGUOUS = {'multiple_units_in_address', 'explicit_suite_differs_from_address'}
GP_TAXONOMY = {'1223G0001X', '122300000X'}
GP_NETWORK = {'General Dentist', 'General Provider'}


@dataclass(frozen=True)
class Site:
    zip: str
    house: str
    street: str
    unit: str = ''
    conflict: bool = False

    @property
    def building(self):
        return f'{self.zip}|{self.house}|{self.street}'

    @property
    def valid(self):
        return bool(self.house and self.street and re.fullmatch(r'6[0-9]{4}', self.zip))

    @property
    def line(self):
        return (self.house + ' ' + self.street.upper()).strip()

    @property
    def display(self):
        street = ' '.join(t.upper() if t in DIRECTIONS | {'il', 'us'} else
                          t if t[:1].isdigit() else t.capitalize() for t in self.street.split())
        street = re.sub(r'\bN Ave$', 'North Ave', street)
        street = re.sub(r'\bN Blvd$', 'North Blvd', street)
        street = re.sub(r'\bS Blvd$', 'South Blvd', street)
        street = re.sub(r'\bBlvd Pl$', 'Boulevard Pl', street)
        street = re.sub(r'\bW St$', 'West St', street)
        street = re.sub(r'\bN Ct$', 'North Ct', street)
        street = re.sub(r'\bNW Hwy$', 'Northwest Hwy', street)
        street = re.sub(r'\bSW Hwy$', 'Southwest Hwy', street)
        street = re.sub(r'\bXing\b', 'Crossing', street)
        street = re.sub(r'\bCtr\b', 'Center', street)
        street = re.sub(r'^Cir (?=Dr\b)', 'Circle ', street)
        street = re.sub(r'\bMc([a-z])', lambda m: 'Mc' + m[1].upper(), street)
        street = street.replace('Lagrange Rd', 'La Grange Rd').replace('Lasalle', 'LaSalle')
        street = street.replace('Arlington Hts', 'Arlington Heights')
        base = f'{self.house} {street}'
        if not self.unit:
            return base
        if self.unit in ('LOWR', 'UPPR'):
            return f'{base}, ' + ('Lower Level' if self.unit == 'LOWR' else 'Upper Level')
        if self.unit.startswith(('FL ', 'BLDG ', 'UNIT ', 'FRNT', 'REAR', 'BSMT')):
            return f'{base}, {self.unit.title()}'
        return f'{base}, Ste {self.unit}'


def unit_text(value):
    """Normalize spelling only. Never collapse ranges or strip leading zeroes."""
    raw = re.sub(r'(?i)\b(?:uppr|upper)\s+level$', 'UPPR', compact(value))
    raw = re.sub(r'(?i)\b(?:lowr|lower)\s+level$', 'LOWR', raw)
    raw = re.sub(r'(?i)(^|(?:suite|ste|unit|#)\.?\s*)(\d+)[ -]([a-z])$', r'\1\2\3', raw)
    return re.sub(r'(?i)(^|(?:suite|ste|unit|#)\.?\s*)([a-z])-(\d+)$', r'\1\2\3', raw)


@lru_cache(maxsize=60000)
def parse(zip_code, address, suite=None):
    raw = unit_text(address)
    raw = re.sub(r"['’]", '', raw)
    raw = re.sub(r'(?i)\s+PO\s+Box\s+\d+\s*$', '', raw) if re.match(r'^\d', raw) else raw
    raw = re.sub(r'(?i)^([0-9]+)\s+(?:so|no)\.?\s+', lambda m: m[1] + (' S ' if 's' in m[0].lower() else ' N '), raw)
    raw = re.sub(r'(?i)\b(ste\.?\s*[\w-]+)\s+(?:Eberle Medical Office Building|Medical Office Building)$', r'\1', raw)
    raw = re.sub(r'(?i)\b(ste|suite|unit)\s+(\w+)\s*&\s*(\w+)$', r'\1 \2-\3', raw)
    raw = re.sub(r'(?i)\b(ste|suite|unit)\s+lower\s+([a-z])$', r'\1 LOWER-\2', raw)
    raw = re.sub(r'\b([0-9]+)\s+(st|th|nd|rd)\b(?=\s+(?:st|ave|street|avenue|pl|place)\b)', r'\1\2', raw, flags=re.I)
    raw = re.sub(r'(?i)\b(su[i1]te|ste|unit|floor|flr|bldg)\.?\s*#\s*', r'\1 ', raw)
    raw = re.sub(r'(?i)\b(?:route|rte|rt)\s*[- ]\s*(\d+)', r'Rte \1', raw)
    raw = re.sub(r'(?i)^(\d{1,2})\s*([nsew])\.?\s*(\d{3,4})(?=\s+(?:[a-z]|\d+(?:st|nd|rd|th)\b))', r'\1\2\3', raw)
    if suite and re.search(r'^(?:IL|Illinois|USA)$', str(suite), re.I):
        suite = None
    explicit = unit_text(suite) if suite else ''
    # A floor stored in the second line remains a floor. "Fl 2" and "Ste 2"
    # are different evidence even when the two lines were split by the issuer.
    if re.fullmatch(r'(?i)(?:fl(?:r)?|floor|bldg|building)\.?\s+\w+|\d+(?:st|nd|rd|th)\s+(?:fl|flr|floor)', explicit):
        raw, explicit = raw + ' ' + explicit, ''
    p = parse_physical_address(raw, explicit or None)
    house = p['house'] or ''
    street = p['street'] or ''
    if str(zip_code)[:5] == '60077' and house == '4905' and street == 'old orchard shopping ctr':
        street = 'old orchard ctr'
    street = re.sub(r'\birving pk\b', 'irving park', street)
    street = re.sub(r'\bla grange\b', 'lagrange', street)
    street = re.sub(r'\bla fox rd\b', 'lafox rd', street)
    street = re.sub(r'\btrans am plz\b', 'transam plz', street)
    street = re.sub(r'\bnaper vl\b', 'naperville', street)
    street = re.sub(r'\bmanheim rd\b', 'mannheim rd', street)
    street = re.sub(r'\bogdan ave\b', 'ogden ave', street)
    street = re.sub(r'\bcermack rd\b', 'cermak rd', street)
    street = re.sub(r'\bwashinton st\b', 'washington st', street)
    street = re.sub(r'\bbelomont ave\b', 'belmont ave', street)
    street = re.sub(r'\bla salle\b', 'lasalle', street)
    street = re.sub(r'\bbrookforest\b', 'brook forest', street)
    street = re.sub(r'\bvillage grn\b', 'village green', street)
    street = re.sub(r'\bdiversy ave\b', 'diversey ave', street)
    street = re.sub(r'\bplainfield[-/]naperville\b', 'plainfield naperville', street)
    street = re.sub(r'\b(?:m\s*l|martin l|(?:doctor |dr )?martin luther) king(?: jr)? dr$', 'martin luther king dr', street)
    if str(zip_code).startswith('606') and street == 's king dr':
        street = 's martin luther king dr'
    if 'po_box' in p['flags']:
        house = ''
    street = re.sub(r'\b(?:illinois|state)\s+(?:rte|hwy)\s+', 'il rte ', street)
    street = re.sub(r'\b(?:il|us)\s+rt\s+', lambda m: m[0].replace('rt ', 'rte '), street)
    unit = p['unit'] or ''
    if 'unit_is_floor' in p['flags']:
        unit = 'FL ' + unit
    if 'unit_is_bldg' in p['flags']:
        unit = 'BLDG ' + unit
    return Site(str(zip_code or '')[:5], house, street, unit, bool(AMBIGUOUS.intersection(p['flags'])))


def site(row):
    return parse(row['zip'], row['address'], row.get('suite'))


ORDINALS = dict(zip('first second third fourth fifth sixth seventh eighth ninth tenth'.split(),
                    '1st 2nd 3rd 4th 5th 6th 7th 8th 9th 10th'.split()))


@lru_cache(maxsize=40000)
def comparison_street(a):
    """Narrow street variants used for matching, without rewriting a practice's public address."""
    text = a.street
    text = re.sub(r'\b(\w+)(?= (?:st|ave|pl)$)', lambda m: ORDINALS.get(m[1], m[1]), text)
    text = re.sub(r'\b([1-9]\d{0,2})(?= (?:st|ave|pl)$)', lambda m: ordinal(int(m[1])), text)
    text = re.sub(r'\b(?:il[- ](?:rte |hwy )?|rte )(?=59$|47$|83$|53$|64$)', 'rte ', text)
    text = re.sub(r'\b(?:us[- ](?:rte |hwy )?|rte )(?=6$|30$|20$)', 'rte ', text)
    text = text.replace('westmore-meyers', 'westmore meyers').replace('des plaines st', 'desplaines st')
    if a.zip == '60067':
        text = re.sub(r'\bfirst bank dr$', '1st bank dr', text)
    if a.zip == '60436':
        text = re.sub(r'\blarkin rd$', 'larkin ave', text)
    if a.zip == '60449':
        text = text.replace('manhattan-monee rd', 'monee manhattan rd')
    if a.zip == '60467' and a.house == '11528' and text == '183rd pl se':
        text = '183rd pl'
    if a.zip == '60126':
        text = re.sub(r'\byork rd$', 'york st', text)
    if a.zip == '60160':
        text = re.sub(r'^(?:n )?(?:19th ave|broadway(?: st| ave)?)$', 'n broadway ave', text)
    if (a.zip, a.house, text) == ('60181', '1', 'transam plz dr'):
        text = 'transam plz'
    if (a.zip, a.house, text) == ('60543', '2484', 'rte 30 bypass'):
        text = 'rte 30'
    if a.zip == '60554':
        text = re.sub(r'\bsugar grove pkwy$', 'rte 47', text)
    return text


def ordinal(n):
    suffix = 'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')
    return str(n) + suffix


def has_prefix(parts):
    # "North Ave" and "South Blvd" are street names, "W North Ave" has a direction.
    return len(parts) > 1 and parts[0] in DIRECTIONS and not (
        len(parts) == 2 and parts[1] in SUFFIX_VALUES)


def same_building(a, b, *, matched_phone=False):
    if not (a.valid and b.valid) or (a.zip, a.house) != (b.zip, b.house):
        return False
    if a.street == b.street:
        return True
    left, right = comparison_street(a).split(), comparison_street(b).split()
    if matched_phone and has_prefix(left) != has_prefix(right):
        if has_prefix(left):
            left = left[1:]
        else:
            right = right[1:]
    if left == right:
        return True
    short, long = sorted((left, right), key=len)
    return len(long) == len(short) + 1 and long[-1] in SUFFIX_VALUES and long[:-1] == short and short[-1] not in SUFFIX_VALUES


def compatible(a, b, *, matched_phone=False):
    if a.conflict or b.conflict or (a.unit and b.unit and a.unit != b.unit):
        return False
    return same_building(a, b, matched_phone=matched_phone)
