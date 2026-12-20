// Read the downloadable private state. This module never writes a public feed.
import { BRIEF_VERSION, parseBriefing, publicJobUrl, matchBatch } from './index.mjs';

export const MAX_SCANNER_BYTES=96_000_000;
const CHANGE_TYPES=new Map(Object.entries({
  newly_posted:'posted',newly_discovered:'discovered',materially_changed:'changed',reopened:'reopened',
  closed:'closed_reported',unresolved:'unresolved',unchanged:'unchanged',refreshed:'refreshed',
}));
const scalar=(value,max=450)=>(typeof value==='string'||Number.isFinite(value))?String(value)
  .replace(/(?:https?:\/\/|mailto:)\S+|\S+@\S+|\b(?:Bearer|password|secret|token)\s*[:= ]\s*\S+/gi,'')
  .replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g,' ').replace(/\s+/g,' ').trim().slice(0,max):'';
const values=v=>Array.isArray(v)?v:[];
const only=xs=>[...new Set(xs.filter(Boolean))];
const plain=x=>x!=null && typeof x==='object' && !Array.isArray(x);
const itemID=(id,prefix)=>typeof id==='string' && id.length<=90 && /^[a-zA-Z0-9_-]+$/.test(id) &&
  (Array.isArray(prefix)?prefix:[prefix]).some(p=>id.startsWith(p+'-') && id.length>p.length+1);
const num=x=>Number.isSafeInteger(x) && x>=0 && x<=1_000_000?x:null;
const miles=x=>Number.isFinite(x)&&x>=0&&x<=1000?x:null;
const datePart=x=>{
  const day=typeof x==='string'?x.slice(0,10):'';
  const time=Date.parse(day+'T00:00:00Z');
  return /^20\d\d-\d\d-\d\d$/.test(day) && Number.isFinite(time) && new Date(time).toISOString().slice(0,10)===day?day:null;
};
function uniqueIndex(list, key, prefix, label, limit=3000) {
  if (!Array.isArray(list) || list.length>limit) throw new Error('Missing or oversized '+label+' list.');
  const result=new Map();
  for (const row of list) {
    const id=plain(row)?row[key]:null;
    if (!itemID(id,prefix) || result.has(id)) throw new Error('Invalid or duplicate ID in '+label+'.');
    result.set(id,row);
  }
  return result;
}
function observationStatus(detail) {
  if (!detail) return 'missing';
  if (detail.status==='secondary') return 'secondary';
  if (detail.status==='detail' && detail.detail_confirmed!==false) return 'detail';
  if (detail.status==='expired') return 'expired';
  return 'unavailable';
}
function expiredAt(detail) {
  return detail?.application_expired_here===true || detail?.status==='expired';
}

// Retain the scan trail without applying today's salary, eligibility or status to earlier dates.
function observations(runs, active) {
  const out=new Map();
  for (const run of runs.slice(-31)) {
    const date=datePart(run.checked_at);
    if (!date) continue;
    for (const detail of values(run.detail_observations).slice(0,3000)) {
      const id=detail?.opportunity_id;
      if (!active.has(id)) continue;
      if (!out.has(id)) out.set(id,[]);
      out.get(id).push({date,status:observationStatus(detail),expired:expiredAt(detail),
        change:CHANGE_TYPES.get(detail.changes) || 'unknown'});
    }
  }
  return out;
}
function roleFrom(job,detail,trail,parked) {
  const text=(k,n)=>scalar(job[k],n);
  const employer=text('employer_name',180),title=text('practice_brand',180)||employer;
  if (!title) throw new Error('An opportunity has no practice or employer name.');
  const state=text('state',16),city=text('city',160),area=[city,state==='IL'?'':state].filter(Boolean).join(', ');
  const address=text('street_address',250);
  const addresses=address?[address]:[];
  const ids=only(values(job.requisition_ids).slice(0,8).map(x=>scalar(x,90)));
  const links=only([job.primary_url,detail?.evidence_url,detail?.url,job.application_url,
    job.alternate_publication_url,...values(job.other_source_urls).slice(0,4)].map(publicJobUrl));
  const classNote=text('2027_status');
  const graduation=/^class of 2027 explicitly recruited\b/i.test(classNote)?'2027':null;
  const graduateNote=text('new_grad_status');
  const graduates=/^(?:explicitly (?:welcom|encouraged|accepts? (?:new|recent))|(?:new|recent) grad(?:uate)?s? (?:are )?(?:explicitly )?(?:welcom|may apply|accepted|encouraged)|explicit new graduates? welcome)/i.test(graduateNote)
    ?'welcomed':/^(?:current )?(?:dental |fourth.year )?students may apply/i.test(graduateNote)?'students_may_apply':'unknown';
  const sourceStatus=parked?'parked':observationStatus(detail);
  const change=parked?'parked':CHANGE_TYPES.get(detail?.changes) || 'unresolved';
  const applicationStatus=text('application_status');
  const access=expiredAt(detail)?'listing_expired':/age.based|likely filled|age warning/i.test(applicationStatus)?'stale_warning'
    :sourceStatus==='detail' && /(?:apply button|application control) visible/i.test(applicationStatus)?'application_reported':'unconfirmed';
  const assignment=job.multiple_sites===true || /IL\s*\/\s*IN/i.test(state)?'multiple':
    job.unknown_assigned_worksite===true || !state || !city || !address || /(?:[a-z]+\s*\/\s*[a-z]+|;)/i.test(city)?'uncertain':'reported';
  const loc=text('location_precision');
  const join=(...keys)=>only(keys.map(k=>text(k))).join(' · ');
  const start=join('start_timing','2027_status');
  const evidence=only([scalar(detail?.evidence,550),text('evidence_grade'),loc,applicationStatus,
    graduateNote,text('new_grad_evidence'),classNote,text('start_timing'),text('role_scope'),text('clinical_learning_scope'),
    text('support_staff_evidence'),text('mentor_on_site_unknowns'),text('preferred_experience'),text('license_required_when'),
    text('residency_requirement'),text('production_or_collections_percentage'),text('lab_deductions'),text('benefits'),
    text('bonus_terms'),text('compensation_unknowns'),text('travel_requirement'),text('unresolved_conflicts')]);
  return {trackerId:job.opportunity_id,employer,title,area,addresses,phone:'',state,zip:/^\d{5}$/.test(job.ZIP)?job.ZIP:'',
    assignment,locationEvidence:loc,sourceStatus,trail,roleName:text('canonical_title',180),miles:miles(job.radial_miles),
    parked,parkReason:parked?text('exclusion_reason')||text('current_fit_status')||'Outside this run’s monitored roster':'',
    change,requisition:ids[0]||'',requisitionIds:ids,links,graduation,graduates,graduateNote,classNote,
    start,confirmedStart:false,posted:text('posted_at_interpreted',90)||text('posted_at_raw',90),
    access,experience:text('required_experience'),schedule:join('employment_type','schedule_days','hours_per_week','shift_start_end'),
    pay:text('pay_text_verbatim_short'),guarantee:join('guaranteed_vs_potential','guarantee_duration','draw_terms'),
    workload:text('patient_flow_evidence'),mentor:text('mentor_evidence'),ownership:'',evidence,edits:[],questions:[]};
}

function practiceLeads(raw, known) {
  const offices=uniqueIndex(raw??[],'office_id',['O','DIR'],'practice directory',6000);
  return [...offices].map(([id,v])=>({id,name:scalar(v.name,180),city:scalar(v.city,160),
    address:scalar(v.address,240),state:scalar(v.state,16),miles:miles(v.radial_miles),
    url:publicJobUrl(v.url)||publicJobUrl(v.directory_or_contact_url),
    jobs:only(values(v.linked_job_ids).filter(k=>known.has(k))).slice(0,80),checked:datePart(v.last_checked_at)}));
}
function saleLeads(raw) {
  const leads=uniqueIndex(raw??[],'sale_id','SALE','sale opportunities');
  // Do not try to identify a seller by matching financial figures or geography to an office.
  return [...leads].map(([id,v])=>{
    const text=k=>scalar(v[k],230);
    return {id,title:text('listing_title'),area:only([text('city'),text('state')]).join(', '),
      kind:text('sale_view'),operating:v.sale_view==='Operating practice or conditional acquisition',
      status:text('availability_class')||text('public_status'),listed:text('listed_date'),checked:datePart(v.verified_at),
      asking:text('asking_price'),collections:text('collections'),period:text('financial_period'),
      operatories:text('operatories'),patients:text('active_patients'),transition:text('ownership_or_transition_terms'),
      link:publicJobUrl(v.primary_url)};
  });
}
function sourceSummary(raw,run) {
  const ids=new Set(values(run.employment_source_ids));
  const byId=new Map(values(raw).filter(x=>ids.has(x?.source_id)).map(x=>[x.source_id,x]));
  const checks=plain(run.employment_source_checks)?run.employment_source_checks:{};
  return [...ids].filter(id=>itemID(id,'S')).map(id=>{
    const row=checks[id]??{},source=byId.get(id);
    return {id,name:scalar(source?.name,160),status:scalar(row.st||row.current_run_status||row.check_status,60)||'Unknown'};
  });
}

/** Extract an allowlisted, private snapshot. Never trust or execute fields that describe
 * instructions, credentials, messages, addresses of applicants or application decisions. */
export function parseSearchState(data) {
  if (!plain(data)||data.schema_version!=='2.0'||num(data.revision)==null) throw new Error('Expected a private dentist search state, schema 2.0.');
  const runs=values(data.runs).filter(r=>plain(r)&&Array.isArray(r.active_roster_ids));
  const run=runs.at(-1),date=datePart(run?.checked_at);
  if (!run || !date || !Number.isFinite(Date.parse(run.checked_at)) ||
      runs.some(r=>Date.parse(r.checked_at)>Date.parse(run.checked_at))) throw new Error('Missing or out-of-order employment snapshot.');
  const jobs=uniqueIndex(data.opportunities,'opportunity_id','J','opportunities');
  const active=new Set(run.active_roster_ids);
  const details=uniqueIndex(run.detail_observations??[],'opportunity_id','J','role checks');
  if (!active.size || run.active_roster_ids.length!==active.size || [...active].some(k=>!jobs.has(k)))
    throw new Error('The monitored roster has duplicate or missing jobs. Use a complete download.');
  const history=observations(runs,active),changes=[],parked=[];
  for (const [id,job] of jobs) {
    const selected=active.has(id);
    (selected?changes:parked).push(roleFrom(job,selected?details.get(id):null,history.get(id)||[],!selected));
  }
  const count=fn=>changes.filter(fn).length;
  const checks=run.employment_source_counts??{};
  const sources=sourceSummary(data.sources,run);
  const counts={monitored:active.size,parked:parked.length,attempted:values(run.employment_source_ids).length,
    checked:num(checks.Checked),partial:num(checks.Partial),blocked:num(checks['Blocked / unresolved']),
    detailed:count(j=>j.sourceStatus==='detail'),secondary:count(j=>j.sourceStatus==='secondary'),
    unavailable:count(j=>['missing','unavailable'].includes(j.sourceStatus)),expired:count(j=>j.access==='listing_expired'),
    class2027:count(j=>j.graduation==='2027'),graduates:count(j=>j.graduates==='welcomed')};
  for(const key of CHANGE_TYPES.values()) counts[key]=count(j=>j.change===key);
  const warnings=[];
  if (count(j=>j.sourceStatus==='missing')) warnings.push('Some jobs have no check in this run. They remain unverified.');
  if (counts.partial || counts.blocked) warnings.push('Some sources could only be checked in part. A missing posting does not establish closure.');
  if (counts.attempted && (sources.length!==counts.attempted || counts.checked+counts.partial+counts.blocked!==counts.attempted))
    warnings.push('Source totals differ. Review the scanner’s coverage report.');
  const advertised=run.change_counts;
  if (plain(advertised) && [...CHANGE_TYPES].some(([k,v])=>num(advertised[k])!=null && advertised[k]!==counts[v]))
    warnings.push('Reported change totals differ from individual checks.');
  const scanner={revision:data.revision,checkedAt:run.checked_at,sources,practices:practiceLeads(data.practice_directory,jobs),
    sales:saleLeads(data.practice_sales)};
  const report={date,changes,featured:[],followUps:[],index:[],coverage:[],counts,warnings,parked,scanner};
  return {version:BRIEF_VERSION,reports:[report],warnings:[]};
}

export function parseInput(text,options={}) {
  if (typeof text!=='string' || text.length>MAX_SCANNER_BYTES) throw new RangeError('Choose a report or scanner file under 96 MB.');
  if (!/^\s*\{/.test(text)) return parseBriefing(text,options);
  let data;
  try {data=JSON.parse(text.trim());} catch {throw new Error('Invalid JSON. Use the complete search state file.');}
  if (data?.actions && data?.reports) throw new Error('Use Open history for a saved private review.');
  if (data?.version===1 && data?.jobs) throw new Error('This is the public feed. Choose the private search state instead.');
  return parseSearchState(data);
}

/** Practice directory entries are research leads independent of jobs or sale listings. */
export function matchPractices(report,visible) {
  const leads=report.scanner?.practices || [];
  const rows=leads.map(lead=>({trackerId:lead.id,title:lead.name,area:lead.city,state:lead.state,
    addresses:lead.address?[lead.address]:[],phone:'',evidence:[],links:[],change:'unresolved'}));
  const matches=matchBatch(rows,visible);
  return leads.map((x,i)=>({...x,match:matches[i]}));
}
