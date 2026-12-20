// Private tracker data adapter. This module has no DOM, storage, network or clock dependencies.
// A briefing reports observations. It never creates a practice or updates the public office data.
export const BRIEF_VERSION = 1;
const MAX_LENGTH = 2_000_000;
const MAX_LINES = 25_000;
const MONTHS = 'jan feb mar apr may jun jul aug sep oct nov dec'.split(' ');
const BAD_LINK = /^(?:(?:.*\.)?(?:localhost|local|invalid|internal|onion)|\d+(?:\.\d+){0,3}|\[.*\])$/i;
const PRIVATE_HOST = /(^|\.)(mail\.google\.com|drive\.google\.com|outlook\.office(?:365)?\.com|chatgpt\.com|googleusercontent\.com|docs\.google\.com)$/i;
const normalize = s => String(s ?? '').normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase()
  .replace(/[’']/g, '').replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, ' ').trim();
const compact = s => normalize(s).replace(/ /g, '');
const digits = value => String(value ?? '').replace(/\D/g, '').replace(/^1(?=\d{10}$)/, '');
const phonePattern = /(?:^|[^\d])((?:\+?1[ .-]?)?\(?[2-9]\d{2}\)?[ .-]\d{3}[ .-]\d{4})(?!\d)/;
const uniq = rows => [...new Set(rows.filter(Boolean))];
const linesOf = s => s.replace(/\r\n?/g, '\n').replace(/[\u00a0\u2007\u202f]/g,' ').split('\n');
const number = s => Number(s.replaceAll(',', ''));
const stamp = (y,m,d) => {
  const date = new Date(Date.UTC(+y, +m - 1, +d));
  return date.getUTCFullYear() === +y && date.getUTCMonth() === +m - 1 && date.getUTCDate() === +d
    ? date.toISOString().slice(0,10) : null;
};

function dateOf(line) {
  if (line.length > 140) return null;
  const text = line.replace(/^(?:(?:today|as of|dated?|[a-z ]*(?:brief(?:ing)?|digest|report|scan(?:ner)?|job search))\s*[:·—-]?\s*)/i,'')
    .replace(/^(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+/i,'');
  const iso = text.match(/^(20\d\d)-(\d\d)-(\d\d)(?:$|\s+[|·—-])/);
  if (iso) return stamp(...iso.slice(1));
  const us = text.match(/^([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)(?:$|\s+[|·—-])/i);
  return us ? stamp(us[3],MONTHS.indexOf(us[1].toLowerCase().slice(0,3))+1,us[2]) : null;
}

export function publicJobUrl(raw) {
  if (typeof raw !== 'string' || raw.length > 1200 || !/^https:\/\//i.test(raw) || /[\s<>"\\]/.test(raw)) return null;
  try {
    const url = new URL(raw);
    if (url.username || url.password || url.port || !url.hostname.includes('.') || url.hostname.endsWith('.') ||
        BAD_LINK.test(url.hostname) || PRIVATE_HOST.test(url.hostname)) return null;
    for (const key of [...url.searchParams.keys()]) {
      if (/^(?:utm_.*|ref|from|campaign|fbclid|gclid|tracking.*)$/i.test(key)) url.searchParams.delete(key);
      else if (/token|session|signature|secret|password|auth|credential|email|invite|^key$/i.test(key)) return null;
    }
    if (/@|%40/i.test(url.pathname+url.search)) return null;
    url.hash = '';
    return url.toString();
  } catch { return null; }
}

function lineParts(raw) {
  const links = uniq([...raw.matchAll(/https:\/\/[^\s<>"|\])]+/gi)]
    .map(m => publicJobUrl(m[0].replace(/[.,;:]+$/,''))));
  const clean = raw.replace(/^\s*(?:>\s*|#{1,6}\s+|[-*•+]\s+)/,'')
    .replace(/\[([^\]\n]{1,200})\]\([^)]{1,1500}\)/g,'$1')
    .replace(/https?:\/\/\S+/gi,'').replace(/\S+@\S+/g,'')
    .replace(/\*\*|__|\x60/g,'').replace(/^\s*\||\|\s*$/g,'')
    .replace(/ *(?:\||\t) */g,'\t').replace(/ +/g,' ').trim();
  return { text:clean, links };
}

function section(text) {
  const title = text.replace(/^\d{1,2}[.)]\s*/, '').replace(/[:?]+$/,'').trim();
  if (/^(?:your |personal |active |current )?(?:conversations|follow[- ]?ups|networking|outreach|application tracker|action items)\b/i.test(title)) return 'private';
  if (/^(?:everything that changed|what(?:'|’)s (?:new|changed)|(?:today.s |employment |job |material |daily )?changes\b|new (?:and|&) (?:updated|changed) (?:jobs|opportunities))/i.test(title)) return 'changes';
  if (/^(?:the jobs .{0,40}near the top|best opportunities|top (?:roles|jobs|picks|opportunities)|featured (?:roles|jobs|leads)|shortlist|recommended opportunities)/i.test(title)) return 'featured';
  if (/^(?:the (?:bigger|full) picture|(?:your )?(?:chicagoland )?employment dashboard|dashboard|(?:today.s )?movement|market snapshot)\b/i.test(title)) return 'summary';
  if (/^(?:complete (?:employment|job) index|(?:full |complete )?(?:job|employment) (?:index|roster)|all (?:tracked|monitored) (?:jobs|roles))\b/i.test(title)) return 'index';
  if (/^(?:how complete was|research coverage|search coverage|source coverage|coverage gaps)\b/i.test(title)) return 'coverage';
  if (/^(?:saved files|supporting files|downloads|new chat|report conversation|log in|office directory updates|local office directory)$/i.test(title)) return 'end';
  return '';
}
const symbols = {'🟢':'posted','🔵':'discovered','🟠':'changed','🟣':'reopened','🔴':'closed_reported','🟡':'unresolved','⚪':'unchanged'};
function marker(text) {
  const match = text.match(/^(🟢|🔵|🟠|🟣|🔴|🟡|⚪)\uFE0F?\s*/u);
  return match ? {status:symbols[match[1]], title:text.slice(match[0].length)} : {status:'', title:text};
}
function heading(text, group) {
  const {status,title} = marker(text);
  const order = title.match(/^(?:[①-⑳]|\d{1,2}[.)])\s*/u);
  const clean = order ? title.slice(order[0].length) : title;
  const label = clean.match(/^(new(?:ly (?:posted|discovered)| opportunity)?|discovered|updated|changed|material change|reopened|closed|expired|on hold|unverified)(?:\s*[:—–]\s*|\s+-\s+)/i);
  const pair= (group==='featured' || group==='changes') && /^.{2,70}\s+[—–]\s+[^!?→.\t]{2,50}$/.test(clean);
  if (!status && !label && !(order && group==='featured') && !pair) return null;
  if (group==='private' && !status) return null;
  if (group==='private') return {title:clean,change:'private'};
  const name = label ? clean.slice(label[0].length) : clean;
  if (!name || name.length>230 || /\t/.test(name)) return null;
  const kind = normalize(label?.[1]);
  const change = group==='featured' ? 'featured' : /discovered/.test(kind) ? 'discovered'
    : /^new/.test(kind) ? 'posted' : /updated|changed|material/.test(kind) ? 'changed'
    : kind==='closed' ? 'closed_reported' : kind==='reopened' ? kind
    : /hold|expired|unverified/.test(kind) ? 'unresolved' : status || 'unresolved';
  return {title:name,change};
}

const roadEnd = /\b(?:street|st|avenue|ave|av|road|rd|boulevard|blvd|drive|dr|lane|ln|parkway|pkwy|highway|hwy|court|ct|terrace|ter|place|pl|way|plaza|pike|trail|trl|square|sq|circle|cir)\b\.?/i;
const suiteRe = /(?:\b(?:suite|ste|unit|room|rm)\.?\s*(?:#\s*)?|(?:^|[ ,])#\s*)([a-z\d][a-z\d-]{0,11})\b/i;
const roadTypes = {street:'st',avenue:'ave',av:'ave',road:'rd',boulevard:'blvd',drive:'dr',lane:'ln',parkway:'pkwy',
  highway:'hwy',court:'ct',terrace:'ter',place:'pl',trail:'trl',square:'sq',circle:'cir'};
const directions = {north:'n',south:'s',east:'e',west:'w',northeast:'ne',northwest:'nw',southeast:'se',southwest:'sw'};
function addressParts(value) {
  const text = value.trim();
  const number = text.match(/^(\d{1,6}(?:-\d+)?)([a-z])?\b\s+(.+)/i);
  if (!number) return null;
  const suites=[...number[3].matchAll(new RegExp(suiteRe.source,'gi'))];
  const suite = suites[0];
  const main = number[3].slice(0,suite?.index).split(',')[0];
  const words = normalize(main).split(' ');
  const last = words.at(-1);
  const type = roadEnd.test(last) ? roadTypes[last] ?? last : '';
  if (type) words.pop();
  let direction = '';
  if (words.length > 1 && /^(?:n|s|e|w|ne|nw|se|sw|north|south|east|west|northeast|northwest|southeast|southwest)$/.test(words[0])) {
    const first = words.shift();
    direction = directions[first] ?? first;
  }
  if (!words.join('')) return null;
  const units=uniq([number[2],...suites.map(m=>m[1])].map(compact));
  return {house:number[1],unit:units[0]||'',units,street:words.map(w=>roadTypes[w]||w).join(''),direction,type};
}
function streetAddresses(line) {
  // Accept a street plus optional suite, including a letter attached to a house number.
  // Mask pay, dates and distances so that they cannot become street evidence.
  const clean = line.replace(/\$[\d,.]+|\b\d+(?:\.\d+)?\s*(?:miles?|mi\b)|\b20\d\d[-/]\d\d[-/]\d\d/g,' ');
  const found = [];
  for (const m of clean.matchAll(/(?:^|[ ,:→\t(–—])(?:\d{1,5}(?:-\d+)?[a-z]?)\s+(?:[\p{L}0-9.'-]{1,26}\s+){1,5}[a-z]{2,9}\b/giu)) {
    const value = m[0].replace(/^[^\d]+/,'');
    const suffix = roadEnd.exec(value);
    if (!suffix || !suffix.index) continue;
    const start = m.index + m[0].length - value.length;
    const end = start + suffix.index + suffix[0].length;
    const unit = clean.slice(end,end+40).match(/^\.?\s*,?\s*(?:suite\.?|ste\.?|unit|room|rm\.?|#)\s*#?\s*[a-z\d][a-z\d-]{0,11}\b/i);
    const address = clean.slice(start, end+(unit?.[0].length ?? 0));
    if (addressParts(address)) found.push(address.trim());
  }
  return found;
}

const tableKeys = /^(?:address|phone|city|town|contact|practice|office|employer|posted|location|worksite|distance|pay|advertised compensation|compensation|benefits?|guarantee|schedule|employment|patient (?:base|flow)|mentorship|license|new graduates?|summer 20\d\d|eligibility|start(?: date)?|status|source|job id)$/i;
function columns(text) {
  const cells = text.split(/\t+/).map(s=>s.trim());
  if (cells.length>1) return cells;
  const match = text.match(/^([^:]{2,30}):\s+(.+)$/);
  return match && tableKeys.test(match[1]) ? [match[1],match[2]] : [];
}

function summarizeRole(card) {
  const lines = card.content.map(line=>line.text).filter(Boolean);
  const fields = new Map();
  const observations = [], questions = [], changes = [];
  const links = uniq(card.links.concat(card.content.flatMap(row=>row.links)));
  let inQuestions = false, beforeAfter = false;
  for (const text of lines) {
    if (/^(?:what i.d ask|questions? (?:to |for )|ask (?:about|whether)|next steps?:|what to ask)/i.test(text)) {
      inQuestions = true;
      if (/\?$/.test(text)) questions.push(text);
      continue;
    }
    if (inQuestions && /\?$/.test(text)) { questions.push(text); continue; }
    const cols = columns(text);
    if (/^previously\t/i.test(text)) { beforeAfter=true; continue; }
    if (cols.length===2 && tableKeys.test(cols[0])) {
      fields.set(normalize(cols[0]), cols[1]);
      beforeAfter=false;
    } else if (beforeAfter && cols.length===2) changes.push({before:cols[0],after:cols[1]});
    else if (text.includes('→')) {
      const [before,after] = text.split('→');
      changes.push({before:before.trim(),after:after.trim()});
    } else beforeAfter=false;
    // Exclude personal advice, correspondence and narrative about the applicant.
    if (/^(?:my (?:take|assessment|recommendation)|why I|I (?:checked|verified)|give your |use your |contact Dr\.|ask |hi\b|thanks\b|open .*email|you (?:reported|said)|your (?:cv|résumé|recruiter)|practice website\b|view the job|detail\t|original listing|[-:|\t ]+$)/i.test(text)) continue;
    if (/\b(?:existing |established )?(?:recruiting |recruiter )?(?:contact|connection) (?:through|with)|your (?:existing )?recruiter|application (?:submitted|sent) (?:by |on )?you/i.test(text)) continue;
    if (!inQuestions || cols.length) observations.push(text.slice(0,700));
  }
  const body = observations.join('\n');
  const names = card.title.split(/\s+[–—-]\s+|,\s+/);
  const title = names.shift().trim();
  const area = names.join(', ') || fields.get('city') || fields.get('location') || '';
  const places = uniq([fields.get('address'),fields.get('worksite'),...observations.flatMap(streetAddresses)]);
  const tel = fields.get('phone') || body.match(phonePattern)?.[1] || '';
  const req = (card.content.map(v=>v.text).join(' ').match(/\b(?:requisition(?: number)?|req(?:uisition)?\.?|job id)\s*[:#]?\s*((?=[a-z\d-]*\d)[a-z\d-]{4,36})\b/i)?.[1]
    || fields.get('job id') || '').toUpperCase();
  const access = /age-based warning|likely filled|over \d+ days old/i.test(body) ? 'stale_warning'
    : /(?:advertisement|ad|posting|application (?:route|link)) (?:has )?expired|expired (?:ad|copy)/i.test(body) ? 'listing_expired'
    : /(?:application|apply)(?: (?:link|button|route))? (?:enabled|available|verified)/i.test(body) ? 'application_reported'
    : 'unconfirmed';
  const graduation = /(?:explicit(?:ly)? (?:recruiting|accepts?|names?|welcomes?)|recruiting|seeking|inviting) (?:the )?(?:class of )?20\d\d|\bClass of 20\d\d (?:recruiting|welcome|encouraged)/i.test(body)
    && !/(?:does not|doesn.t|no|not|without) (?:explicit(?:ly)? )?(?:recruit|name|accept|seek)|class of 20\d\d (?:unconfirmed|unknown)/i.test(body)
    ? body.match(/(?:class of |recruiting (?:the )?)(20\d\d)/i)?.[1] || null : null;
  const graduates = /(?:no |not |without )(?:explicit )?(?:new[- ]grad|accept|welcom)|new[- ]grad(?:uates?)? (?:acceptance |eligibility )?(?:is |remains? )?(?:unspecified|unknown|unclear|unconfirmed|unresolved)/i.test(body) ? 'unknown'
    : /(?:new|recent)[- ]grad(?:uate)?s? (?:are |explicitly )?(?:welcom|encouraged|may apply|eligible|accepted)|(?:welcomes?|encourages?|accepts?) (?:new|recent)[- ]grad/i.test(body) ? 'welcomed'
    : /(?:students|fourth[- ]year students) may apply/i.test(body) ? 'students_may_apply' : 'unknown';
  const value = (...keys) => keys.map(k=>fields.get(k)).find(Boolean) ?? '';
  const mention = rx => observations.find(s=>rx.test(s))?.replace(/^\w[^\t]{0,25}\t/,'') || '';
  const startNote = mention(/\bsummer 20\d\d|start (?:date|timing)|\b20\d\d (?:start|acceptance)|graduation.year/i);
  const start = value('start date','start') || startNote;
  const confirmation = /\b(?:employer confirmed|agreed|confirmed) (?:a |the )?(?:summer )?20\d\d start\b/i.test(start)
    && !/no |not |unconfirmed|unknown|unresolved|unspecified/i.test(start);
  const role = {title,area,change:card.change,addresses:places,phone:digits(tel).length===10?digits(tel):'',
    requisition:req,links,access,graduation,graduates,start,confirmedStart:confirmation,
    posted:value('posted') || mention(/^posted\b/i),schedule:value('schedule') || mention(/\b(?:Monday|days? (?:per |a )?week|days weekly|weekdays?|part[- ]time|full[- ]time)\b/i),
    pay:value('advertised compensation','compensation','pay') || mention(/\$.*\/(?:day|year|hour)|\b\d+(?:\.\d+)?% of (?:collections|production)|guaranteed salary/i),
    guarantee:value('guarantee') || mention(/\b(?:daily (?:guarantee|minimum)|guarantee(?:d)? (?:salary|rate)|ramp.up guarantee|guarantee unconfirmed|floor)\b/i),
    workload:value('patient flow','patient base') || mention(/patient (?:base|flow)|new.patient opportunities|patients (?:a|per) (?:day|month)/i),
    mentor:value('mentorship') || mention(/mentorship|mentoring|mentors? on.site|dentists working alongside/i),
    ownership:mention(/buy[ -]?in|equity (?:option|path)|path to (?:ownership|partnership)/i),
    evidence:observations.slice(0,45),edits:changes,questions:questions.slice(0,10)};
  return role;
}

function readCounts(report, text) {
  const set = (key, value) => {
    if (value==null) return;
    const n = number(value);
    if (report.counts[key] != null && report.counts[key] !== n) report.warnings.push('Different totals were reported for '+key+'.');
    else report.counts[key]=n;
  };
  set('monitored', text.match(/^total monitored\s+([\d,]+)/i)?.[1] ??
    text.match(/(?:^|\bof |showing )([\d,]+) (?:monitored (?:employment )?(?:positions|roles|opportunities)|tracked jobs)/i)?.[1] ??
    text.match(/^[\d,]+ of ([\d,]+) accounted for/i)?.[1]);
  set('describedChanges',text.match(/^\d+ of ([\d,]+) (?:employment )?changes/i)?.[1]);
  set('class2027',text.match(/\b(\d+) (?:roles )?explicit(?:ly)? (?:class of 2027|(?:name|recruiting) (?:your graduating class|(?:the )?2027))/i)?.[1]);
  const numeric = text.match(/^(.*?)\s+([0-9][\d,]*)(?:\/([0-9][\d,]*))?\s*$/);
  if (!numeric) return;
  const label = normalize(numeric[1]);
  for (const [field,pattern] of [
    ['posted',/^newly posted/],['discovered',/^older .*(?:found|discovered)/],['changed',/^material/],
    ['reopened',/^reopened/],['closedReported',/^confirmed closed/],['unchanged',/^(?:unchanged|compared and unchanged)/],
    ['unresolved',/^(?:other unresolved|earlier information carried)/],['attempted',/^(?:registered )?sources attempted/],
    ['checked',/^successfully checked/],['partial',/^partially checked/],['blocked',/^blocked or unresolved/],
  ]) if (pattern.test(label)) set(field,numeric[2]);
}

function parseDay(chunks, date, includeFollowUps) {
  const report = {date,changes:[],featured:[],followUps:[],index:[],coverage:[],counts:{},warnings:[]};
  let group='',card=null,category='',followTable=false,context='';
  function finish() {
    if (!card) return;
    if (group==='private') {
      if (includeFollowUps) {
        const state=card.content.map(r=>r.text).find(s=>/^status:/i.test(s)) || '';
        report.followUps.push({label:card.title,reported:state.replace(/^status:\s*/i,''),next:''});
      }
    } else if (group==='changes' || group==='featured') {
      report[group].push(summarizeRole(card));
    }
    card=null;
  }
  const hasSections = chunks.some(item=>section(item.text)==='changes');
  for (const item of chunks) {
    const {text,links} = item;
    const headingGroup = section(text);
    if (headingGroup) {finish();group=headingGroup;category='';followTable=false;continue;}
    if (group==='end') continue;
    if (group && group!=='private') readCounts(report,text);
    if (group==='coverage') {
      if (text && /partial|blocked|restricted|unresolved|incomplete|successfully checked|attempted|unavailable|inaccessible/i.test(text))
        report.coverage.push(text.slice(0,600));
      continue;
    }
    if (group==='index') {
      if (!text) continue;
      const header=text.match(/^(.+?)\s*[·•]\s*(\d+)\s*\/\s*(\d+)/);
      if (header) {category=header[1];context='';if(!/parked/i.test(category)) continue;}
      if (/^(?:explicit class of|other recruiting evidence)/i.test(text)) {context=text;continue;}
      if (!category || (!/[:—–\t]/.test(text) && !links.length)) continue;
      if (/^\d+ of \d+|featured above|other \d+ are|^all except/i.test(text)) continue;
      const status = /parked/.test(category.toLowerCase()) ? 'parked' : /expired/i.test(category) ? 'expired_or_uncertain'
        : /†|‡|\b(?:copy|unverified|unconfirmed|unresolved|indexed advertisement|secondary)\b/i.test(text) ? 'limited' : 'listed';
      const label=includeFollowUps ? text : text
        .replace(/\s+\/\s+[A-Z][a-z]+(?=\s+[—–]\s+(?:Chicagoland|area|regional))/g,'')
        .replace(/[A-Z][a-z]+[’']s lead,?\s*/g,'');
      report.index.push({category,context,status,text:label.slice(0,900),links});
      continue;
    }
    if (group==='private') {
      if (!includeFollowUps) continue;
      if (/^contact\t/i.test(text)) {finish();followTable=true;continue;}
      if (followTable && text.includes('\t')) {
        const [label,reported,next]=text.split(/\t+/);
        if (label && reported && next) report.followUps.push({label:label.slice(0,160),reported:reported.slice(0,350),next:next.slice(0,300)});
        continue;
      }
      followTable=false;
    }
    if (group==='summary') continue;
    const head = heading(text,group);
    if (head && (group || !hasSections && /^(?:new|updated|changed|reopened|expired)\b/i.test(marker(text).title))) {
      finish();
      if (!group) group='changes';
      card={...head,links,content:[]};
    } else if (card && card.content.length<100) card.content.push(item);
  }
  finish();
  const n=report.counts;
  if (n.describedChanges!=null && report.changes.length!==n.describedChanges)
    report.warnings.push('Only '+report.changes.length+' change cards parsed for '+n.describedChanges+' reported changes. Review the source.');
  if (n.monitored!=null && n.monitored>report.changes.length+report.featured.length)
    report.warnings.push('The reported total includes roles without individual cards. Grouped index lines are leads.');
  if (!date) report.warnings.push('No reliable briefing date. Set a date before saving history.');
  if (report.coverage.length || n.blocked>0 || n.partial>0)
    report.warnings.push('Coverage has limits. A missing listing never closes a role.');
  report.warnings = uniq(report.warnings);
  return report;
}

/** Accept pasted plain text or Markdown. Never retain the full document or unrelated chat. */
export function parseBriefing(text, {date=null, includeFollowUps=false}={}) {
  if (typeof text !== 'string' || text.length > MAX_LENGTH) throw new RangeError('Use a briefing of up to 2 million characters.');
  if (date!=null && (!/^\d{4}-\d\d-\d\d$/.test(date) || dateOf(date)!==date)) throw new RangeError('Choose a valid date.');
  const raw=linesOf(text);
  if (raw.length>MAX_LINES || raw.some(t=>t.length>12_000)) throw new RangeError('Use a plain-text or Markdown briefing, split into shorter lines.');
  const days=[], warnings=[];
  let active={date,rows:[]};
  function flush() {
    if (!active.rows.length) return;
    const day=parseDay(active.rows,active.date,includeFollowUps);
    if (day.changes.length || day.featured.length || day.index.length || day.counts.monitored!=null || day.followUps.length) days.push(day);
    else if (active.rows.some(r=>section(r.text)==='changes')) warnings.push('A changes section had no recognized cards.');
  }
  for (const line of raw) {
    if (!line.trim()) continue;
    const row=lineParts(line);
    const day=dateOf(row.text);
    if (day) {flush();active={date:day,rows:[]};}
    else if (row.text || row.links.length) active.rows.push(row);
  }
  flush();
  if (!days.length) warnings.push('No individual roles or employment index recognized. Paste the dated briefing with headings.');
  return {version:BRIEF_VERSION,reports:days,warnings};
}

const NO_IDENTITY = /^(?:(?:the|a|il|llc|pc|ltd|dental|dentist|dentistry|care|office|gp|clinic|group|smile|smiles|general|studio|center|family|private|practice|associates|partners|dds|dmd|sc|services|associates) *)+$/;
function namesOf(raw) {
  const set = new Set();
  for (const part of [raw,raw.split(/\s+(?:[-–—|]|at)\s+|\s*\(/)[0]]) {
    const name=normalize(part).replace(/^the /,'').replace(/(?: (?:ltd|llc|pllc|pc|sc|inc))+$/,'');
    if (name.length>3 && !NO_IDENTITY.test(name)) set.add(compact(name));
  }
  return [...set];
}
function asOffices(rows) {
  if (!Array.isArray(rows)) throw new TypeError('Provide visible directory rows or offices from the tracker.');
  return rows.map(row=>{
    const name=row.practice_name || row.name || '';
    const id=row.location_id || row.id;
    if (typeof id!=='string'||!id||!name) throw new TypeError('Each office needs an identifier and a name.');
    const office={id,name,address:row.address || '',city:row.city || '',zip:row.zip || '',phone:row.phone || '',
      website:publicJobUrl(row.website),notes:row.profile?.notes ?? row.notes ?? []};
    const associations=office.notes.filter(n=>n.kind==='affiliation').map(n=>normalize(n.text));
    return {office,names:namesOf(name),site:addressParts(office.address),city:compact(office.city),tel:digits(office.phone),associations};
  });
}
function matchAddress(a,b,office) {
  if (!a||!b) return 'none';
  if (a.house!==b.house || a.street!==b.street ||
      (a.type && b.type && a.type!==b.type) ||
      (a.direction && b.direction && a.direction!==b.direction)) return 'different_street';
  if (a.units.length>1 || b.units.length>1) {
    // A mall unit and suite can denote the same office. Require a single office-specific
    // direction note that explicitly lists every identifier, plus the directory unit itself.
    const common=b.unit && a.units.includes(b.unit);
    const all=uniq([...a.units,...b.units]);
    if (common && office?.notes.some(n=>{
      if (n.scope!=='office' || n.kind!=='care') return false;
      const stated=[...n.text.matchAll(new RegExp(suiteRe.source,'gi'))].map(m=>compact(m[1]));
      return all.every(u=>stated.includes(u));
    })) return 'suite';
    return 'different_suite';
  }
  if (a.unit && b.unit) return a.unit===b.unit ? 'suite' : 'different_suite';
  if (a.unit && !b.unit) return 'unit_missing';
  return 'street';
}
function isOtherState(area) {
  return /\b(?:Indiana|Michigan|Wisconsin|Iowa|Ohio|Missouri)\b|(?:,\s*|\s)(?:IN|WI|MI|IA|OH|MO)\b/.test(area);
}
function scoreRole(role, lookup) {
  const {title,area} = role;
  const addresses=role.addresses.map(addressParts).filter(Boolean);
  const places=area.split(/\s*[/;,]\s*/).map(s=>compact(s.replace(/\b(?:IL|Illinois)\s*$/i,''))).filter(Boolean);
  const titles=namesOf(title);
  const brand=normalize(title);
  const outOfScope=isOtherState(area) || Boolean(role.state && role.state!=='IL');
  const multi=role.assignment==='multiple' || addresses.length>1 || (/[/;]/.test(area) && !addresses.length)
    || /\b(?:multiple (?:assignments|sites|locations)|rotating sites|both offices as possible|two clinic settings)\b/i.test(role.evidence.join(' '));
  const current = role.evidence.map(s=>role.edits?.find(m=>m.before && s.startsWith(m.before))?.after || s).join('\n');
  const confidential=role.assignment==='uncertain' || /\b(?:confidential|unassigned|undisclosed|unidentified)\b/i.test(title+' '+area) ||
    /(?:exact (?:office|location|address)|assignment|worksite)[^.!?\n]{0,87}(?:confidential|unconfirmed|unknown|unresolved|unclear|unverified)/i.test(current);
  const employer=normalize(role.employer);
  const parentName=employer.replace(/(?: (?:associates|llc|ltd|pllc|inc|pc))+$/,'');
  const officeLabel=brand.match(/^(.{4,36}) (?:office|location)$/)?.[1];
  const candidates=[];
  for (const {office,names,site,city,tel,associations} of lookup) {
    const branchAlias=officeLabel && parentName.length>=6 && !NO_IDENTITY.test(parentName) &&
      names.includes(compact(parentName)) && normalize(office.name).split(' ').includes(officeLabel) &&
      addresses.some(a=>['suite','street'].includes(matchAddress(a,site,office)));
    const sameName=branchAlias || titles.some(t=>names.includes(t));
    const samePhone=role.phone && tel===role.phone;
    const phoneConflict=Boolean(tel && role.phone && !samePhone);
    const matches=addresses.map(a=>matchAddress(a,site,office));
    const addr=['suite','street','unit_missing','different_suite','different_street'].find(a=>matches.includes(a)) || 'none';
    const sameHouse=addr==='suite'||addr==='street'||addr==='unit_missing';
    const employerMatch=Boolean(employer.length>=6 && !NO_IDENTITY.test(employer) && sameHouse &&
      associations.some(text=>(' '+text+' ').includes(' '+employer+' ')));
    const affiliationMention=Boolean(!sameName && (employerMatch || (titles.length && brand.length>=6 &&
      associations.some(text=>(' '+text+' ').includes(' '+brand+' ')))));
    if (!sameName && !samePhone && !sameHouse && !affiliationMention) continue;
    const branch=places.some(p=>city===p || (p.length>=4 && normalize(office.name).endsWith(' '+normalize(area))));
    const affiliated=sameHouse && affiliationMention;
    const why=[],flags=[];
    if (sameName) why.push(branchAlias?'employer and branch':'name');
    if (samePhone) why.push('phone');
    if (affiliationMention) why.push('affiliation mentioned');
    if (affiliationMention && !sameHouse) flags.push('group link only');
    if (branch) why.push('city or branch');
    if (sameHouse) why.push(addr==='suite'?'street and suite':'street');
    if (addr==='unit_missing') flags.push('suite missing in directory');
    if (addr==='different_suite') flags.push('different suite');
    if (addr==='different_street') flags.push('different address');
    if (phoneConflict) flags.push('other phone');
    if (role.zip && office.zip && role.zip!==office.zip) flags.push('different ZIP');
    if (role.addresses.length && addresses.length!==role.addresses.length) flags.push('unparsed street');
    if (!branch && places.length) flags.push('area unconfirmed');
    if (!sameName && !affiliated) flags.push('name unconfirmed');
    if (confidential) flags.push('assignment unresolved');
    if (multi) flags.push('multiple possible sites');
    if (outOfScope) flags.push('outside Illinois');
    if (outOfScope && !sameHouse && !samePhone) continue;
    const strong=Boolean(!flags.length && (sameName||affiliated) && (sameHouse||samePhone));
    const likely=Boolean(!flags.length && sameName && branch && !addresses.length);
    const rank=Number(strong)*100+Number(likely)*60+Number(sameHouse)*33+Number(samePhone)*22
      +Number(sameName)*11+Number(affiliated)*8+Number(branch)*6+Number(addr==='suite')*5-flags.length*2;
    candidates.push({id:office.id,name:office.name,address:office.address,city:office.city,zip:office.zip,why,flags,rank,strong,likely});
  }
  candidates.sort((a,b)=>b.rank-a.rank||a.id.localeCompare(b.id));
  const top=candidates[0];
  const only=top && !candidates.slice(1).some(c=>c.strong || (!top.strong && c.likely));
  const status=multi?'multiple_sites':outOfScope?'outside_illinois':confidential?'unresolved'
    :only && top.strong?'matched':only && top.likely?'probable':top?'review':'unmatched';
  return {status,officeId:status==='matched'?top.id:null,likelyId:status==='probable'?top.id:null,
    outsideIllinois:outOfScope,candidateCount:candidates.length,
    candidates:candidates.slice(0,5).map(({rank,strong,likely,...x})=>x)};
}

export function matchRole(role, visible) {
  return scoreRole(role,asOffices(visible));
}

export function matchBatch(roles, visible) {
  const lookup=asOffices(visible);
  return roles.map(role=>scoreRole(role,lookup));
}

const observationKeys=['title','area','addresses','phone','requisition','links','access','graduation','graduates','start','confirmedStart',
  'posted','schedule','pay','guarantee','workload','mentor','ownership','evidence','edits','questions'];
const comparable=['schedule','pay','guarantee','workload','start','access','graduates','graduation','mentor','ownership'];
const PRIMARY_KEY = /\/(?:jobs?|positions?|requisitions?|openings?|apply)\/(?:details\/)?[^/?]{3,}|[?&](?:jk|jobid|job_id|jobnumber)=/i;
function anchor(role) {
  return role.requisition ? 'req:'+compact(role.requisition) : role.links.find(link=>PRIMARY_KEY.test(link)) || '';
}
function keyFor(role) {
  if (role.trackerId) return 'scanner:'+role.trackerId;
  const ref=anchor(role);
  const key=compact(role.title)+':'+compact(role.area);
  // No derived pin for a confidential recruiter or a multi-office ad.
  if (ref) return key+':'+ref;
  return key+':'+(role.addresses.map(compact).join('-')||'unassigned');
}
function sameLead(current, prior) {
  if (current.trackerId && prior.trackerId) return current.trackerId===prior.trackerId;
  const a=anchor(current), b=anchor(prior);
  if (a && b) {
    if (a!==b) return false;
    if (current.match.officeId && prior.match.officeId) return current.match.officeId===prior.match.officeId;
    return a.startsWith('https:') || compact(current.title)===compact(prior.title);
  }
  const names=compact(current.title)===compact(prior.title) && compact(current.area)===compact(prior.area);
  if (names && current.match.officeId && prior.match.officeId && current.match.officeId!==prior.match.officeId) return false;
  if (current.match.officeId && current.match.officeId===prior.match.officeId &&
      (!current.trackerId && !prior.trackerId || compact(current.title)===compact(prior.title))) return true;
  if (!names) return false;
  if (current.addresses.length && prior.addresses.length) {
    return current.addresses.length===prior.addresses.length && current.addresses.every(address=>
      prior.addresses.some(old=>['street','suite'].includes(matchAddress(addressParts(address),addressParts(old)))));
  }
  return !current.match.outsideIllinois && !['multiple_sites','unresolved'].includes(current.match.status) &&
    !['unresolved','multiple_sites'].includes(prior.match.status);
}
function differences(now,then) {
  if (!then) return [];
  const changed=[];
  for (const key of comparable) {
    const a=now[key],b=then[key];
    if (!a || !b || a===b || [a,b].some(x=>['unknown','unconfirmed'].includes(x))) continue;
    // Word changes can be editorial. Show the pair instead of deciding the employer changed a term.
    if (normalize(a)!==normalize(b)) changed.push({field:key,previous:b,reported:a});
  }
  return changed;
}

function nextChecks(role, office) {
  const checks=[];
  if (role.access==='stale_warning'||role.access==='listing_expired'||role.change==='closed_reported')
    checks.push('Check with the employer before pursuing this role. The status of a listing and the vacancy can differ.');
  if (!role.match.officeId) checks.push(role.match.status==='multiple_sites'
    ? 'Confirm the assigned sites and rotation before comparing commutes.' : 'Confirm the practice and exact worksite.');
  if (role.match.outsideIllinois) checks.push('Check the location and licensing requirements for the other state.');
  if (role.requisition) checks.push('Check for an existing application or recruiter conversation under '+role.requisition+'.');
  if (!role.confirmedStart) checks.push('Would you consider a May 2027 graduate starting after licensure this summer?');
  if (role.graduates!=='welcomed' && role.graduation!=='2027') checks.push('Does the position require prior experience?');
  if (role.mentor && !/^(?:unknown|unspecified|unconfirmed)$/i.test(role.mentor)) checks.push('How often would the mentoring dentist work alongside me at this location?');
  else checks.push('Who would work with me on site during my first months?');
  if (role.guarantee || role.pay) checks.push('What is guaranteed, for how long, and how are lab fees and adjustments handled?');
  if (role.ownership) checks.push('Is there a written buy-in path, timeline and valuation method?');
  if (office?.notes.some(n=>n.kind==='contact')) checks.unshift('Read the office contact caution before visiting.');
  return checks;
}

function directoryOverlap(role,office) {
  if (!office) return 'unresolved';
  const work=office.notes.find(n=>n.kind==='work');
  if (!work) return 'no_role_evidence';
  if (!work.tags?.includes('dentist_role')) return work.tags?.includes('careers') ? 'careers_only' : 'other_work_evidence';
  const url=publicJobUrl(work.link);
  if (url && role.links.includes(url)) return 'same_source';
  if (role.requisition && [url,work.text].some(value=>value && value.split(/[^\w-]+/).some(part=>part.toUpperCase()===role.requisition)))
    return 'same_requisition';
  return 'role_at_office';
}

function safeAction(value) {
  const stage=['saved','contacted','applied','interviewing','hold','passed','closed'].includes(value?.stage)?value.stage:'review';
  const nextDate=typeof value?.nextDate==='string' && /^20\d\d-\d\d-\d\d$/.test(value.nextDate) &&
    dateOf(value.nextDate)===value.nextDate?value.nextDate:null;
  return {stage,nextDate,note:typeof value?.note==='string'?value.note.slice(0,1200):'',
    choice:typeof value?.choice==='string'?value.choice.slice(0,600):''};
}

export function officeChoice(office) {
  return JSON.stringify([office.id || office.location_id,office.name || office.practice_name,office.address || '',office.city || '',office.zip || '']);
}

function combineReports(incoming,old) {
  const combined=[];
  const seen=new Set();
  for (const item of [...old,...incoming]) {
    if (!item || (item.date!=null && (!/^20\d\d-\d\d-\d\d$/.test(item.date) || dateOf(item.date)!==item.date))
        || !['changes','featured','index','coverage','followUps','warnings'].every(k=>Array.isArray(item[k])))
      throw new TypeError('Invalid private report. Use a tracker export or paste the original briefing.');
    const digest=JSON.stringify(item);
    if (seen.has(digest)) continue;
    seen.add(digest);
    combined.push(item);
  }
  return combined.sort((a,b)=>(a.date || '9999').localeCompare(b.date || '9999') ||
    (a.scanner?.revision??-1)-(b.scanner?.revision??-1));
}

/** Replay dated observations in order. A day that omits a role never removes it.
 * prior accepts a previous return value or its state. No source text is sent anywhere.
 */
export function compareBriefings(parsed,visible,prior={}) {
  const state=prior.state ?? prior;
  if (state.version!=null && state.version!==BRIEF_VERSION) throw new RangeError('Unknown tracker version.');
  const incoming=Array.isArray(parsed)?parsed:parsed.reports;
  const reports=combineReports(incoming,state.reports||[]);
  const lookup=asOffices(visible);
  const offices=new Map(lookup.map(x=>[x.office.id,x.office]));
  if (offices.size!==lookup.length) throw new Error('Office identifiers must be unique.');
  const records=[];
  const keys=new Set(),seen=new Set(),byTrackerId=new Map(),matchCache=new Map();
  const warnings=[...(parsed.warnings||[])];
  for (const report of reports) {
    const {date}=report;
    for (const role of [...report.changes,...report.featured,...(report.parked||[])]) {
      const signature=JSON.stringify([date,report.scanner?.revision,role.trackerId,role.change,...observationKeys.map(k=>role[k])]);
      if (seen.has(signature)) continue;
      seen.add(signature);
      const matchKey=JSON.stringify([role.title,role.area,role.addresses,role.phone,role.assignment,role.zip,role.state,
        role.employer,role.evidence,role.edits]);
      if (!matchCache.has(matchKey)) matchCache.set(matchKey,scoreRole(role,lookup));
      const match=matchCache.get(matchKey);
      const office=offices.get(match.officeId);
      const current={...role,date,match};
      const exact=byTrackerId.get(role.trackerId);
      const candidates=exact?[exact]:records.filter(r=>sameLead(current,r.latest) &&
        (r.latest.date!==date || (anchor(current) && anchor(current)===anchor(r.latest))
          || (Boolean(current.trackerId)!==Boolean(r.latest.trackerId) && current.match.officeId &&
              current.match.officeId===r.latest.match.officeId)
          || (r.latest.change==='featured')!==(current.change==='featured')));
      const previous=candidates.length===1 && date && candidates[0].latest.date ? candidates[0] : null;
      const edits=differences(current,previous?.latest);
      const overlap=directoryOverlap(current,office);
      const checks=nextChecks(current,office);
      const activity=role.parked ? 'parked' : role.change==='featured' ? 'shortlist' :
        role.change==='closed_reported' ? 'reported_closed' :
        ['listing_expired','stale_warning'].includes(role.access) ? 'check_listing' :
        role.change==='unresolved' ? 'needs_check' :
        role.change==='changed' ? 'review_change' :
        role.change==='unchanged' ? 'unchanged' :
        ['same_source','same_requisition'].includes(overlap) ? 'known_ad' :
        role.change==='reopened' ? 'reported_reopening' :
        role.change==='posted' ? (previous?'repeat':'new_post') :
        role.change==='discovered' ? 'first_seen' : 'review_change';
      Object.assign(current,{differences:edits,overlap,checks,activity});
      if (previous) {
        previous.history.push(current);
        if (role.trackerId) {
          byTrackerId.set(role.trackerId,previous);
          if (!previous.id.startsWith('scanner:')) {
            previous.oldId=previous.id;previous.id=keyFor(role);keys.add(previous.id);
          }
        }
        // A listing change has precedence over a featured recap from the same day.
        if (previous.latest.date!==date || role.change!=='featured') previous.latest=current;
        continue;
      }
      const key=keyFor(role);
      let id=key,n=1;
      while (keys.has(id)) id=key+'~'+(++n);
      keys.add(id);
      const rec={id,latest:current,history:[current]};
      if (role.trackerId) byTrackerId.set(role.trackerId,rec);
      records.push(rec);
    }
  }
  const day=reports.at(-1)?.date ?? null;
  const latestReport=reports.at(-1);
  const roster=latestReport?.scanner?new Set(latestReport.changes.map(r=>r.trackerId)):null;
  const actions={};
  for (const record of records) {
    const {latest,id}=record;
    const priorId=record.oldId && !Object.hasOwn(state.actions||{},id)?record.oldId:id;
    record.action=safeAction(state.actions?.[priorId]);
    const wanted=record.action.choice;
    const chosen=wanted && latest.match.candidates.find(c=>officeChoice(c)===wanted);
    if (chosen) {
      latest.match={...latest.match,status:'selected',officeId:chosen.id};
    } else if (wanted) {
      latest.match={...latest.match,status:'review',officeId:null};
      if (wanted!=='unassigned') warnings.push('An office changed since selection. Check the location for '+latest.title+'.');
    }
    record.office=offices.get(latest.match.officeId) || null;
    latest.overlap=directoryOverlap(latest,record.office);
    latest.checks=nextChecks(latest,record.office);
    if (state.actions && Object.hasOwn(state.actions,priorId)) actions[id]=record.action;
    record.parked=Boolean(latest.parked);
    record.current=latest.date===day && !record.parked && (!roster||roster.has(latest.trackerId));
    record.previousDates=uniq([...record.history.map(item=>item.date),...(latest.trail||[]).map(t=>t.date)])
      .filter(date=>date!==latest.date).sort();
  }
  const current=records.filter(r=>r.current);
  if (reports.some(r=>r.date==null)) warnings.push('Undated observations require review before combining with dated history.');
  return {version:BRIEF_VERSION,day,records,warnings:uniq(warnings),
    summary:{current:current.length,older:records.filter(r=>!r.current&&!r.parked).length,parked:records.filter(r=>r.parked).length,
      matched:current.filter(r=>r.office).length,
      probable:current.filter(r=>r.latest.match.status==='probable').length,repeat:current.filter(r=>r.previousDates.length).length},
    state:{version:BRIEF_VERSION,reports,actions}};
}
