"""Build the optional local road network for routing in the Chicagoland app.

Run in a private work directory using an Illinois Geofabrik .osm.pbf export.
The resulting graph is a separate database © OpenStreetMap contributors, ODbL 1.0.
It contains no practice, contact, search, or user data.
"""
from __future__ import annotations

import argparse
import array
import datetime as dt
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import tempfile

import numpy as np
import osmium as osm
from scipy.sparse import csr_matrix, csgraph


# Speeds are conservative planning assumptions in mph, capped by tagged limits.
# Movement delays are added separately at signals, stops and turns.
SPEED = {'motorway': 57, 'trunk': 45, 'primary': 32, 'secondary': 29, 'tertiary': 26,
         'unclassified': 23, 'residential': 19, 'living_street': 9, 'service': 12,
         'motorway_link': 32, 'trunk_link': 28, 'primary_link': 23, 'secondary_link': 21,
         'tertiary_link': 19}
DENY = {'no', 'private', 'customers', 'permit', 'military', 'agricultural', 'forestry', 'delivery',
        'destination', 'emergency', 'school', 'dismount'}
CLOSED = {'bollard', 'block', 'bus_trap', 'sump_buster', 'jersey_barrier', 'lift_gate', 'gate',
          'cycle_barrier', 'chain', 'swing_gate', 'wall', 'debris', 'log', 'fence'}


def access(tags):
    return next((tags[k] for k in ('motorcar', 'motor_vehicle', 'vehicle', 'access') if k in tags), '')


def mph(cls, limit):
    speed = SPEED[cls]
    if limit and (m := re.fullmatch(r'(\d+(?:\.\d+)?)\s*(mph|km/h|kph)?', limit.strip(), re.I)):
        posted = float(m[1]) * (1 if (m[2] or '').lower() == 'mph' else .621371)
        if posted > 0:
            speed = min(speed, posted)
    return speed


def in_box(lat, lon):
    return 41.04 <= lat <= 42.57 and -89.03 <= lon <= -87.41


def road(tags):
    cls = tags.get('highway')
    if cls not in SPEED or access(tags) in DENY or tags.get('area') == 'yes':
        return None
    if cls == 'service' and tags.get('service') in {'driveway', 'parking_aisle', 'drive-through', 'emergency_access', 'alley'}:
        return None
    if tags.get('construction') in {'yes', cls} or tags.get('smoothness') in {'impassable', 'very_horrible'}:
        return None
    default = 'yes' if cls in {'motorway', 'motorway_link'} or tags.get('junction') in {'roundabout', 'circular'} else 'no'
    one = tags.get('oneway:motor_vehicle') or tags.get('oneway', default)
    if one in ('reversible', 'alternating'):
        return None
    toll = 1 if tags.get('toll') == 'yes' or tags.get('toll:motorcar') == 'yes' else 0
    limited = cls in {'motorway', 'trunk'} or cls.endswith('_link')
    flags = toll | (2 if limited else 0) | (4 if cls == 'service' else 0)
    speed = mph(cls, tags.get('maxspeed')) * .44704
    forward = one not in ('-1', 'reverse') and tags.get('motor_vehicle:forward') not in DENY
    reverse = one not in ('yes', '1', 'true') and tags.get('motor_vehicle:backward') not in DENY
    return flags, speed, forward, reverse


def build(src: Path, dest: Path):
    with osm.io.Reader(str(src)) as reader:
        at = reader.header().get('osmosis_replication_timestamp')
    if not at:
        raise ValueError('Missing extract timestamp')
    print('OpenStreetMap data as of', at, flush=True)
    ids, controls, closed = {}, {}, set()
    xs, ys, delays = array.array('i'), array.array('i'), bytearray()
    head, target, ways = array.array('I'), array.array('I'), array.array('Q')
    length, deci, types = array.array('H'), array.array('H'), bytearray()
    turns = []

    def index(n):
        if n.ref not in ids:
            ids[n.ref] = len(xs)
            xs.append(round(n.lon * 1e6))
            ys.append(round(n.lat * 1e6))
            delays.append(controls.get(n.ref, 0))
        return ids[n.ref]

    def edge(u, v, way, d, speed, flags):
        head.append(u)
        target.append(v)
        ways.append(way)
        length.append(max(1, round(d)))
        deci.append(max(1, min(65535, round(d * 10 / speed))))
        types.append(flags)

    with tempfile.TemporaryDirectory(dir=src.parent) as work:
        loc = 'sparse_file_array,' + str(Path(work) / 'nodes.idx')
        stream = osm.FileProcessor(str(src)).with_locations(loc)
        stream = stream.with_filter(osm.filter.KeyFilter('highway', 'barrier', 'restriction', 'restriction:motorcar'))
        for item in stream:
            if item.is_node():
                if not in_box(item.location.lat, item.location.lon):
                    continue
                tags = dict(item.tags)
                if tags.get('barrier') in CLOSED and access(tags) not in {'yes', 'permissive', 'designated'}:
                    closed.add(item.id)
                elif tags.get('highway') == 'traffic_signals':
                    controls[item.id] = 16
                elif tags.get('highway') == 'stop':
                    controls[item.id] = 4
                elif tags.get('highway') == 'give_way':
                    controls[item.id] = 2
                continue
            if item.is_relation():
                kind = item.tags.get('restriction:motorcar') or item.tags.get('restriction', '')
                if not kind.startswith(('no_', 'only_')) or 'motorcar' in item.tags.get('except', ''):
                    continue
                members = list(item.members)
                if len(members) != 3:
                    continue
                rel = {m.role: m.ref for m in members if (m.role == 'via') == (m.type == 'n')}
                if rel.get('via') in ids and rel.get('from') and rel.get('to'):
                    turns.append((ids[rel['via']], rel['from'], rel['to'], kind))
                continue
            if not item.is_way() or len(item.nodes) < 2:
                continue
            props = road(dict(item.tags))
            if not props:
                continue
            flags, speed, forward, reverse = props
            prev = None
            for n in item.nodes:
                if not n.location.valid() or not in_box(n.lat, n.lon) or n.ref in closed:
                    prev = None
                    continue
                u = index(n)
                if prev is not None and prev != u:
                    north = (ys[u] - ys[prev]) * .11113
                    east = (xs[u] - xs[prev]) * .11132 * math.cos(ys[u] * (math.pi / 180e6))
                    d = math.hypot(north, east)
                    if d < 20000:
                        if forward:
                            edge(prev, u, item.id, d, speed, flags)
                        if reverse:
                            edge(u, prev, item.id, d, speed, flags)
                prev = u
    del ids, controls, closed, stream
    vertices, edges = len(xs), len(head)
    print(vertices, 'vertices,', edges, 'directed links,', len(turns), 'turn relations', flush=True)
    if not 150000 < vertices < 6000000 or edges < vertices:
        raise ValueError('Incomplete graph')
    order = np.argsort(head, kind='stable')
    offsets = np.empty(vertices + 1, dtype='<u4')
    offsets[0] = 0
    np.cumsum(np.bincount(head, minlength=vertices), out=offsets[1:])
    dst = np.asarray(target)[order]
    way_ids = np.asarray(ways)[order]
    flags = np.frombuffer(types, dtype='u1')[order]
    can_snap = np.zeros(vertices, dtype='u1')
    usable = (flags & 3) == 0
    # Prefer ordinary two-way-accessible streets to ramps, private lots and expressways.
    starts = np.asarray(head)[order]
    can_snap[starts[usable]] = 1
    inbound = np.zeros_like(can_snap)
    inbound[dst[usable]] = 1
    can_snap &= inbound
    can_snap[starts[flags == 0]] *= 2
    # A nearby but isolated service road otherwise prevents both directions
    # of a commute. Keep endpoints on the largest strongly connected network.
    roads = csr_matrix((np.ones(edges, dtype='u1'), dst, offsets), shape=(vertices, vertices))
    _, components = csgraph.connected_components(roads, connection='strong')
    can_snap[components != np.bincount(components).argmax()] = 0
    del roads, components
    restrict = set()
    vias = {t[0] for t in turns}
    incoming = {via: [] for via in vias}
    for e in np.nonzero(np.isin(dst, list(vias)))[0]:
        incoming[int(dst[e])].append(int(e))
    for via, src_way, dst_way, kind in turns:
        for before in incoming[via]:
            if way_ids[before] != src_way:
                continue
            for after in range(int(offsets[via]), int(offsets[via+1])):
                same = way_ids[after] == dst_way
                if kind == 'no_u_turn' and dst[after] != starts[before]:
                    continue
                if (kind.startswith('no_') and same) or (kind.startswith('only_') and not same):
                    restrict.add((before, after))
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix('.partial')
    with tmp.open('wb') as raw, gzip.GzipFile(filename='', fileobj=raw, mode='wb', compresslevel=6, mtime=0) as f:
        f.write(struct.pack('<8s4I', b'CHIROAD1', vertices, edges, len(restrict),
                            int(dt.datetime.fromisoformat(at.replace('Z', '+00:00')).timestamp())))
        # Keep the wider arrays first to preserve little-endian typed-array alignment.
        for items, dtype in [(xs, '<i4'), (ys, '<i4'), (offsets, '<u4'), (dst, '<u4'),
                             (sorted(restrict), '<u4'), (np.asarray(length)[order], '<u2'),
                             (np.asarray(deci)[order], '<u2')]:
            f.write(np.asarray(items, dtype=dtype).tobytes())
        f.write(delays)
        f.write(can_snap.tobytes())
        f.write(flags.tobytes())
    tmp.replace(dest)
    meta = dict(source='https://download.geofabrik.de/north-america/us/illinois.html', dataAsOf=at,
                license='© OpenStreetMap contributors, ODbL 1.0 https://www.openstreetmap.org/copyright',
                vertices=vertices, directedEdges=edges, restrictedTurns=len(restrict),
                sha256=hashlib.sha256(dest.read_bytes()).hexdigest())
    dest.with_suffix('.json').write_text(json.dumps(meta, indent=2, ensure_ascii=False) + '\n')
    print(meta, dest.stat().st_size, 'bytes')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source', type=Path)
    cli.add_argument('destination', type=Path)
    args = cli.parse_args()
    build(args.source, args.destination)
