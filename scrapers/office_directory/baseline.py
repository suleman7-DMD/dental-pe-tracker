"""Reconstruct the legacy building view from one consistent read-only database snapshot."""
from __future__ import annotations

import re

GP = ('solo_established', 'solo_new', 'solo_inactive', 'solo_high_volume',
      'family_practice', 'small_group', 'large_group', 'dso_regional', 'dso_national')
SUFFIX = re.compile(r'(?:,?\s*(?:#|\b(?:suite|ste|unit)\b)\s*[a-z0-9-]+)\s*$', re.I)


def corrected(record, c):
    """Match the legacy validator overlay. Keep legal names separate from trading names."""
    row = dict(record, web_check=c)
    if not c or c['effect'] != 'open_corrected':
        return row
    fields = {k: v.strip() for k, v in (c['observed'] or {}).items() if isinstance(v, str) and v.strip()}
    for key in ('phone', 'address', 'website', 'zip'):
        if key in fields:
            row[key] = fields[key]
    if 'name' in fields:
        row['doing_business_as'] = fields['name']
    if 'suite' in fields:
        row['address'] = SUFFIX.sub('', row['address'] or '').strip() + ', Ste ' + fields['suite']
    return row


def read(c, zips):
    # Include no source narratives or personal contact fields in the public edition.
    # JSON conversion keeps Postgres dates and JSON fields compatible with the older API.
    c.execute("""select to_jsonb(w) from (
                select location_id, zip, effect, decision, reason, duplicate_of,
                gp_scope, observed, as_seen, signals, ties_by, evidence, note, checked_at
                from public.directory_web_checks) as w""")
    checks = {r['location_id']: r for r, in c}
    c.execute("""select location_id, normalized_address as address, zip, city, state, practice_name,
                     doing_business_as, phone, website
                 from public.practice_locations
                 where state = 'IL' and zip = any(%s) and is_likely_residential is not true
                 and entity_classification = any(%s)
                 order by practice_name nulls last, location_id""", (sorted(zips), list(GP)))
    fields = [f.name for f in c.description]
    result = dict(zips=[dict(zip=z, city=city or '') for z, city in sorted(zips.items())],
                  visible=[], removed=[])
    for record in c:
        row = dict(zip(fields, record))
        check = checks.get(row['location_id'])
        k = 'removed' if check and check['effect'] == 'removed' else 'visible'
        result[k].append(corrected(row, check))
    return result
