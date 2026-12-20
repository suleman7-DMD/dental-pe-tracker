"""Read previous research, validate an immutable edition, and atomically switch the public pointer."""
from __future__ import annotations

import base64
import contextlib
import gzip
import hashlib
import json
import os
from pathlib import Path

import psycopg2
from psycopg2.extras import Json
import requests

from . import baseline as legacy
from .sources import ROOT, NEARBY, collection_scope, dump, load

SCHEMA = ROOT / 'directory/schema.sql'


def env(name):
    value = os.getenv(name)
    if not value and (ROOT / '.env').exists():
        from dotenv import dotenv_values
        value = dotenv_values(ROOT / '.env').get(name)
    if not value:
        raise ValueError('Missing ' + name)
    return value


@contextlib.contextmanager
def db(readonly=True):
    with contextlib.closing(psycopg2.connect(env('SUPABASE_POOLER_URL'), sslmode='require', connect_timeout=20)) as conn:
        conn.set_session(readonly=readonly, isolation_level='REPEATABLE READ' if readonly else 'READ COMMITTED')
        with conn, conn.cursor() as cur:
            cur.execute("set local statement_timeout = '50s'")
            cur.execute("set local lock_timeout = '5s'")
            yield cur


def source_version(c):
    c.execute('select count(*), max(recorded_at) from public.directory_web_checks')
    count, last = c.fetchone()
    return dict(count=count, last=last.isoformat() if last else None)


def previous(out):
    """Snapshot current website decisions and the previous suite pilot. Fail closed on inconsistent reads."""
    with db() as c:
        start = source_version(c)
        c.execute("select zip_code, city from public.watched_zips where state='IL' order by zip_code")
        zips = dict(c.fetchall())
        c.execute("""select candidate_id, zip, city, origin, location_id, name, address, suite, phone,
                        website, queue_state, source_refs, decision from public.office_census_candidates
                        order by candidate_id""")
        fields = [f.name for f in c.description]
        candidates = [dict(zip(fields, row)) for row in c]
        c.execute('select location_id, website_status, website_url from public.job_hunt_verification order by location_id')
        checks = [dict(location_id=i, website_status=s, website_url=u) for i, s, u in c]
        baseline = legacy.read(c, zips)
    if baseline.get('edition') or {z['zip'] for z in baseline['zips']} != set(zips):
        raise ValueError('Expected the original IL projection and watched ZIPs')
    keys = baseline['visible'] + baseline['removed']
    if len({x['location_id'] for x in keys}) != len(keys) or any(x['state'] != 'IL' for x in keys):
        raise ValueError('Duplicate or out-of-state source IDs')
    with db() as c:
        if source_version(c) != start or sum(bool(x.get('web_check')) for x in keys) != start['count']:
            raise ValueError('Prior checks changed or incomplete. Refresh sources again.')
    zips = collection_scope(zips)
    scope_path = out / 'zips.json'
    if scope_path.exists() and set(load(scope_path)) != set(zips):
        raise ValueError('Cached ZIPs differ. Use a new run folder to refresh all sources together.')
    for name, data in [('zips', zips), ('baseline', baseline), ('checks', start),
                       ('office_census_candidates', candidates), ('job_hunt_verification', checks)]:
        dump(out / f'{name}.json', data)
    print(f'{len(zips) - len(NEARBY)} watched + {len(NEARBY)} nearby ZIPs, '
          f'{len(keys)} source location rows, {start["count"]} previous web checks')
    return zips


def encode(bundle):
    data = json.dumps(bundle, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    key = hashlib.sha256(data).hexdigest()
    return key, base64.b64encode(gzip.compress(data, compresslevel=8, mtime=0)).decode('ascii')


def decode(key, packed):
    data = gzip.decompress(base64.b64decode(packed, validate=True))
    if hashlib.sha256(data).hexdigest() != key:
        raise ValueError('Edition checksum mismatch')
    return json.loads(data)


def _current(c):
    c.execute('select edition from public.office_directory_current where singleton')
    row = c.fetchone()
    return row[0] if row else None


def activate(c, key):
    c.execute("""insert into public.office_directory_current (singleton, edition, published_at)
                 values (true, %s, now()) on conflict (singleton) do update
                 set edition = excluded.edition, published_at = excluded.published_at""", (key,))


def read_active():
    with db() as c:
        c.execute("select to_regclass('public.office_directory_current')")
        if not c.fetchone()[0]:
            return None, None
        key = _current(c)
        if not key:
            return None, None
        c.execute('select payload from public.office_directory_editions where edition=%s', (key,))
        return decode(key, c.fetchone()[0]), key


def publish(bundle, rollback=None, expected=None):
    """Explicitly gated by CLI. New tables only. Previous editions remain available for rollback."""
    from .release import validate

    from .readback import check_note_links

    if rollback is None:
        validate(bundle, publish=True)
        check_note_links(bundle)  # outside the advisory lock
        key, packed = encode(bundle)
    else:
        key = rollback
    with db(readonly=False) as c:
        c.execute("select pg_advisory_xact_lock(hashtext('chicagoland-office-directory'))")
        c.execute(SCHEMA.read_text())
        previous_key = _current(c)
        if expected is not None and expected != (previous_key or ''):
            raise ValueError('Another edition was published during comparison. Rebuild the preview.')

        if rollback is None:
            c.execute("select pg_advisory_xact_lock(hashtext('directory_web_checks'))")
            c.execute("select zip_code from public.watched_zips where state='IL'")
            if {r[0] for r in c} != {r['zip'] for r in bundle['zips'] if not r.get('nearby')}:
                raise ValueError('Watched ZIPs have changed. Refresh sources.')
            if source_version(c) != bundle['checks']:
                raise ValueError('New source checks since build. Refresh and rebuild before publication.')
            c.execute("""insert into public.office_directory_editions (edition, as_of, summary, payload)
                         values (%s, %s, %s, %s) on conflict (edition) do nothing""",
                      (key, bundle['asOf'], Json(bundle['summary']), packed))
        c.execute('select payload from public.office_directory_editions where edition=%s', (key,))
        row = c.fetchone()
        if row is None:
            raise ValueError('Unknown edition')
        stored = decode(key, row[0])
        validate(stored)
        if rollback is not None:
            check_note_links(stored)
        if rollback is None and stored != bundle:
            raise ValueError('Failed transaction read-back')
        if previous_key != key:
            activate(c, key)
        c.execute("notify pgrst, 'reload schema'")
    print(f'Activated {key}. Previous {previous_key or "none"}.')
    return key


def _verified_snapshot(bundle):
    """Read all private checks in the same read-only transaction."""
    from .release import validate

    with db() as c:
        key = _current(c)
        c.execute('select payload from public.office_directory_editions where edition=%s', (key,))
        stored = decode(key, c.fetchone()[0])
        validate(stored)
        if bundle is not None and stored != bundle:
            raise ValueError('Live directory differs from build')
        for table in ('office_directory_editions', 'office_directory_current'):
            for role in ('anon', 'authenticated'):
                c.execute("""select has_table_privilege(%s,%s,'SELECT'),
                            has_table_privilege(%s,%s,'INSERT,UPDATE,DELETE,TRUNCATE')""",
                          (role, 'public.' + table, role, 'public.' + table))
                if c.fetchone() != (True, False):
                    raise ValueError(f'Incorrect permissions for {role} on {table}')
        c.execute("""select count(*) filter (where ownership_tier is not null),
                            count(*) filter (where entity_classification in ('dso_regional','dso_national')),
                            (select sum(total_gp_locations) from public.zip_scores),
                            (select count(*) from public.practices where ownership_tier is not null)
                     from public.practice_locations""")
        print('Legacy counts (census, detector floor, both markets, NPI mirror)', c.fetchone())
    return key, stored


def verify(bundle=None):
    """Compare persisted bytes, public reads, write privileges, and the underlying tracked counts."""
    import time

    try:
        key, stored = _verified_snapshot(bundle)
    except psycopg2.errors.LockNotAvailable:
        # DDL can briefly block legacy counts. Discard the failed transaction.
        print('Verification read blocked by a lock. Retrying read once.')
        time.sleep(1)
        key, stored = _verified_snapshot(bundle)
    anon = env('NEXT_PUBLIC_SUPABASE_ANON_KEY')
    url = env('NEXT_PUBLIC_SUPABASE_URL').rstrip('/') + '/rest/v1/'
    with requests.Session() as s:
        s.headers['apikey'] = anon
        for i in range(5):
            r = s.get(url + 'office_directory_current?select=edition', timeout=25)
            if r.ok and r.json() == [{'edition': key}]:
                break
            time.sleep(1 + i)
        else:
            raise ValueError('Public edition pointer mismatch')
        r = s.get(url + 'office_directory_editions?select=edition,payload', timeout=45)
        r.raise_for_status()
        public = r.json()
        if len(public) != 1 or public[0]['edition'] != key or decode(key, public[0]['payload']) != stored:
            raise ValueError('Public payload or visibility mismatch')
    print(f'Public and private reads match {key} exactly. Client roles read-only.')
    return stored
