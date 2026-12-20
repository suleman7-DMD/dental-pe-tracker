"""High-specificity facts found on local practice pages.

Publish a dated paraphrase with a deep link. No snippets or names. A reviewer
can replace a topic or withdraw it. Insurance lists, clinician rosters and
first-party observations are separate forms of evidence.
"""
from __future__ import annotations

from collections import defaultdict
import re
import unicodedata

from . import notes

def normalized(value):
    value = ''.join(c for c in unicodedata.normalize('NFKD', value) if not unicodedata.combining(c))
    value = value.casefold().replace('’', "'").replace('®', '').replace('™', '')
    return re.sub(' +', ' ', re.sub('[–—−‑‐]', '-', value)).strip()


def join(labels):
    if len(labels) < 3:
        return ' and '.join(labels)
    return ', '.join(labels[:-1]) + ' and ' + labels[-1]


NEGATIVE = re.compile(r"\b(?:not|n't|stopped|never|cannot|no longer|except|excluding|unfortunately|"
                      r"unable to|can't|isn't|wasn't|aren't|don't|doesn't|is it possible|ask if)\b")
CONDITIONAL = re.compile(r"\b(?:if|whether|wondering|ask|find out|why|question|may|will|can you|"
                         r"can we|do we|do you|does (?:your|the|our)|are you|are we|check (?:to|if))\b")
SOON = re.compile(r'\b(?:coming soon|under construction|coming (?:this|in)|stay tuned|'
                  r'previously|discontinued|no longer|no (?:membership|in-house|savings) (?:plan|program))\b')


def before(text, pos, limit=52):
    return re.split(r'[.!?|]', text[max(0, pos-limit):pos])[-1]


def affirmed(text, match, conditional=True):
    prefix = before(text, match.start())
    if NEGATIVE.search(prefix) or (conditional and CONDITIONAL.search(prefix)):
        return False
    end = text[match.end():match.end()+30]
    if '?' in re.split(r'[.!|]', end)[0]:
        return False
    return not re.search(r"^\s*(?:\?|(?:are |is )?(?:not |isn't |aren't |excluded|no longer))", end)


# Deliberately do not infer payer mix, network status from "accepts", or
# Medicaid from insurer names. Public coverage and FFS require manual review.
PPO = re.compile(
    r"\b(?:(?:we (?:also |gladly |proudly |currently |do )?|our (?:office|practice) (?:also )?)"
    r"(?:accepts?|takes?|work[s]? with|welcomes?) (?:all |most |many |select |a variety of |almost all )?"
    r"(?:major |traditional )?(?:dental )?d?ppos?\b|(?:all |most |many )?(?:major )?(?:dental )?"
    r"d?ppo (?:dental )?(?:insurances?|plans?|insurance plans?) (?:are )?(?:accepted|welcome)\b)")
NETWORK = re.compile(
    r"\b(?:we(?:'re| are| participate) |our (?:office|practice) is )"
    r"(?:an? )?in[ -]network (?:providers? )?with (?:most |many |several |some |all |a variety of |"
    r"multiple |the following )(?:major |different |local |popular )?(?:dental )?(?:ppo |insurance |dppo )")
CLAIMS = re.compile(
    r"\b(?:we(?:'ll)?|our (?:staff|office|team)) (?:(?:can|will|also|gladly|happily|electronically|"
    r"help|you|assist|with) ){0,4}(?:file|process|submit|files|submits|submitting|filing) "
    r"(?:(?:your|all|the|dental|most|insurance|ppo) ){0,4}claims?\b")
PAYMENT_CONFLICT = re.compile(
    r"\b(?:not in[ -]network|non[ -]?participating|out[ -]of[ -]network (?:office|practice|provider)|"
    r"not contracted|fee[ -]for[ -]service|no longer (?:take|accept|participate)|"
    r"(?:don'?t|do not|cannot|not) (?:accept|take|participate in|work with) (?:any |most |all )?"
    r"(?:dental |major )?(?:ppo|insurance))\b")


def payment(_page, bits):
    result = {}
    if any(PAYMENT_CONFLICT.search(x) for x in bits):
        return result
    for text in bits:
        for key, rx, summary in (
                ('network', NETWORK, 'The office describes participating in insurance networks.'),
                ('ppo', PPO, 'The office says it works with PPO plans.'),
                ('claims', CLAIMS, 'The office offers to help file insurance claims.')):
            if any(affirmed(text, m) for m in rx.finditer(text)):
                result[key] = summary
    if result.get('ppo') and 'network' in result:
        result['network'] = 'The office describes PPO billing and network participation.'
        result['ppo'] = ''
    return result


# Require a day immediately attached to a range, appointment policy or an
# explicit "open on Saturdays". Ignore two-column schedules with detached dates.
CLOCK = r'(?:1[0-2]|0?[1-9])(?::[0-5]\d)?\s*[ap]\.?\s*m\.?'
QUALIFIER = (r"(?:\((?:every other|alternate|select|twice a month|once a month|by appointment)\)|"
             r"(?:every other|alternate|select|once a month|twice a month|from|open))")
DAY = {
    'saturday': r'sat(?:urday)?s?',
    'sunday': r'sun(?:day)?s?',
}
RANGE = r"(?:" + CLOCK + r"\s*(?:-|to|until)\s*" + CLOCK + r"|by (?:appointment|appt)(?: only)?)"
DAY_HOURS = {k: re.compile(r'\b' + d + r"\b[. :|-]*" + '(?:' + QUALIFIER + r'[. :|-]*)?' + RANGE)
             for k, d in DAY.items()}
DAY_OPEN = {k: re.compile(r"\b(?:(?:we(?:'re| are) |also |now )?open (?:on |some |select |every )?" + d +
                          r"|(?:offer|have) (?:some |select )?" + d + r" (?:hours|appointments))\b")
            for k, d in DAY.items()}
DAY_CLOSED = {k: re.compile(r'\b' + d + r"\b[. :|-]*closed\b|\b(?:no|never|closed (?:on|every)) " + d + r'\b')
              for k, d in DAY.items()}
PREVIOUS_DAY = re.compile(r'\b(?:mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|fri(?:day)?|'
                          r'sat(?:urday)?|sun(?:day)?)\b[., :|]*$')
OTHERS = re.compile(r'^[. |:]*' + CLOCK + r"\s*(?:-|to|until)\s*" + CLOCK)
LATE = re.compile(r'\b(?:mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rsday)?|fri(?:day)?)'
                  r'\b[. :|-]*' + CLOCK + r'\s*(?:-|to|until)\s*0?[789](?::[0-5]\d)?\s*p\.?\s*m\b')
EVENING = re.compile(r"\b(?:offer|offers|open|available|have|provides?|including) "
                     r"(?:(?:extended|flexible|late|convenient|weekend|weekday|saturday|and|some) ){0,4}"
                     r"evening (?:hours|appointments)\b")


def hours(_page, bits):
    result = {}
    for tag in DAY:
        if any(affirmed(t, m) and not PREVIOUS_DAY.search(t[max(0, m.start()-16):m.start()])
               and not OTHERS.search(t[m.end():m.end()+36]) and not re.search(
                r'\b(?:holidays?|temporarily|starting|effective|emergency only|no longer|not available|'
                r'closed until|closed for)\b', t[max(0, m.start()-24):m.end()+32])
               for t in bits for regex in (DAY_HOURS[tag], DAY_OPEN[tag]) for m in regex.finditer(t)):
            result[tag] = tag.title()
    if any(affirmed(t, m) and not PREVIOUS_DAY.search(t[max(0, m.start()-16):m.start()])
           and not OTHERS.search(t[m.end():m.end()+36])
           for t in bits for rx in (EVENING, LATE) for m in rx.finditer(t)):
        result['evening'] = 'evening'
    return result


LANGUAGES = {'spanish': 'Spanish', 'polish': 'Polish', 'arabic': 'Arabic', 'russian': 'Russian',
             'mandarin': 'Mandarin', 'cantonese': 'Cantonese', 'chinese': 'Chinese', 'korean': 'Korean',
             'ukrainian': 'Ukrainian', 'greek': 'Greek', 'hindi': 'Hindi', 'urdu': 'Urdu',
             'gujarati': 'Gujarati', 'punjabi': 'Punjabi', 'tagalog': 'Tagalog', 'vietnamese': 'Vietnamese',
             'romanian': 'Romanian', 'lithuanian': 'Lithuanian', 'portuguese': 'Portuguese',
             'farsi': 'Farsi', 'turkish': 'Turkish', 'french': 'French', 'italian': 'Italian',
             'serbian': 'Serbian', 'bulgarian': 'Bulgarian', 'bosnian': 'Bosnian', 'croatian': 'Croatian',
             'bengali': 'Bengali', 'japanese': 'Japanese', 'thai': 'Thai', 'german': 'German'}
LANG = r"(?:english|" + '|'.join(LANGUAGES) + r")"
LANG_PHRASE = re.compile(
    r"\b(?:speaks?|fluent(?:ly)? in|bilingual in|languages (?:include|spoken|available|offered)[: -]*|"
    r"hablamos|se habla|mowimy) (?:both |fluent |in |also |multiple languages, including |"
    r"several (?:other )?languages, including )?(?:espanol|po polsku|" + LANG +
    r"\b(?:[, &/]+(?:and |or )?" + LANG + r"\b){0,8})")


def language(_page, bits):
    found = {}
    for text in bits:
        for m in LANG_PHRASE.finditer(text):
            prefix = before(text, m.start(), 37)
            if (not affirmed(text, m) or re.search(
                    r'\b(?:seeking|required|must|looking for|learning|used to|trying to|patient[s]? who)\b', prefix)
                    or re.search(r'\b(?:polish your|polish the|used to|learning)\b', text[m.end()-6:m.end()+20])):
                continue
            phrase = m[0].replace('espanol', 'spanish').replace('po polsku', 'polish')
            for k in re.findall(r'[a-z]+', phrase):
                if k in LANGUAGES:
                    found[k] = LANGUAGES[k]
    return found


TECH = {
    'in_house_lab': (re.compile(r'\b(?:in[ -]house|on[ -]site) (?:dental )?lab(?:oratory)?\b'), 'an on-site lab'),
    'same_day': (re.compile(r'\bsame[ -]day (?:dental |(?:cerec|ceramic) )?crowns?\b'), 'same-day crowns'),
    'cerec': (re.compile(r"\bcerec(?: [a-z0-9]+)? (?:technology|crowns?|machine|milling|system|restorations?|"
                         r"cad[ /-]cam|scanner)\b|\b(?:crowns?|cad[ /-]cam|use|using|our|in-office) "
                         r"(?:with |a |the )?\(?cerec\b"), 'CEREC'),
    'cbct': (re.compile(r"\b(?:cone[ -]beam|cbct) (?:3d |digital )?(?:technology|computed|ct|x[ -]?rays?|"
                        r"imaging|scans?|scanners?|machine|system)\b|\b(?:our|using|use) (?:a )?cbct\b"), 'cone beam imaging'),
    'itero': (re.compile(r'\bitero (?:digital |intraoral |intra-oral |3d )?(?:element|scanner|scanning|'
                         r'scans?|impressions?|imaging|system|technology)\b'), 'iTero'),
}


def technology(_page, bits):
    return {k: label for k, (regex, label) in TECH.items() if any(
        affirmed(t, m) and not re.search(r'\b(?:training|certified|learned|experience with|recently worked|'
                                        r'clinical course|academy|certificate|instructor|seminar|refer|referral|'
                                        r'internship|residency|certification|education|another office|prior|'
                                        r'lab testing|lab tests|blood|specimen|recent articles|blog|vs\.?|'
                                        r'benefits of|advantages of|coming soon)\b|\b0\s*%',
                                        t[max(0, m.start()-53):m.end()+29])
        for t in bits for m in regex.finditer(t))}


MEMBERSHIP = re.compile(
    r"\b(?:in[ -]house|in[ -]office) (?:dental |discount |patient )?(?:plan|savings|membership|program)\b|"
    r"\b(?:dental|smile|patient) (?:savings|membership|discount) (?:club|plan|program)s?\b|"
    r"\b(?:our|join|dental|patient|annual) (?:dental |office |smile )?membership (?:plans?|program|club)\b")
SLIDING = re.compile(r"\b(?:we (?:also )?(?:offer|provide|use|have)|our|apply for (?:our|a)|"
                     r"eligible for (?:our|a)) (?:a |an |the )?sliding[ -](?:fee|scale)\b")


def access(_page, bits):
    found = {}
    for t in bits:
        if any(affirmed(t, m) for m in SLIDING.finditer(t)):
            found['sliding_fee'] = 'The practice describes a sliding fee option. Ask about eligibility.'
        if any(affirmed(t, m) and not re.search(
                r'\b(?:orthodontic|invisalign|aligners|braces|payments?|financing|society|academy|association|'
                r'costco|employer)\b', t[max(m.start()-18, 0):m.end()+14])
                for m in MEMBERSHIP.finditer(t)):
            found['membership'] = 'The patient page lists a membership or dental savings plan.'
    return found


CARE = {
    'walk_ins': (re.compile(r"\b(?:walk[ -]ins? (?:are |always )?(?:welcome|accepted)|"
                            r"(?:we )?(?:welcome|accept) walk[ -]ins)\b"), 'walk-ins'),
    'emergency': (re.compile(r"\b(?:we (?:can )?(?:see|offer|reserve|have|provide|accommodate)|"
                             r"offering|offers|accepting) same[ -]day emergenc(?:y|ies)\b|"
                             r"\bsame[ -]day emergency (?:visits?|appointments?|care) (?:are )?available\b"),
                  'same-day emergency visits'),
    'new_patients': (re.compile(r"\b(?:(?:we (?:are |can )?|now |currently |always |we're )?"
                                r"accepting new patients|we (?:also )?(?:welcome|accept) new patients|"
                                r"new patients (?:are )?(?:always )?welcome(?:[.!]|$))"), 'new patients'),
}


def care(_page, bits):
    return {k: label for k, (rx, label) in CARE.items() if any(
        affirmed(t, m) and not re.search(
            r'\b(?:except|limited|exclusively|ages? [0-9]|only|future|soon|until|denture|orthodontics?|'
            r'periodontal|children only|paediatric|pediatric|temporarily|by referral|suspended)\b',
            t[max(0, m.start()-30):m.end()+37])
        for t in bits for m in rx.finditer(t))}


EXTRACTORS = {'payment': payment, 'access': access, 'hours': hours, 'language': language,
              'technology': technology, 'care': care}
ASIDE = re.compile(r'\b(?:reviews?|testimonials?|terms|privacy|jobs|careers?|employment|'
                   r'blog|news|recruitment|forms?|posts?)\b')


def compile_note(kind, selected):
    labels = [v for v in selected.values() if v]
    if kind == 'hours':
        return ('The site lists ' + join(labels) +
                ' availability. Some dates may be by appointment or on a rotating schedule.')
    if kind == 'language':
        return 'The site mentions ' + join(labels) + ' spoken at the practice. Confirm availability for the visit.'
    if kind == 'technology':
        return 'The site highlights ' + join(labels) + '. Confirm what is available on site.'
    if kind == 'care':
        return 'The practice advertises availability for ' + join(labels) + '. Confirm when booking.'
    return ' '.join(labels)


def extract(pages, date, skip=()):
    """One page per fact. Never combine statements from different URLs into a single citation."""
    pool = defaultdict(list)
    veto = set()
    for p in pages:
        if not p.get('topics') or ASIDE.search(p['url'].split('/', 3)[-1].lower()):
            continue
        for kind, interpret in EXTRACTORS.items():
            if kind in skip:
                continue
            bits = sorted({normalized(v) for key in notes.TOPICS[kind] for v in p['topics'].get(key, [])})
            if not bits:
                continue
            if kind == 'hours':
                veto.update(k for k, rx in DAY_CLOSED.items() if any(rx.search(t) for t in bits))
            if kind == 'access' and any(SOON.search(t) for t in bits):
                veto.add('membership')
            if kind == 'payment' and any(PAYMENT_CONFLICT.search(t) for t in bits):
                veto.add('payment')
            if kind == 'care' and any(re.search(
                    r"\b(?:not|no longer|aren't|stopped|temporarily|currently closed to) "
                    r"(?:currently |now )?(?:accepting |taking |seeing )?new patients\b", t) for t in bits):
                veto.add('new_patients')
            if found := interpret(p, bits):
                pool[kind].append((p['url'], found))
    for kind, hits in pool.items():
        if kind in veto:
            continue
        options = [(u, {k: v for k, v in info.items() if k not in veto}) for u, info in hits]
        url, result = min(options, key=lambda pair: (-len(pair[1]), len(pair[0]), pair[0]))
        if not result:
            continue
        labels = sorted(set(key if key in notes.TAGS[kind] else 'language' for key in result))
        if kind == 'language' and len(result) > 1:
            labels.append('multilingual')
        yield dict(kind=kind, tags=labels, scope='office', link=url, date=date,
                   text=compile_note(kind, result), method='website')
