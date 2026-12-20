"""Resumable, low-volume first-party contact checks. Requires no LLM, search API or sign-in."""
from __future__ import annotations

import concurrent.futures as cf
import ipaddress
import json
import re
import socket
import time
from collections import defaultdict
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

from .sources import ROOT, UA, digest, dump, emit, lines, load, now, resume_log

PHONE = re.compile(r'(?<!\d)(?:\+?1[ .-]?)?\(?([2-9]\d\d)\)?[ .-]*([2-9]\d\d)[ .-]*(\d{4})(?!\d)')
BLOCK = re.compile(r'(?:^|\.)(?:google(?:apis)?|maps|bing|facebook|youtube|twitter|x|instagram|linkedin|yelp|'
                   r'healthgrades|zocdoc|dentalplans|webmd|opencare|yellowpages|zoominfo|mapquest|'
                   r'betterdoctor|wellness|sharecare|doximity|npiprofile|npidb|npino|dentalinsider|'
                   r'vitals|ratemds|bbb|wikipedia|sec|wordpress|groupon|carecredit|birdeye|chamberofcommerce|'
                   r'godaddy|sedo|realtor|zillow|loopnet|usnews|doximity|bloomberg|apple|goo|wa)\.(?:com|gov|org|io|me|gl|co)$'
                   r'|(?:^|\.)(?:hub\.biz|placeweb\.site|edan\.io|business\.site|maps\.me)$|\.il\.us$|\.gov$')
CONTACT = re.compile(r'contact|locations?|office[-_/ ](?:hours|info)|directions|visit-us|find-us|'
                     r'our[-_/ ]offices?|ubicaciones|sucursales|donde-estamos|how-to-find-us', re.I)
BAD = re.compile(r'\b(?:domain (?:name )?(?:is )?for sale|buy this domain|domain (?:is )?parked|casino|'
                 r'viagra|gambling|sports betting|access denied|verify you are human|just a moment\.\.\.|'
                 r'site suspended|account has been suspended|website is no longer available)\b', re.I)
WATCH_AD = re.compile(r'\b(?:replica[s]?[ /_-]+(?:watch(?:es)?|rolex|panerai|bentley|cartier|patek|hublot)'
                      r'|(?:rolex|panerai|watch(?:es)?)[ /_-]+replicas?)\b', re.I)
DRUG_AD = re.compile(r'\b(?:(?:buy|order|cheap|discount|generic)[ /_+-]+'
                     r'(?:viagra|cialis|kamagra|tadalafil|sildenafil)|'
                     r'(?:viagra|cialis|kamagra|tadalafil|sildenafil)[ /_+-]+'
                     r'(?:online|cheap|for[ -]sale|without[ -]prescription))\b', re.I)
DRUG_TERMS = re.compile(r'\b(?:viagra|cialis|kamagra|tadalafil|sildenafil)\b', re.I)
# Previously collected summaries omit most page text. Keep manually reviewed
# paths out of old caches and off the site until a clean recheck is recorded.
WITHHELD = frozenset((host, path.rstrip('/').casefold())
                     for entry in load(ROOT / 'directory/withheld-pages.json')
                     for host, paths in entry['pages'].items() for path in paths)


def withheld(url):
    if not url:
        return False
    parsed = urlsplit(url)
    host = (parsed.hostname or '').removeprefix('www.')
    return (host, '*') in WITHHELD or (host, parsed.path.rstrip('/').casefold()) in WITHHELD


DENTAL = re.compile(r'\b(?:dent(?:al|ist|ists|istry)|dds|dmd|oral health|teeth|tooth)\b', re.I)
GP = re.compile(r'\b(?:general (?:dentistry|dentist|dental)|family (?:dentistry|dentist|dental)|'
                r'(?:teeth|dental|routine|preventive) cleanings?|(?:routine|dental) exams?|'
                r'(?:composite|dental|tooth[- ]colored) fillings?|prevent(?:at)?ive dentistry)\b', re.I)
CHANGE = re.compile(r'\b(?:permanently closed|office has closed|moved to|relocat(?:ing|ed) to|'
                    r"we(?:['’]ve| have)? (?:recently |just )?(?:moved|relocated)(?: locations?\b|(?=\s*[.!:,]))|"
                    r'practice is closed|office is now closed|no longer seeing patients)\b', re.I)
SHUT = re.compile(r'\b(?:permanently closed|closed permanently|(?:office|practice|location|clinic) '
                  r'(?:is|has) (?:now |permanently )?closed|no longer seeing patients)\b', re.I)
CANCEL_ALL = re.compile(r'\ball (?:scheduled |future |dental )?(?:cleanings?[ \w&,-]{0,40})?'
                        r'appointments?\b[^.!?]{0,50}\b(?:cancelled|canceled)\b', re.I)
ZIP = re.compile(r'\b6[0-2]\d{3}\b')
MAX_BYTES = 2_000_000
TRANSIENT = {'ReadTimeout', 'ConnectTimeout', 'ConnectionError', 'ChunkedEncodingError', 'Timeout'}
CHECKS = ('sites.jsonl', 'sites-more.jsonl', 'sites-locations.jsonl', 'sites-retries.jsonl')


PERMIT_PREFIX = 'https://data.cityofchicago.org/resource/ydr8-5enu.json?permit_='
PERMIT_FIELDS = '&$select=permit_,issue_date,street_number,street_direction,street_name,work_description'
RIVER_FOREST_LICENSES = 'https://riverforest.onlama.com/Dashboard.aspx?report=activeBusLic'


def permit_url(number):
    """Only the project description, date and address. Exclude the contractors' contact fields."""
    if not re.fullmatch(r'[0-9]{9}|B[0-9]{9}', number):
        raise ValueError('Expected an individual Chicago building permit number')
    return PERMIT_PREFIX + number + PERMIT_FIELDS


def public_url(url):
    """Evidence links are displayed only. They may cite a regulator or provider directory."""
    if not isinstance(url, str) or not url.startswith('https://') or len(url) > 512:
        return False
    if re.search(r'[\s\\\x00-\x1f\x7f<>"\x60]', url):
        return False
    try:
        p = urlsplit(url)
        host = p.hostname or ''
        if host != p.netloc or len(host) > 253 or not re.fullmatch(
                r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,18}', host):
            return False
        if host.endswith(('.internal', '.test', '.local', '.onion', '.example', '.invalid', '.localhost')):
            return False
        # Only allow public identifiers in queries and page anchors for PDFs.
        if url.startswith(PERMIT_PREFIX):
            return url == permit_url(url[len(PERMIT_PREFIX):].split('&')[0])
        if host == 'riverforest.onlama.com' and p.path == '/Dashboard.aspx':
            return url == RIVER_FOREST_LICENSES
        if host == 'www.indeed.com' and p.path.startswith('/viewjob'):
            return bool(re.fullmatch(r'https://www\.indeed\.com/viewjob\?jk=[a-f0-9]{16}', url))
        if p.query and p.query != 'lang=en-US' and not (host == 'public.iema.state.il.us'
                                                        and re.fullmatch('facilityId=[0-9]{7}', p.query)):
            return False
        return not p.fragment or bool(re.fullmatch(r'(?:page=\d+|[a-zA-Z0-9_-]{1,72})', p.fragment))
    except ValueError:
        return False


def normalize(url):
    if not isinstance(url, str) or not url.strip():
        return None
    url = url.strip()
    if not re.match(r'^https?://', url, re.I):
        if re.match(r'^[a-z]+:', url, re.I):
            return None
        url = 'https://' + url.lstrip('/')
    try:
        p = urlsplit(url)
        host = (p.hostname or '').strip('.').lower()
        if (p.username or p.password or p.port or len(host) > 253 or BLOCK.search(host) or
                not re.fullmatch(r'(?:[a-z0-9-]+\.)+[a-z]{2,18}', host) or
                any(c in url for c in '\r\n\t\\') or len(p.path) > 300):
            return None
        # Strip tracking, search queries and fragments. Always verify TLS.
        url = urlunsplit(('https', host, p.path or '/', '', ''))
        return url if public_url(url) else None
    except ValueError:
        return None


def domain(url):
    return urlsplit(url).hostname.removeprefix('www.')


def is_public(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return bool(addresses) and all(ipaddress.ip_address(a[-1][0]).is_global for a in addresses)


def seeds(out):
    latest = {r['id']: r for r in lines(ROOT / 'directory/reviews.jsonl')}
    for r in latest.values():
        if r.get('action') == 'include' and r.get('website'):
            yield r['website']
    # A branch URL found through a locator may not be in the next commercial
    # import. Revisit the link, without reusing a previous grade or contact.
    if (out / 'published-sites.json').is_file():
        yield from load(out / 'published-sites.json')
    data = load(out / 'baseline.json')
    for r in data['visible']:
        wc = r.get('web_check') or {}
        for e in wc.get('evidence') or []:
            if e.get('kind') in {'first_party_site', 'dso_locator'}:
                yield e.get('url')
        if 'website_wrong_business' not in (wc.get('signals') or []):
            yield r.get('website')
    for r in load(out / 'office_census_candidates.json'):
        if r['queue_state'] != 'RESOLVED_EXCLUDED':
            yield r.get('website')
            for item in r.get('source_refs', {}).get('records', []):
                yield item.get('website')
    for r in load(out / 'job_hunt_verification.json'):
        if r['website_status'] == 'live':
            yield r.get('website_url')
    if (out / 'axle.jsonl').exists():
        for r in lines(out / 'axle.jsonl'):
            yield r.get('website')


CASES = re.compile(r'\b(?:medicalclinic|localbusiness|medicalorganization|dentist|dentalclinic|organization|physician)\b', re.I)
BRANCH = re.compile(r'/(?:locations?|offices?|dentist-near-me|dentist|clinics?|dental-offices|our-locations|'
                    r'dental-office|ubicaciones|sucursales|dental-locations|our-offices)/[^/?]+|'
                    r'/dentist-[\w-]+|/(?:[\w-]+)-(?:office|location|il-dentist)/?$', re.I)
OTHER_STATES = re.compile(r'/(?:locations?|offices?|dentist|clinics?)/(?:in|wi|ia|mi|oh|mn|tx|fl|ca|ny|az|pa|nj|co|'
                          r'kentucky|indiana|wisconsin|iowa|michigan|minnesota|ohio)/', re.I)


def business_cards(data, url):
    """Read the published JSON-LD, tying the address and phone to the same organization object."""
    for o in data:
        if not isinstance(o, dict) or not CASES.search(str(o.get('@type', ''))):
            continue
        addr = o.get('address')
        if not isinstance(addr, dict) or str(addr.get('addressRegion', 'IL')).strip().upper() not in ('IL', 'ILLINOIS'):
            continue
        city, raw = str(addr.get('addressLocality') or '').strip(), str(addr.get('streetAddress') or '').strip()
        code = str(addr.get('postalCode') or '')[:5]
        tels = {''.join(m) for m in PHONE.findall(str(o.get('telephone') or ''))}
        if not city or not raw or not ZIP.fullmatch(code) or len(tels) != 1:
            continue
        card = dict(address=raw[:150], zip=code, city=city[:50], phone=tels.pop(),
                    name=str(o.get('name') or '')[:130], url=url)
        geo = o.get('geo')
        if isinstance(geo, dict):
            try:
                y, x = float(geo['latitude']), float(geo['longitude'])
                if 41.0 < y < 42.6 and -88.9 < x < -87.4:
                    card.update(lat=round(y, 6), lon=round(x, 6))
            except (KeyError, TypeError, ValueError):
                pass
        yield card


def summarize(html, url, *, extract=None):
    soup = BeautifulSoup(html, 'lxml')
    title = soup.title.get_text(' ', strip=True)[:220] if soup.title else ''
    data = []
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            obj = json.loads(node.string or '')
        except (ValueError, RecursionError):
            continue
        for o in obj if isinstance(obj, list) else [obj]:
            if isinstance(o, dict):
                data.append(o)
                graph = o.get('@graph')
                if isinstance(graph, list):
                    data.extend(graph)
                elif isinstance(graph, dict):
                    data.append(graph)
    links = []
    phones = []
    unrelated = False
    for a in soup.select('a[href]'):
        link = a.get('href', '')
        if WATCH_AD.search(link) or DRUG_AD.search(link):
            unrelated = True
        if link.lower().startswith('tel:'):
            phones.append(link[4:])
        if CONTACT.search(link + ' ' + a.get_text(' ', strip=True)) or BRANCH.search(link):
            try:
                loc = normalize(urljoin(url, link))
            except ValueError:
                continue  # Malformed external link. The rest of the page can still be useful.
            if loc and domain(loc) == domain(url) and loc != url and loc not in links:
                links.append(loc)
    for node in soup.select('script,style,noscript,svg,iframe'):
        node.decompose()
    # Keep patient-facing text separate. Some group templates put an old branch
    # address or a different office's phone in the structured metadata.
    text = ' '.join(soup.get_text(' ', strip=True).split())
    matches = sorted(set(''.join(m) for m in PHONE.findall(text + ' ' + ' '.join(phones))))
    changes = [text[max(0, m.start()-100):m.end()+150] for m in CHANGE.finditer(text)]
    # Keep a boolean for appointment cancellations. A retirement letter can contain
    # personal details, none of which belong in a directory or a public review.
    stopped = bool(CANCEL_ALL.search(text) and re.search(r'\b(?:retirement|retiring)\b', text, re.I))
    if stopped:
        changes.append('Retirement and cancellation of all appointments')
    for m in SHUT.finditer(text):
        if not CHANGE.fullmatch(m[0]):
            changes.append(text[max(0, m.start()-90):m.end()+100])
    result = dict(url=url, title=title, cards=list(business_cards(data, url))[:40], visible_only=True,
                  visits_ended=stopped,
                  dental=bool(DENTAL.search(text)), changes=changes[:5], gp=sorted(
                  {m.group().lower() for m in GP.finditer(text)})[:8], change=bool(changes),
                  blocked=bool(unrelated or WATCH_AD.search(text) or DRUG_AD.search(text)
                               or len(set(DRUG_TERMS.findall(text.lower()))) >= 3
                               or BAD.search(title + ' ' + text[:1600])),
                  phones=matches[:50],
                  zips=sorted(set(ZIP.findall(text)))[:90])
    # Bounded contact fragments for local matching, never sent to the app.
    spans = sorted([m.span() for m in ZIP.finditer(text)] + [m.span() for m in PHONE.finditer(text)])
    pieces = []
    for start, end in spans[:110]:
        start = max(0, start - 155)
        # A clipped house number (e.g. 1770 → 770) would create a phantom branch.
        while start > 0 and not text[start - 1].isspace() and start < end:
            start += 1
        end += 105
        if pieces and pieces[-1][1] >= start:
            pieces[-1][1] = end
        else:
            pieces.append([start, end])
    result['contact'] = ' | '.join(text[i:j] for i, j in pieces)[:12000]
    if extract and result['dental'] and not result['blocked']:
        links = extract(soup, result)
    return result, links


def visit(host, urls, branch_limit=0, *, extract=None):
    """One worker per domain. Honor robots rules and redirects, including www aliases."""
    rec = dict(host=host, fetched=now(), pages=[], errors=[])
    queue = list(urls)
    known = set()
    rules = {}
    start = time.monotonic()
    last = 0

    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml,text/plain'})

        def get(url, robots=False):
            nonlocal last
            for _ in range(5):
                url = normalize(url)
                if url and domain(url) != host:
                    # The target could be a new brand, a scheduler, or a domain reseller.
                    # Only keep the host as a private review hint. Never visit it here.
                    targets = rec.setdefault('redirectHosts', [])
                    if domain(url) not in targets:
                        targets.append(domain(url))
                if not url or domain(url) != host:
                    raise ValueError('external_redirect')
                server = urlsplit(url).hostname
                if not is_public(server):
                    raise ValueError('non_public')
                if not robots and server not in rules:
                    parser = RobotFileParser()
                    try:
                        _, content = get('https://' + server + '/robots.txt', robots=True)
                        parser.parse(content.decode('utf-8', 'replace').splitlines())
                    except requests.HTTPError as exc:
                        if exc.response.status_code not in (404, 410):
                            raise
                        parser.parse([])
                    rules[server] = parser
                delay = .65
                if not robots:
                    if not rules[server].can_fetch(UA, url):
                        raise ValueError('robots')
                    delay = max(delay, rules[server].crawl_delay(UA) or 0)
                if delay > 15 or time.monotonic() - start > (120 if branch_limit else 65):
                    raise ValueError('time_limit')
                time.sleep(max(0, last + delay - time.monotonic()))
                last = time.monotonic()
                with session.get(url, timeout=(5, 8), stream=True, allow_redirects=False) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers['Location'])
                        continue
                    r.raise_for_status()
                    if not robots and 'html' not in r.headers.get('Content-Type', '').lower():
                        raise ValueError('not_html')
                    content = bytearray()
                    for chunk in r.iter_content(65536):
                        content.extend(chunk)
                        if len(content) >= MAX_BYTES or time.monotonic() - start > (125 if branch_limit else 70):
                            break
                    return url, bytes(content)
            raise ValueError('redirect_limit')

        limit = min(15, len(urls) + 5) if extract else branch_limit or min(14, max(3, len(urls) + 1))
        categories = set()
        while queue and len(known) < limit:
            url = queue.pop(0)
            if url in known:
                continue
            known.add(url)
            try:
                final, content = get(url)
                if any(p['url'] == final for p in rec['pages']):
                    continue
                result, links = summarize(content, final, extract=extract)
                if not result['blocked'] and result['dental']:
                    rec['pages'].append(result)
                    if extract:
                        for category, link in links:
                            if category in categories:
                                continue
                            categories.add(category)
                            if link not in known and link not in queue:
                                queue.append(link)
                    elif branch_limit:
                        for link in links:
                            path = urlsplit(link).path
                            if (link not in known and link not in queue and BRANCH.search(path) and
                                    not OTHER_STATES.search(path)):
                                queue.append(link)
                    elif len(rec['pages']) == 1:
                        more = [l for l in links if l not in known and l not in queue]
                        queue.extend(sorted(more, key=lambda l: not CONTACT.search(l))[:2])
                else:
                    rec['errors'].append('blocked' if result['blocked'] else 'not_dental')
            except (requests.RequestException, OSError, ValueError, UnicodeError) as exc:
                reason = str(exc) if type(exc) is ValueError and re.fullmatch('[a-z_]{3,32}', str(exc)) else type(exc).__name__
                if isinstance(exc, requests.HTTPError):
                    reason = str(exc.response.status_code)
                rec['errors'].append(reason[:40])
                if reason in ('429', '403', 'non_public', 'ConnectionError', 'SSLError', 'time_limit', 'blocked'):
                    break
    return rec


def crawl(out, workers=8, urls=None, cache='sites.jsonl', branch_limit=0, *, extract=None):
    dest = out / cache
    resume_log(dest)
    done = {r['host'] for r in lines(dest)} if dest.exists() else set()
    hosts = defaultdict(dict)
    for raw in seeds(out) if urls is None else urls:
        url = normalize(raw)
        if url and domain(url) not in done:
            hosts[domain(url)][url] = None
    print(f'Contact check: {len(hosts)} domains to visit, {len(done)} cached', flush=True)
    successful = 0
    incomplete = []
    with dest.open('a', buffering=1) as f, cf.ThreadPoolExecutor(workers) as pool:
        kwargs = {'extract': extract} if extract else {}
        jobs = {pool.submit(visit, host, list(urls), branch_limit, **kwargs): host for host, urls in hosts.items()}
        for i, fut in enumerate(cf.as_completed(jobs), 1):
            try:
                result = fut.result()
            except Exception as exc:
                print(jobs[fut], type(exc).__name__, flush=True)
                incomplete.append(jobs[fut])
                continue
            emit(f, result)
            successful += bool(result['pages'])
            if i % 100 == 0 or i == len(hosts):
                print(f'{i}/{len(hosts)} domains visited, {successful} returned dental content', flush=True)
    if incomplete:
        raise ValueError(f'{len(incomplete)} contact checks interrupted. Resume the run to finish the cache.')



def discover(out):
    """Follow previously unseen business domains only once."""
    known = {domain(url) for raw in seeds(out) if (url := normalize(raw))}
    for r in lines(out / 'leads.jsonl'):
        if r['status'] == 'open' and r['phone']:
            for raw in r['websites']:
                if (url := normalize(raw)) and domain(url) not in known:
                    yield url


def revisit_changes(out):
    """Reparse older caches that lack bounded move context. A changed page isn't a closure."""
    urls = {p['url'] for path in out.glob('sites*.jsonl') for r in lines(path) for p in r['pages']
            if p['change'] and 'changes' not in p}
    if urls:
        crawl(out, workers=5, urls=sorted(urls), cache='change-checks.jsonl')


def locator_urls(out):
    """Refresh known IL branches and discover new pages from regional location directories."""
    seen = set()
    for line in (ROOT / 'directory/locators.txt').read_text().splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        if not (url := normalize(line)):
            raise ValueError('Invalid directory locator')
        yield url
        seen.add(domain(url))
    for raw in seeds(out):
        if (url := normalize(raw)) and domain(url) in seen:
            yield url
    for r in lines(out / 'leads.jsonl'):
        if r['status'] == 'open' and r['phone']:
            for raw in r['websites']:
                if (url := normalize(raw)) and domain(url) in seen:
                    yield url


def branches(out, workers):
    crawl(out, workers=min(6, workers), urls=locator_urls(out), cache='sites-locations.jsonl', branch_limit=36)


def retry_hosts(records):
    """Only network interruptions. Even one access refusal, redirect or response vetoes retries."""
    eligible, vetoed = set(), set()
    for row in records:
        issues = set(row['errors'])
        if not row['pages'] and issues and issues <= TRANSIENT:
            eligible.add(row['host'])
        else:
            vetoed.add(row['host'])
    return eligible - vetoed


def retry_network(out, workers):
    """One second pass at reduced concurrency, after the regional checks have finished."""
    hosts = retry_hosts(row for name in CHECKS[:-1] for row in lines(out / name))
    urls = (raw for collection in (seeds(out), discover(out), locator_urls(out))
            for raw in collection if (url := normalize(raw)) and domain(url) in hosts)
    crawl(out, workers=min(4, workers), urls=urls, cache=CHECKS[-1])


def checked_files(out):
    paths = sorted(out.glob('sites*.jsonl'))
    if (out / 'change-checks.jsonl').is_file():
        paths.append(out / 'change-checks.jsonl')
    return paths


def seal(out):
    """Only a completed collection can release a directory. Builds can still preview older caches."""
    files = checked_files(out)
    if not set(CHECKS) <= {p.name for p in files}:
        raise ValueError('Incomplete contact passes. Run refresh to resume.')
    attempted, returning, first, last = set(), set(), None, None
    for path in files:
        for row in lines(path):
            first = min(first or row['fetched'], row['fetched'])
            last = max(last or row['fetched'], row['fetched'])
            attempted.add(row['host'])
            if row['pages']:
                returning.add(row['host'])
    dump(out / 'sites.meta.json', dict(completed=now(), first=first, last=last,
                                        attempted=len(attempted), returning=len(returning),
                                        files={p.name: digest(p) for p in files}))
    print(f'Website checks: {len(returning)} of {len(attempted)} domains returned dental content.')
