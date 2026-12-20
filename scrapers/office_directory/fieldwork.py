"""Local first-party evidence for profiles. No HTML, testimonials or quotes are published.

This pass runs after office resolution. The only starting points are office websites
in the edition. Follow bounded, same-site public links with the contact checker's
robots, size, security and delay rules. Keep short passages locally for adjudication.
"""
from __future__ import annotations

from collections import defaultdict
import re
from urllib.parse import urljoin, urlsplit

from . import sites
from .sources import digest, dump, lines, now

LINKS = {
    'notice': r'\b(?:retirement|retiring|office closure|closed permanently|moving notice|'
              r'new location|we have moved|we ve moved|patient letter|letter to (?:our )?patients?)\b|'
              r'\bdr \w+ ?s? letter\b',
    'payment': r'\b(?:insurance|insurances|insurances accepted|financ(?:ing|ial)|payment options|payment plans|affordability)\b',
    'team': r'\b(?:our|meet|about|the)\s+(?:our\s+|the\s+|your\s+)?(?:team|doctors?|dentists?|staff|providers?)\b|'
            r'^(?:team|doctors|dentists|providers|dental team)$',
    'jobs': r'\b(?:careers?|job openings?|join (?:us|our team)|employment|work with us|open positions|hiring)\b',
    'patients': r'\b(?:patient (?:info(?:rmation)?|resources?)|new patients?|first visit|office (?:info|policies))\b',
    'plan': r'\b(?:membership|savings plan|in house plan|discount plan|wellness plan|no insurance)\b',
    'about': r'^(?:about(?: us| our (?:practice|office|story))?|our (?:practice|office|story|history)|history|practice)$',
    'contact': r'^(?:contact(?: us)?|office hours|hours(?: and location)?|location|directions)$',
    'doctor': r'^(?:meet (?:the |your )?)?dr \w+',
}
LINKS = {k: re.compile(pattern, re.I) for k, pattern in LINKS.items()}
IGNORE = re.compile(r'appointments?/confirm|reviews?|custom(?:er)?-portal|patient-portal|testimonials?|terms|'
                    r'/wp-(?:content|admin)/|/blog/|/tag/|/category/|/news/|/privacy|/search/|/cdn-cgi/|'
                    r'/login|/forms?/|/my-account/|/sign-in|/checkout|/cart|/account/|'
                    r'\.(?:jpe?g|pdf|docx?|png|gif|webp|css|zip|ics|xlsx|js)$', re.I)
PRACTITIONER = re.compile(r'\b(?:dr\.?\s+\w|d[. ]?d[. ]?s|d[. ]?m[. ]?d|doctor\s+[A-Z])', re.I)
BAD_SECTION = re.compile(r'(?:^|[-_\s])(?:testimonial|reviews?|reviewer|ratings?|comments?|social-feed|'
                         r'patient-story|wpforms|contact-form|cookie|blog-post|patient-testimonials?)(?:s?[-_\s]|s?$)', re.I)
PERSONAL = re.compile(r'\b(?:my (?:family|experience|wife|son|dentist|first visit)|recommend (?:him|her|this)|'
                      r'i (?:am|was|had|have|went|felt|took|absolutely|highly|can.t)|five stars|verified patient)\b', re.I)
WORDS = {
    'payments': r'\b(?:fee[\s-]+for[\s-]+service|private[\s-]+pay|self[\s-]+pay|cash[\s-]+only|'
                r'(?:in|out)[-\s]+(?:of[-\s]+)?network|non[-\s]?participating|'
                r'participat(?:e|es|ing) (?:with|in|provider)|(?:accept|take|file)\w* (?:most|all|no|dental|your)|'
                r'insurance (?:plans?|policies|networks?|providers?|carriers?)|'
                r'(?:do not|don.t|not|never) (?:\w+ ){0,4}(?:insurance|claims))\b',
    'public': r'\b(?:medicaid|medical card|illinois all kids|all\s?kids|dentaquest|meridian|countycare|'
              r'blue cross community|healthchoice illinois|molina|public aid|tarjeta m.dica|medicare advantage)\b',
    'plans': r'\b(?:ppo|hmo|dppo|dhmo|delta dental|delta premier|aetna|guardian|cigna|dominion|met ?life|'
             r'principal dental|united ?health ?care|humana|blue cross|bcbs|dental network of america|'
             r'ameritas|careington|united concordia|sun life|unum dental|beam dental|dentemax|geha)\b',
    'club': r'\b(?:membership|dental savings plan|in[ -]house (?:discount|plan|dental|insurance)|'
            r'(?:financial assistance|sliding[ -](?:fee|scale)|discount dental plan))\b',
    'team': r'\b(?:sole (?:dentist|owner|practitioner)|solo (?:dentist|dental|practice|practitioner)|'
            r'privately[ -]owned|family[ -]owned|doctor[ -]owned|dentist[ -]owned|independent(?:ly)?[ -](?:owned|'
            r'practice|dental)|non[- ]corporate|owned and operated|only dentist|one[ -]dentist|associate dentist|'
            r'our (?:\w+ ){0,2}team of (?:\d+|one|two|three|four|five|six|seven|eight|nine|ten) (?:dentists?|doctors?))\b',
    'history': r'\b(?:new (?:dental )?(?:practice|location|office|clinic)|since (?:19|20)\d\d|'
               r'office has closed|clinic has closed|closed permanently|patient records|'
               r'(?:recently |just |now |newly |grand |soft )open(?:ed|ing)?|found(?:ing|ed) (?:in |by )|'
               r'we.{0,6}ve moved|we have moved|our new (?:home|address)|relocat(?:ing|ed|ion)|'
               r'now (?:known as|part of|offering)|opening (?:soon|in|our)|(?:new|under) ownership|'
               r'(?:open(?:ing|ed)|established|founded|started (?:his|her|our)|serving) (?:\w+ ){0,5}(?:19|20)\d\d|'
               r'successor|formerly|retir(?:ed|ing|ement)|permanently closed|coming soon)\b',
    'language': r'\b(?:se habla|hablamos|habla español|hispanohablante|mówimy|speak|speaks|bilingual|fluent|'
                r'multilingual|languages spoken|languages? (?:offered|available|include)|'
                r'(?:spanish|polish|chinese|mandarin|arabic|ukrainian|russian|korean)[ -]speaking)\b',
    'hours': r'\b(?:sat(?:urday)?s?|sun(?:day)?s?|weekends?|evening (?:hours?|appointments?)|'
             r'extended hours|open (?:late|7 days|seven days)|late (?:evening|appointments?))\b',
    'careers': r'\b(?:careers?|jobs?|join (?:our|the) team|now hiring|we.re hiring|we are hiring|'
               r'employment opportunities|open positions?|seeking (?:an? |experienced ){0,2}dentist|'
               r'accept(?:ing)? (?:applications|resumes))\b',
    'patients': r'\b(?:accepting (?:new|most)|welcoming new patients|new patients (?:are )?(?:always )?welcome|'
                r'accept new patients|same[ -]day (?:emergenc\w*|appointments?)|walk[ -]ins? welcome)\b',
    'tech': r'\b(?:cbct|cone[ -]beam|cerec|itero|intraoral scanner|cad[ /-]cam|same[ -]day crowns|'
            r'in[ -]house (?:dental )?lab|on[ -]site (?:dental )?lab|3d (?:imaging|scan\w*|print\w*))\b',
}
WORDS = {k: re.compile(pattern, re.I) for k, pattern in WORDS.items()}
SPACE = re.compile(r'\s+')


def clean(text):
    return SPACE.sub(' ', text).strip()


def label(value):
    return clean(re.sub(r'[^a-zA-Z0-9]+', ' ', value)).casefold()


def offered_pages(soup, url):
    """One link per subject. An exact menu item outranks a passing mention in a long title."""
    choices = defaultdict(list)
    for tag in soup.select('a[href]'):
        href = tag.get('href', '').strip()
        if not href or href.startswith(('#', 'mailto:', 'tel:', 'sms:')) or IGNORE.search(href):
            continue
        try:
            link = sites.normalize(urljoin(url, href))
        except ValueError:
            continue
        if not link or sites.domain(link) != sites.domain(url):
            continue
        path = urlsplit(link).path.strip('/')
        slug = label(re.sub(r'\.(html?|aspx?|php)$', '', path.split('/')[-1]))
        title = label(tag.get_text(' ', strip=True))[:130]
        if len(title) >= 100 or len(path) > 140:
            continue
        for kind, rx in LINKS.items():
            if rx.search(slug) or rx.search(title):
                # "Join our team" is a job page, not a roster.
                if kind == 'team' and (LINKS['jobs'].search(title) or LINKS['jobs'].search(slug)):
                    continue
                rank = (not bool(rx.fullmatch(slug) or rx.fullmatch(title)), path.count('/'), len(link), link)
                choices[kind].append(rank)
                break
    return [(k, min(choices[k])[-1]) for k in LINKS if choices[k]]


def snippets(text, pattern, limit):
    """Bound the amount of text retained for private evidence review."""
    pieces, previous = [], -1
    for m in pattern.finditer(text):
        start, end = max(0, m.start() - 165), min(len(text), m.end() + 195)
        if start <= previous:
            if end - pieces[-1][0] <= 650:
                pieces[-1][1] = end
                previous = end
                continue
            if m.start() < previous - 38:
                continue
        if len(pieces) == limit:
            break
        pieces.append([start, end])
        previous = end
    return [text[a:b] for a, b in pieces]


def extract(soup, record):
    """Keep only useful sections of practice pages. Do not retain patient form fields."""
    links = offered_pages(soup, record['url'])
    for tag in soup.select('form,blockquote,input,textarea,button,video,audio,template,[hidden],[aria-hidden="true"]'):
        tag.decompose()
    for tag in soup.select('[id],[class]'):
        if not tag.attrs:
            continue
        identity = str(tag.get('id', '')) + ' ' + ' '.join(tag.get('class', []))
        if BAD_SECTION.search(identity):
            tag.decompose()
    names = []
    for h in soup.select('h1,h2,h3,h4,h5,h6,[role=heading],strong,a[href]'):
        content = clean(h.get_text(' ', strip=True))
        if 5 < len(content) < 115 and PRACTITIONER.search(content) and not PERSONAL.search(content):
            if content not in names:
                names.append(content)
    # Remove review prose even when it was mixed into an unlabeled section.
    for p in soup.select('p,li'):
        if p.name and PERSONAL.search(clean(p.get_text(' ', strip=True))):
            p.decompose()
    text = clean(soup.get_text(' ', strip=True))[:65000]
    record['topics'] = {k: bits for k, rx in WORDS.items() if (bits := snippets(text, rx, 12 if k == 'plans' else 7))}
    record['heads'] = names[:60]
    record.pop('cards', None)
    record['menus'] = dict(links)
    return links


def targets(out, offices):
    seen = defaultdict(list)
    eligible = set()
    refused = set()
    for path in sites.checked_files(out):
        for task in lines(path):
            if task['pages']:
                eligible.add(task['host'])
            elif set(task['errors']) & {'robots', '403', '429', 'blocked', 'non_public', 'SSLError'}:
                refused.add(task['host'])
    for r in offices:
        url = sites.normalize(r.get('website'))
        if not url:
            continue
        host = sites.domain(url)
        if host in refused and host not in eligible:
            continue
        if url not in seen[host]:
            seen[host].append(url)
    # Start with a known branch. Always include the home page for menu links.
    for host, urls in sorted(seen.items()):
        home = urljoin(urls[0], '/')
        yield from dict.fromkeys([urls[0], home] + sorted(urls[1:])[:8])


def collect(out, offices, workers=6):
    if not 1 <= workers <= 12:
        raise ValueError('Choose 1 to 12 profile workers')
    (out / 'fieldwork.meta.json').unlink(missing_ok=True)
    sites.crawl(out, workers, urls=targets(out, offices), cache='fieldwork.jsonl', extract=extract)
    path = out / 'fieldwork.jsonl'
    dump(out / 'fieldwork.meta.json', dict(completed=now(), sha256=digest(path)))
