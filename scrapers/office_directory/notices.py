"""Hold an office when a current first-party closure conflicts with a positive source.

An office often removes its closed branch's phone from the closure page, which
makes an ordinary phone join miss that page. Never transfer a closure across
branches. An ambiguous signal belongs in the private review queue.
"""
from __future__ import annotations

from collections import Counter
import re
from urllib.parse import urlsplit

from .evidence import address_expression, name_words
from .identity import phone, site
from .sites import domain, public_url, SHUT

AFTER_HOURS = re.compile(r'\b(?:after|when|once|if|whenever) (?:our |the |this )?(?:office|practice|clinic) '
                         r'(?:is|has) (?:now )?closed\b|\b(?:closed|closure) (?:on |for |until |today|tomorrow|'
                         r'this |at |during |due to )', re.I)
REDIRECT = re.compile(r'\b(?:we(?: have|[’\']ve) moved|(?:patients? (?:are |can )?now|we now welcome)|'
                      r'direct(?:ing)? (?:our )?patients?|transfer (?:of |your )?(?:dental )?records)\b', re.I)
FINAL = re.compile(r'\b(?:permanently closed|closed permanently|no longer seeing patients)\b', re.I)


def signals(page):
    """Demand plain evidence beyond a bare notice that the office is closed."""
    for text in page.get('changes', []):
        m = SHUT.search(text)
        if not m or AFTER_HOURS.search(text[max(0, m.start() - 28):m.end()+28]):
            continue
        if not (FINAL.search(text) or REDIRECT.search(text)):
            continue
        yield text, m


def targets(row, page, siblings):
    """Check a branch title or a strong local tie. Don't follow the forwarding address."""
    if (not row.get('website') or not public_url(page.get('url')) or page.get('blocked') or
            not page.get('dental') or domain(page['url']) != domain(row['website'])):
        return False
    n, a = phone(row['phone']), site(row)
    local = (siblings == 1 and n in page['phones'] and not (set(page['zips']) - {a.zip})
             and len(set(page['phones'])) <= 2)
    if page.get('visits_ended') and local:
        return True
    title = page.get('title', '')
    for text, match in signals(page):
        # The location following "we moved" could be an open branch.
        subject = text[max(0, match.start() - 96):match.start()]
        if address_expression(a).search(subject) and (a.zip in subject or n in page['phones']):
            return True
        if local and (FINAL.search(match[0]) or 'our office' in text.lower()):
            return True
        if not re.search(r'\b(?:office|branch|location|clinic)\s+(?:is |now )?closed\b', title, re.I):
            continue
        # e.g. "Our Norwood Park office has closed" at /norwood-park-dentists/
        branch = re.search(r'\b(?:our|the) ([\w \'-]{2,50})\s*$', subject, re.I)
        if not branch:
            continue
        words = name_words(branch[1]) - {'new', 'old', 'former', 'other', 'main', 'local'}
        if (words and words <= name_words(row['name']) and words <= name_words(title)
                and words <= name_words(urlsplit(page['url']).path)):
            return True
    return False


def withhold(res, rows, hosts):
    """Do this after matching so a second ID cannot replace the office in this run."""
    siblings = Counter(domain(r['website']) for r in rows if r.get('website'))
    rejected = set()
    for row in rows:
        if not row.get('website'):
            continue
        host = domain(row['website'])
        candidates = list(res.e.notices.get(host, ()))
        candidates.extend(p for p in hosts.get(host, {}).get('pages', []) if p.get('change'))
        for page in candidates:
            if not targets(row, page, siblings[host]):
                continue
            key = row['id']
            rejected.add(key)
            # Keep the evidence URL in the local queue only. The public projection
            # of a hold includes an ID, ZIP, reason and signal counts.
            res.queue[key] = dict(id=key, source='notice', reason='operating_status', match=None, url=page['url'],
                                  **{k: row[k] for k in ('zip', 'city', 'address', 'name', 'phone')})
            res.audit.append([key, 'hold', 'closure_notice', page['url']])
            del res.rows[key]
            break
    if not rejected:
        return rows
    for item in res.queue.values():
        if item.get('match') in rejected:
            item['match'] = None
    for row in res.rows.values():
        if 'independent_neighbors' in row:
            peers = [k for k in row.pop('independent_neighbors') if k not in rejected]
            if peers:
                row['independent_neighbors'] = peers
            if 'suite_booking' in row and not any(site(res.rows[k]) == site(row) for k in peers):
                row.pop('suite_booking')
                row.pop('suite_npi', None)
    return [row for row in rows if row['id'] not in rejected]
