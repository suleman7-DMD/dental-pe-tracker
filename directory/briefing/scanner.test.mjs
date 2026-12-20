import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseInput,parseSearchState,matchPractices} from './scanner.mjs';
import {compareBriefings,matchRole} from './index.mjs';

// Deliberately fictional and small. All private content is a sentinel and must stay out.
const site={location_id:'office-a',practice_name:'Sample Smiles',address:'144 Main St, Ste 3',city:'Example',
  zip:'60001',phone:'3125550111',profile:{notes:[]}};
const role={opportunity_id:'J-a',employer_name:'Sample Smiles',state:'IL',city:'Example',ZIP:'60001',
  street_address:'144 Main Street #3',canonical_title:'Associate dentist',requisition_ids:['ABC-001'],
  primary_url:'https://example.org/jobs/001?utm_content=hidden',new_grad_status:'Explicitly welcomed.',
  '2027_status':'Class of 2027 explicitly recruited',pay_text_verbatim_short:'$750 daily',
  application_status:'Apply button visible on listing',radial_miles:19.4,public_email:'SENTINEL@example.org',
  representation_owner:'SENTINEL',candidate_action_status:'applied',analyst_notes:'SENTINEL'};
function data(){
  return {schema_version:'2.0',revision:1,opportunities:[{...role},{...role,opportunity_id:'J-b'}],
    configuration:{home_origin:'SENTINEL'},next_daily_run_instructions:'SENTINEL',contacts:[{name:'SENTINEL'}],
    candidate_actions:[{opportunity_id:'J-a',sent_at:'SENTINEL'}],editorial:{top_actions:'SENTINEL'},
    practice_directory:[{office_id:'DIR-1',name:'Sample Smiles',city:'Example',state:'IL',address:'144 Main St, Suite 3',
      linked_job_ids:['J-a','J-absent'],notes:'SENTINEL'}],
    practice_sales:[{sale_id:'SALE-e',listing_title:'Example opportunity',sale_view:'Operating practice or conditional acquisition',
      street_address:'SENTINEL',contact:'SENTINEL',public_status:'Publicly offered',city:'Example',operatories:5}],
    sources:[{source_id:'S-x',name:'Practice careers',owner:'SENTINEL'}],
    runs:[{checked_at:'2026-12-16T08:00:00-06:00',active_roster_ids:['J-a'],detail_observations:[
      {opportunity_id:'J-a',status:'unavailable',changes:'unresolved'}]},
      {checked_at:'2026-12-17T07:00:00-06:00',active_roster_ids:['J-a'],
        detail_observations:[{opportunity_id:'J-a',status:'detail',changes:'newly_posted',detail_confirmed:true}],
        employment_source_counts:{Checked:1,Partial:0,'Blocked / unresolved':0},employment_source_ids:['S-x'],
        employment_source_checks:{'S-x':{st:'Checked',note:'SENTINEL'}}}]};
}
const inspect=(raw,prior)=>compareBriefings(parseInput(JSON.stringify(raw)),[site],prior);
test('a private search state contributes observations only and a separate archived set',()=>{
  const r=inspect(data()),report=r.state.reports.at(-1);
  assert.equal(r.summary.current,1);
  assert.equal(r.summary.parked,1);
  assert.equal(r.summary.repeat,1);
  assert.equal(r.records[0].office.id,'office-a');
  assert.equal(r.records[0].action.stage,'review');
  assert.equal(r.records[0].latest.confirmedStart,false);
  assert.equal(r.records[0].latest.graduation,'2027');
  assert.deepEqual(r.records[0].previousDates,['2026-12-16']);
  assert.equal(report.scanner.practices.length,1);
  assert.deepEqual(report.scanner.practices[0].jobs,['J-a']);
  assert.equal(matchPractices(report,[site])[0].match.officeId,'office-a');
  assert.equal(report.scanner.sales[0].operating,true);
  assert.ok(!('office' in report.scanner.sales[0]));
  assert.equal(report.counts.detailed,1);
  assert.equal(report.counts.partial,0);
  assert.doesNotMatch(JSON.stringify(r),/SENTINEL|utm_content|configuration|applied|sent_at/);
});
test('saved edits follow stable job IDs through new data and an older download',()=>{
  const a=data(),b=data();
  b.revision=2;b.runs[1].checked_at='2026-12-19T11:00:00-06:00';
  b.opportunities[0].pay_text_verbatim_short='$800 daily';
  b.opportunities[0].practice_brand='Sample Smiles, Ltd.';
  b.opportunities[0].requisition_ids=['NEW-02'];
  Object.assign(b.runs[1].detail_observations[0],{application_expired_here:true,changes:'materially_changed'});
  let review=inspect(a);
  const id=review.records[0].id;
  review.state.actions[id]={stage:'interviewing',note:'Ask about schedule',nextDate:'2026-12-20'};
  review=inspect(b,review);
  const res=inspect(a,review);
  assert.equal(res.state.reports.length,2);
  assert.equal(res.records.length,2);
  assert.equal(res.records[0].history.length,2);
  assert.equal(res.records[0].latest.differences.find(x=>x.field==='pay').previous,'$750 daily');
  assert.equal(res.records[0].latest.access,'listing_expired');
  assert.equal(res.records[0].action.stage,'interviewing');
  assert.equal(res.records[0].action.note,'Ask about schedule');
  assert.equal(res.records[0].action.nextDate,'2026-12-20');
  const backfill=inspect(b);
  backfill.state.actions[id]={stage:'contacted'};
  assert.equal(inspect(a,backfill).records[0].action.stage,'contacted');
});
test('two scanner IDs are separate even if a source, office and description are shared',()=>{
  const raw=data();
  raw.runs[1].active_roster_ids.push('J-b');
  const r=inspect(raw);
  assert.equal(r.summary.current,2);
  assert.equal(r.records[1].latest.sourceStatus,'missing');
  assert.equal(r.records[1].latest.access,'unconfirmed');
  assert.equal(r.records[1].latest.change,'unresolved');
  assert.equal(r.state.reports[0].counts.unavailable,1);
});
test('an incomplete, stale or mistyped state cannot silently drop positions',()=>{
  for(const change of [
    x=>x.opportunities.push(x.opportunities[0]), x=>x.runs[1].active_roster_ids.push('J-a'),
    x=>x.runs[1].active_roster_ids.push('J-unknown'), x=>x.runs[1].detail_observations.push(x.runs[1].detail_observations[0]),
    x=>x.runs.reverse(),x=>x.runs[1].checked_at='2026-02-30',x=>x.schema_version='3.0', x=>x.opportunities[0].opportunity_id='__proto__'
  ]) {const raw=data();change(raw);assert.throws(()=>parseSearchState(raw));}
  assert.throws(()=>parseInput('{"version":1,"jobs":[]}'),/public feed/);
  assert.throws(()=>parseInput('{"reports":[],"actions":{}}'),/Open history/);
  assert.throws(()=>parseInput('{not-json'),/Invalid JSON/);
});
test('conflicting location, multiple sites and a neighboring suite cannot inherit an office',()=>{
  for(const change of [{multiple_sites:true},{unknown_assigned_worksite:true},{ZIP:'60643'},
    {state:'IN'},{state:null},{city:null},{street_address:'144 Main St Unit 2, Suite 3'},{street_address:'144 Main St Suite 93'}]){
    const raw=data();Object.assign(raw.opportunities[0],change);
    assert.equal(inspect(raw).records[0].office,null);
  }
  const raw=data();raw.opportunities[0].street_address='144 Main St Unit B102, Suite 3';
  const role=parseSearchState(raw).reports[0].changes[0];
  const office={...site,profile:{notes:[{kind:'care',scope:'office',text:'Unit B102 and Suite 3 refer to this entrance.'}]}};
  assert.equal(matchRole(role,[office]).officeId,'office-a');
  assert.equal(matchRole({...role,addresses:['144 Main St unit B109, Suite 3']},[office]).officeId,null);
});
test('an office label requires employer, branch and street evidence',()=>{
  const raw=data();
  Object.assign(raw.opportunities[0],{practice_brand:'Midtown office',employer_name:'Sample Smiles Associates Ltd.'});
  const role=parseSearchState(raw).reports[0].changes[0];
  const office={...site,practice_name:'Sample Smiles - Midtown'};
  assert.equal(matchRole(role,[office]).officeId,'office-a');
  for (const change of [{employer:'Other Smiles'},{title:'South office'},{addresses:[]}])
    assert.equal(matchRole({...role,...change},[office]).officeId,null);
});
test('the same requisition and verified office survive a branch label in a later download',()=>{
  const raw=data();
  const job=raw.opportunities[0];
  job.practice_brand='Sample Smiles - West';
  const text='2026-12-17\n2. Everything that changed\n🟠 Sample Smiles — Example\nAddress: 144 Main St #3\nRequisition ABC-001';
  const earlier=compareBriefings(parseInput(text),[site]);
  earlier.state.actions[earlier.records[0].id]={stage:'applied'};
  const result=inspect(raw,earlier);
  assert.equal(result.records.length,2);
  assert.equal(result.records[0].action.stage,'applied');
  assert.equal(result.records[0].id,'scanner:J-a');
  assert.equal(inspect(raw,result).records[0].action.stage,'applied');
});
