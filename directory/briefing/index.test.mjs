// Fictional examples only. No real applications, contacts, or private correspondence.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseBriefing,compareBriefings,matchRole,publicJobUrl} from './index.mjs';

const south={id:'s',name:'Example Smiles',city:'Exampleton',address:'204 S Sample Ave, Ste 304',phone:'3125550199',
  profile:{notes:[{kind:'work',tags:['dentist_role'],link:'https://example.org/job/R2027-1800/dentist'}]}};
const north={...south,id:'n',address:'204 N Sample Ave, Ste 304'};
const nearby={...south,id:'d',name:'Example Dental',address:'204 S Sample Ave, Ste 404',phone:'3125550126'};
const offices=[south,north,nearby];
const pasted=[
  'A private email unrelated to the report.','Saturday, October 3, 2026','1. Your conversations',
  '🟢 Taylor Jay — reply requested','Status: Pending','Hi! Personal draft text.','private@example.org',
  '2. Everything that changed','1 of 1 changes shown','🟢 NEW — Example Smiles, Exampleton',
  'Address\t204 South Sample Avenue, Suite 304','Phone\t(312) 555-0199',
  'Pay\t$700 a day advertised','New graduates\tNo explicit minimum experience stated','Summer 2027\tUnconfirmed',
  'Give your recruiter requisition R2027-1800 before applying.',
  '[Ad](https://example.org/job/other?utm_source=test)','What I’d ask','Would you accept a new graduate?',
  '3. The bigger picture','Total monitored\t52','4. The jobs I’d keep near the top',
  '① Another Group — Lakeside','New graduates welcome.','Potential buy-in.','5. Complete employment index',
  'City · 12/12','Exampleton: Alpha, Bravo and Charlie.','6. Research coverage',
  'Blocked or unresolved\t4','Saved files','secret.json'
].join('\n');
const later=[
  'Sunday, October 4, 2026','New opportunity: Example Smiles, Exampleton.',
  '2. Everything that changed today','🟠 Example Smiles — Exampleton','Previously\tNow verified',
  'Possible location\t204 S Sample Ave, Ste 304','Pay: $800 a day advertised.',
  'New-graduate eligibility and timing uncertain.','Application route expired.','Requisition R2027-1800',
  '3. The bigger picture','Total monitored\t52'
].join('\n');
const daily=txt=>parseBriefing(txt).reports[0];
const first=daily(pasted).changes[0];

test('only sections and clean job URLs survive by default',()=>{
  const report=daily(pasted);
  assert.equal(report.date,'2026-10-03');
  assert.equal(report.changes.length,1);
  assert.equal(report.featured.length,1);
  assert.equal(report.index.length,1);
  assert.equal(report.counts.monitored,52);
  assert.equal(report.counts.blocked,4);
  assert.equal(report.followUps.length,0);
  assert.equal(parseBriefing(pasted,{includeFollowUps:true}).reports[0].followUps[0].reported,'Pending');
  assert.doesNotMatch(JSON.stringify(report),/Personal draft|Taylor|private@|secret.json|utm_source/);
  assert.deepEqual(first.links,['https://example.org/job/other']);
  assert.equal(first.requisition,'R2027-1800');
  assert.equal(first.graduates,'unknown');
  assert.equal(first.confirmedStart,false);
  assert.equal(first.graduation,null);
  assert.equal(first.questions.length,1);
  assert.equal(report.featured[0].graduates,'welcomed');
});
test('untrusted links never become a job link',()=>{
  for(const input of ['http://example.org/','javascript:alert(1)','https://u:p@example.org/',
    'https://mail.google.com/mail/inbox','https://127.0.0.1/','https://[::1]/','https://a.local/',
    'https://example.org/login?token=hidden','https://example.org/?session_key=private',
    'https://example.org/path?q=person%40example.org']) assert.equal(publicJobUrl(input),null,input);
  assert.equal(publicJobUrl('https://example.org/job/123?utm_source=x&job_id=01#fragment'),'https://example.org/job/123?job_id=01');
});
test('a neighboring suite or reversed direction cannot inherit an ad even with a shared phone',()=>{
  assert.equal(matchRole(first,offices).officeId,'s');
  for(const office of [nearby,north,{...south,address:'204 S Sample Ave'},{...south,phone:'3125550129'}])
    assert.equal(matchRole(first,[office]).officeId,null);
  assert.equal(matchRole(first,[south,{...south,id:'two'}]).officeId,null);
  const api={...south,id:undefined,name:undefined,location_id:'s',practice_name:'Example Smiles'};
  assert.equal(matchRole(first,[api]).officeId,'s');
});
test('organization aliases require a site and affiliation evidence',()=>{
  const role={...first,title:'ABC Dental',addresses:['204B S Sample Ave'],phone:''};
  const office={...south,address:'204 S Sample Ave, Unit B'};
  assert.equal(matchRole(role,[office]).officeId,null);
  office.profile={notes:[{kind:'affiliation',text:'ABC Dental lists this office as an affiliate.'}]};
  assert.equal(matchRole(role,[office]).officeId,'s');
  assert.equal(matchRole({...role,addresses:[]},[office]).officeId,null);
});
test('roles stay separate from confirmed starts and expired applications',()=>{
  const day=daily(later);
  assert.equal(day.changes.length,1);
  assert.equal(day.changes[0].access,'listing_expired');
  assert.equal(day.changes[0].change,'changed');
  assert.equal(day.changes[0].edits.length,1);
  const extra=daily(later.replace('Application route expired.', 'Explicitly recruiting the Class of 2027. Summer 2027 remains unconfirmed.'));
  assert.equal(extra.changes[0].graduation,'2027');
  assert.equal(extra.changes[0].confirmedStart,false);
});
test('replay is ordered, keeps omitted roles, preserves applicant actions and never auto-closes',()=>{
  const a=compareBriefings(parseBriefing(pasted),offices);
  assert.equal(a.records[0].latest.overlap,'same_requisition');
  const key=a.records[0].id;
  a.state.actions[key]={stage:'applied',nextDate:'2026-11-23',note:'Check in'};
  const repeated=compareBriefings(parseBriefing(pasted+'\n'+later),offices,a);
  assert.equal(repeated.state.reports.length,2);
  assert.equal(repeated.records.length,2);
  assert.equal(repeated.summary.current,1);
  const lead=repeated.records[0];
  assert.equal(lead.history.length,2);
  assert.equal(lead.latest.activity,'check_listing');
  assert.equal(lead.latest.match.officeId,'s');
  assert.equal(lead.action.stage,'applied');
  assert.equal(lead.action.nextDate,'2026-11-23');
  assert.equal(lead.action.note,'Check in');
  assert(lead.latest.differences.some(v=>v.field==='pay'));
  assert.deepEqual(compareBriefings(parseBriefing(later+'\n'+pasted),offices).records.map(v=>v.latest),repeated.records.map(v=>v.latest));
});
test('different requisitions stay separate, even at one office',()=>{
  const other=later.replaceAll('R2027-1800','R2027-1888');
  const z=compareBriefings(parseBriefing(pasted+'\n'+other),offices);
  assert.equal(z.records.length,3);
  assert.equal(z.records.filter(r=>r.office?.id==='s').length,2);
  assert.equal(z.summary.repeat,0);
});
test('one employer may have several worksites and a confidential assignment stays open',()=>{
  const role={...first,area:'Exampleton / Uptown, Indiana',addresses:['204 S Sample Ave','1 W Sample St']};
  assert.equal(matchRole(role,offices).status,'multiple_sites');
  assert.equal(matchRole(role,offices).officeId,null);
  assert.equal(matchRole({...first,evidence:['Exact office remains unresolved.']},offices).officeId,null);
  assert.equal(matchRole({...first,addresses:[],phone:''},[south]).status,'probable');
});
test('changed address invalidates a private selection',async()=>{
  const {officeChoice}=await import('./index.mjs');
  const parsed=parseBriefing(pasted);
  const a=compareBriefings(parsed,offices);
  const r=a.records[0];
  a.state.actions[r.id]={stage:'interviewing',choice:officeChoice(south)};
  const old=compareBriefings([],offices,a);
  assert.equal(old.records[0].latest.match.status,'selected');
  const b=compareBriefings([],[{...south,address:'215 S Sample Ave'},north,nearby],old);
  assert.equal(b.records[0].office,null);
  assert.equal(b.records[0].action.stage,'interviewing');
  assert.ok(b.warnings.some(v=>v.includes('changed')));
});
test('no false role for an unsupported document, no assumed date for a fragment',()=>{
  assert.equal(parseBriefing('Personal letter\nContact: Jane').reports.length,0);
  assert.throws(()=>parseBriefing('',{date:'2026-02-29'}));
  assert.throws(()=>parseBriefing('a'.repeat(12001)));
  assert.equal(daily(later.slice(later.indexOf('2. Everything'))).date,null);
});
test('clean Markdown and an old warning do not imply a closure or privilege',()=>{
  const r=daily('## 2026-10-04\n## 2. What changed\n**Updated — Example Smiles, Exampleton**\n| Address | 204 S Sample Ave, Ste 304 |\nThe job may be likely filled. No explicit new-graduate acceptance.');
  assert.equal(r.changes.length,1);
  assert.equal(r.changes[0].access,'stale_warning');
  assert.equal(r.changes[0].graduates,'unknown');
  assert.ok(r.changes[0].addresses.includes('204 S Sample Ave, Ste 304'));
});
