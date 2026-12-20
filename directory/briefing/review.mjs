// Appended to the data adapter when rendering a private, portable review.
// Every pasted value goes through textContent. External navigation requires an explicit click.
const $ = id=>document.getElementById(id);
const {directory,seed}=JSON.parse($('data').textContent);
$('data').remove();
let review=compareBriefings(seed,directory.offices),selected='',dirty=false;
const stages={review:'To review',saved:'Saved',contacted:'Contacted',applied:'Applied',interviewing:'Interviewing',
  hold:'On hold',passed:'Passed',closed:'Closed by me'};
const activityLabel={shortlist:'Shortlist',reported_closed:'Closure reported',check_listing:'Check listing',known_ad:'Known posting',
  reported_reopening:'Reopening reported',new_post:'New posting',repeat:'Already tracked',first_seen:'Newly discovered',review_change:'Updated'};
const matchLabel={matched:'Office matched',probable:'Likely office',multiple_sites:'Multiple sites',outside_illinois:'Outside Illinois',
  unresolved:'Assignment unclear',review:'Review office',unmatched:'No office match',selected:'Chosen by you'};
const overlapLabel={same_source:'Same source as the directory job',same_requisition:'Same requisition as the directory job',
  role_at_office:'The office has a dentist ad. Check whether it is this role.',careers_only:'The public profile has a careers page. This role needs a direct check.',
  other_work_evidence:'Other work evidence only',no_role_evidence:'No existing dentist job note at this office'};
const when = date=> date?new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'})
  .format(new Date(date+'T00:00:00Z')):'Undated';
const node=(tag,text,cls)=>{
  const n=document.createElement(tag);
  if (text!=null) n.textContent=text;
  if (cls) n.className=cls;
  return n;
};
const btn=(label,fn,cls)=>{
  const b=node('button',label,cls);
  b.type='button';b.addEventListener('click',fn);return b;
};
const link=(label,href)=>{
  const safe=publicJobUrl(href);
  if (!safe) return node('span','');
  const l=node('a',label);l.href=safe;l.target='_blank';l.rel='noreferrer noopener';return l;
};
function info(msg,error=false) {
  $('feedback').textContent=msg;
  $('feedback').className=error?'error':'';
}
function details(title,cls) {
  const d=node('details',null,cls);d.append(node('summary',title));return d;
}
function rows(items) {
  const dl=node('dl');
  for (const [name,content] of items) if (content) dl.append(node('dt',name),node('dd',content));
  return dl;
}
function group(title,items,numbered=false) {
  const section=node('section',null,'block');
  section.append(node('h3',title));
  const list=node(numbered?'ol':'ul');
  for (const item of items) list.append(node('li',item));
  section.append(list);
  return section;
}
function officeLink(office) {
  return link('Live office card ↗','https://dental-pe-nextjs.vercel.app/?sheet=search&office='+encodeURIComponent(office.id));
}

function showOffice(office,overlap) {
  const box=node('section',null,'block');
  box.append(node('div','Directory evidence','eyebrow'),node('h3',office.name),
    node('div',[office.address,office.city,office.zip].filter(Boolean).join(', ')),node('div',office.phone));
  const refs=node('div',null,'refs');refs.append(officeLink(office));
  if (office.website) refs.append(link('Practice website ↗',office.website));
  box.append(refs);
  if (overlapLabel[overlap]) box.append(node('p',overlapLabel[overlap],'callout'));
  const more=details('More office notes');
  for (const n of office.notes) {
    const field=node('div',null,'block');
    field.append(node('div',n.kind+' · '+n.scope+' · '+n.date,'eyebrow'),node('p',n.text),link('Source ↗',n.link));
    if (['team','work','affiliation','payment','contact'].includes(n.kind)) box.append(field);
    else more.append(field);
  }
  if (more.childElementCount>1) box.append(more);
  return box;
}
function renderSummary() {
  const d=review.state.reports.at(-1),s=review.summary;
  $('meta').textContent=(d ? when(d.date)+' · ':'')+'Private file on this device';
  $('summary').replaceChildren();
  const n=d?.counts;
  for (const [label,value] of [['Scanner total',n?.monitored ?? '—'],['Individual cards',s.current],
    ['Office matches',s.matched],['Review location',s.current-s.matched],['Seen before',s.repeat],['Earlier only',s.older]]) {
    const el=node('div',null,'stat');
    el.append(node('span',label),node('strong',value));$('summary').append(el);
  }
  $('snapshot').textContent='Directory snapshot '+directory.asOf+' · '+directory.offices.length.toLocaleString('en-US')+
    ' offices including optional neighbors · '+directory.revision.slice(0,8)+'. Open a live card to check for later changes. Save history before closing. This file does not monitor listings.';
}
function shown() {
  const filter=$('filter').value;
  const q=normalize($('search').value);
  const weight={new_post:1,known_ad:2,review_change:3,check_listing:4,shortlist:5};
  return review.records.filter(r=>{
    if (filter==='today'&&!r.current || filter==='older'&&r.current || filter==='review'&&r.office
      || filter==='tracking'&&r.action.stage==='review'&&!r.action.nextDate&&!r.action.note
      || filter==='shortlist'&&r.latest.change!=='featured'
      || filter==='changes'&&(!r.current||r.latest.change==='featured')) return false;
    return !q || normalize([r.latest.title,r.latest.area,r.latest.requisition,r.latest.evidence.join(' '),
      r.office?.name,r.office?.address,r.action.note,stages[r.action.stage]].join(' ')).includes(q);
  }).sort((a,b)=>filter==='tracking' ? (a.action.nextDate||'9999').localeCompare(b.action.nextDate||'9999') :
    (b.latest.date||'').localeCompare(a.latest.date||'') || (weight[a.latest.activity]??3)-(weight[b.latest.activity]??3));
}
function listJobs() {
  const result=shown();
  if (!result.some(item=>item.id===selected)) selected=result[0]?.id||'';
  const nav=$('list');nav.replaceChildren();
  for (const r of result) {
    const job=r.latest;
    const b=btn('',()=>{
      selected=r.id;listJobs();showDetail();
      if (matchMedia('(max-width:760px)').matches) $('detail').scrollIntoView({block:'start'});
    });
    b.setAttribute('aria-current',String(selected===r.id));
    const flag=r.action.stage==='review'?activityLabel[job.activity]:stages[r.action.stage];
    b.append(node('span',flag+(r.action.nextDate?' · '+when(r.action.nextDate):''),'flag'+(r.office?'':' check')),
      node('strong',job.title),node('span',[job.area,matchLabel[job.match.status]].filter(Boolean).join(' · ')));
    nav.append(b);
  }
  if (!result.length) nav.append(node('p','No cards in this view.','callout'));
}

function recordEdit(record,key,value) {
  const updated={...record.action,[key]:value};
  record.action=updated;
  review.state.actions[record.id]=updated;
  dirty=true;
  info('Updated in memory. Save history to keep these edits.');
}
function editForm(record) {
  const area=node('section',null,'block');
  area.append(node('h3','My next step'));
  const grid=node('div',null,'formgrid');
  for (const [title,key,el] of [['My status','stage','select'],['Follow-up date','nextDate','input'],['Private note','note','textarea']]) {
    const label=node('label',title),field=node(el);
    if (key==='stage') for (const [id,name] of Object.entries(stages)) field.add(new Option(name,id));
    if (key==='nextDate') field.type='date';
    if (key==='note') {field.rows=2;field.maxLength=1200;field.placeholder='A question for the owner, contact history or timing';}
    field.value=record.action[key] || '';
    field.setAttribute('autocomplete','off');
    field.addEventListener('input',()=>{recordEdit(record,key,field.value);});
    field.addEventListener('change',()=>{if(key!=='note')listJobs();});
    label.append(field);
    if (key==='note') area.append(grid,label);
    else grid.append(label);
  }
  area.append(node('small','Your status is separate from the scanner’s assessment. Save history before closing.'));
  return area;
}
function reviewMatch(record) {
  const m=record.latest.match;
  const detail=details((record.office?'Check match':'Review possible offices')+' · '+m.candidateCount);
  detail.open=!record.office;
  detail.append(node('p','Choose a candidate only after confirming the assignment. Your selection stays in this tracker.','muted'));
  const choose=value=>{
    recordEdit(record,'choice',value);
    review=compareBriefings([],directory.offices,review.state);
    render();
  };
  for (const c of m.candidates) {
    const box=node('div',null,'block');
    box.append(node('h3',c.name),node('p',c.address+', '+c.city+' '+c.zip));
    if(c.why.length) box.append(node('div',c.why.join(' · '),'muted'));
    if(c.flags.length) box.append(node('div',c.flags.join(' · '),'caution'));
    const buttons=node('div',null,'row');
    buttons.append(officeLink(c));
    if (record.office?.id!==c.id) buttons.append(btn('Choose this office',()=>choose(officeChoice(c))));
    box.append(buttons);detail.append(box);
  }
  if (record.office) detail.append(btn('Leave unassigned',()=>choose('unassigned')));
  if (record.action.choice) detail.append(btn('Reset match',()=>choose('')));
  return detail;
}
function showDetail() {
  const dest=$('detail');dest.replaceChildren();
  const record=review.records.find(r=>r.id===selected);
  if (!record) {
    dest.append(node('h2',review.records.length?'No matching cards':'Start with a daily briefing'),
      node('p',review.records.length?'Try all cards or clear the practice search.':'Paste your report to connect job changes to the directory and make a private follow-up list.'));
    if (review.records.length) dest.append(btn('Show all cards',()=>{$('search').value='';$('filter').value='all';render();}));
    else dest.append(btn('Paste your first briefing',openPaste,'primary'));
    return;
  }
  const job=record.latest;
  const back=btn('↑ Job list',()=>{$('tools').scrollIntoView({block:'start'});$('search').focus({preventScroll:true});});
  back.id='back';dest.append(back);
  dest.append(node('div',when(job.date)+' · '+activityLabel[job.activity],'eyebrow'),
    node('h2',job.title),node('p',[job.area,matchLabel[job.match.status],record.previousDates.length?'Also seen '+record.previousDates.map(when).join(', '):''].filter(Boolean).join(' · '),'muted'));
  if (!record.current) dest.append(node('p','Earlier lead. It was absent from the latest individual cards. Current availability is unknown.','callout caution'));
  if (job.access==='stale_warning'||job.access==='listing_expired'||job.change==='closed_reported')
    dest.append(node('p',job.access==='stale_warning'?'An age warning appeared on the listing. Ask the employer before treating it as filled.':
      job.access==='listing_expired'?'An application route expired. The employer may still be hiring.':'The briefing reports a closure. Review the source and update your own status separately.','callout caution'));
  if (!record.office && job.match.outsideIllinois)
    dest.append(node('p','The Illinois directory does not cover this assignment. Keep it for a separate location and licensing check.','callout caution'));
  if (job.edits.length) dest.append(group('Reported changes',job.edits.map(v=>v.before+' → '+v.after)));
  if (job.differences.length) {
    const compare=details('Compare wording with the earlier report');
    compare.append(node('p','A change in wording may describe the same terms. Check the source.','muted'),
      rows(job.differences.map(x=>[x.field,x.previous+' → '+x.reported])));
    dest.append(compare);
  }
  dest.append(node('div','From the briefing · check current terms','eyebrow'));
  const eligibility=job.graduation?'Class of '+job.graduation+' named':job.graduates==='welcomed'?'New grads welcomed':
    job.graduates==='students_may_apply'?'Students may apply':'Eligibility unclear';
  dest.append(rows([['Location',job.addresses.join(' · ')],['Posting',job.requisition],['Posted',job.posted],['Eligibility',eligibility],
    ['Start',job.confirmedStart?job.start:'Summer 2027 unconfirmed'],['Schedule',job.schedule],['Pay',job.pay],
    ['Guarantee',job.guarantee!==job.pay?job.guarantee:''],['Workload',job.workload],['Mentoring',job.mentor],
    ['Ownership',job.ownership!==job.mentor?job.ownership:'']]));
  if (job.links.length) {
    const links=node('div',null,'refs');
    for (const url of job.links) if (publicJobUrl(url)) links.append(link('Briefing link · '+new URL(url).hostname+' ↗',url));
    dest.append(links);
  }
  if (job.evidence.length) {
    const source=details('Review the reported details');
    source.append(group('Briefing statements',job.evidence));dest.append(source);
  }
  dest.append(editForm(record));
  if (job.match.candidates.length) dest.append(reviewMatch(record));
  if (record.office) dest.append(showOffice(record.office,job.overlap));
  const checklist=job.questions.length?job.questions:job.checks;
  dest.append(group('Questions and checks',checklist,true));
  if (record.history.length>1) {
    const old=details('History · '+record.history.length+' observations');
    for (const item of record.history.slice().reverse()) old.append(group(when(item.date)+' · '+item.title,item.evidence));
    dest.append(old);
  }
}

function renderLower() {
  const root=$('lower');root.replaceChildren();
  const latest=review.state.reports.at(-1);
  if (!latest) return;
  if (latest.followUps.length) {
    const follow=details('Private follow-ups · '+latest.followUps.length,'box');
    follow.append(node('p','Copied from the briefing. Review recent correspondence before acting.','muted'));
    follow.append(rows(latest.followUps.map(x=>[x.label,[x.reported,x.next].filter(Boolean).join(' · ') || 'Check original report'])));
    root.append(follow);
  }
  const caveats=details('Coverage and checks','box');
  const alerts=uniq([...review.warnings,...latest.warnings]);
  if (alerts.length) caveats.append(group('Interpretation',alerts));
  caveats.append(rows([['Sources tried',latest.counts.attempted],['Fully checked',latest.counts.checked],
    ['Partial',latest.counts.partial],['Blocked',latest.counts.blocked],
    ['Class of 2027',latest.counts.class2027==null?'':latest.counts.class2027+' roles reported by the scanner']]));
  if (latest.coverage.length) caveats.append(group('Coverage excerpts',latest.coverage));
  root.append(caveats);
  if (latest.index.length) {
    const index=details('Grouped index · '+latest.index.length+' lines','box');
    index.append(node('p','One line may cover several positions or repeat an individual card. These are search leads only.','muted'));
    const search=node('input');search.type='search';search.placeholder='Find an employer or suburb in the index';search.setAttribute('aria-label',search.placeholder);
    const results=node('div');
    function findIndex() {
      results.replaceChildren();
      const query=normalize(search.value);
      for (const item of latest.index) {
        if (query&&!normalize(item.category+' '+item.text).includes(query)) continue;
        const box=node('div',null,'block');
        box.append(node('div',item.category+(item.context?' · '+item.context:''),'muted'),node('span',item.text));
        results.append(box);
      }
      if (!results.childElementCount) results.append(node('p','No index lines found.'));
    }
    search.addEventListener('input',findIndex);findIndex();index.append(search,results);root.append(index);
  }
}
function render() {
  renderSummary();listJobs();showDetail();renderLower();
  $('save').disabled=!review.state.reports.length;
}
function openPaste() {
  $('inputStatus').textContent='';$('input').showModal();$('source').focus();
}
function applyInput() {
  try {
    const input=parseBriefing($('source').value,{date:$('dated').value||null,includeFollowUps:$('follow').checked});
    if (!input.reports.length) throw new Error(input.warnings.join(' '));
    if (input.reports.some(r=>!r.date)) throw new Error('Choose the fallback date for undated content.');
    if (input.reports.some(r=>!r.changes.length&&!r.featured.length&&!r.index.length)) throw new Error('Include the job changes or the employment index.');
    const next=compareBriefings(input,directory.offices,review.state);
    const count=next.state.reports.length-review.state.reports.length;
    if (count>0) {review=next;dirty=true;}
    $('source').value='';$('dated').value='';$('follow').checked=false;$('input').close();
    $('search').value='';$('filter').value='today';selected='';render();
    info(count>0 ? 'Imported '+count+' report'+(count===1?'':'s')+'. Save history before closing.':'Already in your history. No new cards added.');
  } catch(err) {
    $('inputStatus').textContent=err.message;
  }
}
function saveHistory() {
  const url=URL.createObjectURL(new Blob([JSON.stringify(review.state)],{type:'application/json'}));
  const a=node('a');a.href=url;a.download='private-dentist-history-'+(review.day||'undated')+'.json';
  document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
  dirty=false;info('History download requested. Keep this file private and reopen it here next time.');
}
async function openHistory(event) {
  const file=event.target.files[0];event.target.value='';if (!file) return;
  try {
    if(file.size>24_000_000) throw new Error();
    const state=JSON.parse(await file.text());
    if (state?.version!==BRIEF_VERSION || !Array.isArray(state.reports) || !state.reports.length || !state.actions) throw new Error();
    const next=compareBriefings([],directory.offices,state);
    if (dirty&&!confirm('Replace unsaved edits with this file? Cancel to save them first.')) return;
    const before=review;
    try {
      review=next;$('search').value='';$('filter').value='today';selected='';render();
    } catch(err) {review=before;render();throw err;}
    dirty=false;info('Private history opened. Nothing was sent to the website.');
  } catch {info('Cannot open this history. Choose a JSON file exported with Save history.',true);}
}
$('paste').addEventListener('click',openPaste);
$('input').addEventListener('close',()=>{$('source').value='';});
$('cancel').addEventListener('click',()=>$('input').close());
$('import').addEventListener('click',applyInput);
$('save').addEventListener('click',saveHistory);
$('load').addEventListener('click',()=>$('historyFile').click());
$('historyFile').addEventListener('change',openHistory);
$('filter').addEventListener('change',()=>{listJobs();showDetail();});
$('search').addEventListener('input',()=>{listJobs();showDetail();});
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=true;}});
render();
info(review.records.length?'Compare the scanner’s claims with dated office sources. Verify openings before applying.':'Paste a report or open your private history. No account required.');
