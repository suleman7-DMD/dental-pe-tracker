"""Optional InsureKidsNow listings via the public Find a Dentist form.

These listings concern children's coverage only. They never establish adult
enrollment, a payer mix, or even eligibility for inclusion in the directory.
"""
from __future__ import annotations

import datetime as dt
import re
import time

from .identity import compact, phone, site
from .sources import digest, dump, emit, load, now

URL = 'https://www.insurekidsnow.gov/find-a-dentist'
PLANS = {
    'Aetna': 'ikn_aetna',
    'Blue Cross Blue Shield of Illinois - Medicaid': 'ikn_bcbs',
    'CountyCare': 'ikn_countycare',
    'Illinois Health and Family Services - Medicaid': 'ikn_hfs',
    'Meridian Health Plan of Illinois': 'ikn_meridian',
    'Molina Health Plan Molina Health Plan': 'ikn_molina',
    'Molina Health Plan': 'ikn_molina',
}
# Downtown and the surrounding markets. The form can return only a partial
# list of providers. No negative inference is made from the absence of a match.
CENTERS = ('60602', '60004', '60411', '60506', '60435', '60120', '60659')
READ = r"""trs => trs.map(tr => {
  const read = sel => tr.querySelector(sel)?.innerText?.trim() || ''
  const addr = [...(tr.querySelector('li')?.childNodes || [])].map(t => t.textContent.trim().replace(/\s+/g, ' '))
  const info = Object.fromEntries([...tr.querySelectorAll('dt')].map(dt =>
    [dt.innerText.trim().replace(/:$/, ''), dt.nextElementSibling?.innerText?.trim() || '']))
  return [read('h6'), addr.filter(Boolean), read('a[href^="tel:"]'),
    info['Specialty'], info['Last Update Date'], read('.dentist-status')]
})"""


def project(item, plan, zips):
    name, address, number, specialty, updated, status = item
    n = phone(number)
    if not n or not name or len(address) < 2 or 'General Dentistry' not in (specialty or ''):
        return
    if not (m := re.match(r'^(.*?)\s*,\s*IL\s+(\d{5})\b', address[-1], re.I)) or m[2] not in zips:
        return
    try:
        checked = dt.datetime.strptime(updated, '%m/%d/%Y').date().isoformat()
    except (TypeError, ValueError):
        return
    row = dict(plan=PLANS[plan], city=compact(m[1]), zip=m[2], phone=n, address=compact(' '.join(address[:-1])),
               checked=checked, name='' if 'reported as practicing' in name else compact(name)[:160],
               accepting=status == 'Accepts New Patients')
    a = site(row)
    return row if a.valid and not a.conflict else None


def search(page, center, plan):
    page.set_default_timeout(30000)
    page.goto(URL, wait_until='domcontentloaded', timeout=60000)
    form = page.locator('form.find-a-dentist-form')

    def field(key):
        return form.locator('[name="' + key + '"]')

    field('state').select_option('IL')
    page.wait_for_function("document.querySelector('[name=benefit_plan]').options.length>1")
    choices = field('benefit_plan').locator('option').evaluate_all("ls => ls.map(o => o.value)")
    label = next((v for v in choices if PLANS.get(v) == plan), None)
    if label is None:
        raise ValueError('Plan name changed. Check the InsureKidsNow form.')
    field('benefit_plan').select_option(label)
    if not field('specialty').is_visible():
        page.locator('[aria-controls="fad-advanced-search"]').click()
    field('specialty').select_option('General Dentistry')
    field('radius').select_option('100' if center == CENTERS[0] else '25')
    field('location').fill(center)
    form.locator('[data-drupal-selector=edit-search]').click()
    table = page.locator('#dentist-results-table_wrapper')
    table.wait_for(state='visible', timeout=65000)
    info = table.locator('.dt-info').inner_text()
    number = re.search(r' of ([\d,]+) entr', info)
    if not number:
        raise ValueError('Verify the displayed result count on InsureKidsNow')
    count = int(number[1].replace(',', ''))
    if count > 10:
        table.locator('select.dt-input').select_option('100')
        page.wait_for_timeout(500)
    values = []
    while len(values) < count:
        rows = table.locator('tbody tr').evaluate_all(READ)
        if not rows or values and values[-len(rows):] == rows:
            raise ValueError('The directory did not finish loading the next page')
        values.extend(rows)
        button = table.locator('button.next')
        if len(values) >= count or not button.count() or button.is_disabled() or button.get_attribute('aria-disabled') == 'true':
            break
        button.click()
        page.wait_for_timeout(400)
    if len(values) != count:
        raise ValueError('Incomplete InsureKidsNow listing')
    return label, values


def collect(out):
    from playwright.sync_api import sync_playwright
    from playwright.sync_api import Error

    cache = out / 'children'
    cache.mkdir(exist_ok=True)
    results = {}
    reports = []
    zips = load(out / 'zips.json')
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel='chrome', headless=True)
        except Error:
            try:
                browser = pw.chromium.launch(headless=True)
            except Error as exc:
                raise ValueError('Install Chrome or Playwright Chromium for child plan listings.') from exc
        for plan in dict.fromkeys(PLANS.values()):
            for center in CENTERS:
                path = cache / f'{plan}-{center}.json'
                if not path.exists():
                    page = browser.new_page()
                    try:
                        label, values = search(page, center, plan)
                        rows = [r for item in values if (r := project(item, label, zips))]
                        if len(values) >= 100 and not rows:
                            raise ValueError('Check InsureKidsNow specialty, date and address fields')
                        dump(path, dict(fetched=now(), plan=plan, center=center, displayed=len(values), rows=rows))
                    except Error as exc:
                        raise ValueError(f'InsureKidsNow paused on {center} ({plan}). Rerun to resume.') from exc
                    finally:
                        page.close()
                    time.sleep(4)
                data = load(path)
                if data['plan'] != plan or data['center'] != center:
                    raise ValueError('Unexpected plan or region in child benefit cache')
                reports.append({k: v for k, v in data.items() if k != 'rows'})
                for row in data['rows']:
                    key = plan, site(row), row['phone']
                    if key not in results or results[key]['checked'] < row['checked']:
                        results[key] = row
                print('InsureKidsNow', center, plan, len(data['rows']), 'local results', flush=True)
                if data['displayed'] < 1000 and center == CENTERS[0]:
                    break
        browser.close()
    if not results:
        raise ValueError('No local child benefit listings found')
    path = out / 'children.jsonl'
    with path.with_suffix('.partial').open('w') as f:
        for row in results.values():
            emit(f, row)
    path.with_suffix('.partial').replace(path)
    dump(out / 'children.meta.json', dict(completed=now(), source=URL, rows=len(results),
                                         sha256=digest(path), searches=reports))
    print(f'{len(results)} distinct plan and contact matches before office reconciliation.')
