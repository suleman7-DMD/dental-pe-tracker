// Appended to the data adapter when rendering a private, portable review.
// Every pasted value goes through textContent. External navigation requires an explicit click.
const $ = id=>document.getElementById(id);
const {directory,seed}=JSON.parse($('data').textContent);
$('data').remove();
let review=compareBriefings(seed,directory.offices),selected='',dirty=false;
const stages={review:'To review',saved:'Saved',contacted:'Contacted',applied:'Applied',interviewing:'Interviewing',
  hold:'On hold',passed:'Passed',closed:'Closed by me'};
const activityLabel={shortlist:'Shortlist',reported_closed:'Closure reported',check_listing:'Check listing',known_ad:'Known posting',
  parked:'Parked',unchanged:'Unchanged',needs_check:'Unresolved',
  reported_reopening:'Reopening reported',new_post:'New posting',repeat:'Already tracked',first_seen:'Newly discovered',review_change:'Updated'};
const evidenceLabel={detail:'Listing read',secondary:'Secondary copy only',unavailable:'Not reverified',missing:'No check found',
  expired:'Expired copy',parked:'Outside latest roster'};
const changeTypes=new Set(['posted','discovered','changed','reopened','closed_reported']);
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
  for (const [name,content] of items) if (content||content===0) dl.append(node('dt',name),node('dd',content));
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
  const summary=d?.scanner ? [['Monitored',s.current],['Changes',d.changes.filter(x=>changeTypes.has(x.change)).length],
    ['Office matches',s.matched],['Class of 2027',n.class2027],['Listing expired',n.expired],['Parked',s.parked]] :
    [['Scanner total',n?.monitored ?? '—'],['Individual cards',s.current],['Office matches',s.matched],
      ['Review location',s.current-s.matched],['Seen before',s.repeat],['Earlier only',s.older]];
  for (const [label,value] of summary) {
    const el=node('div',null,'stat');
    el.append(node('span',label),node('strong',value));$('summary').append(el);
  }
  const bar=$('filters');bar.replaceChildren();bar.hidden=!d?.scanner;
  if (d?.scanner) {
    for (const [key,title] of [['today','All monitored'],['changes','Changes'],['class','Class of 2027'],
      ['grads','New grads'],['matched','Matched offices'],['review','Check location'],['tracking','My follow-ups']]) {
      const b=btn(title,()=>{ $('filter').value=key;$('search').value='';listJobs();showDetail(); });
      b.dataset.filter=key;bar.append(b);
    }
  }
  $('snapshot').textContent='Directory snapshot '+directory.asOf+' · '+directory.offices.length.toLocaleString('en-US')+
    ' offices including optional neighbors · '+directory.revision.slice(0,8)+'. Open a live card to check for later changes. Save history before closing. This file does not monitor listings.';
}
function shown() {
  const filter=$('filter').value;
  const q=normalize($('search').value);
  const weight={new_post:1,first_seen:2,review_change:3,reported_reopening:3,known_ad:4,shortlist:5,
    unchanged:6,needs_check:8,check_listing:9,parked:10};
  return review.records.filter(r=>{
    const x=r.latest;
    if (!['all','older','parked','tracking','shortlist'].includes(filter)&&!r.current) return false;
    if (filter==='older'&&(r.current||r.parked) || filter==='review'&&r.office || filter==='matched'&&!r.office
      || filter==='class'&&x.graduation!=='2027' || filter==='grads'&&x.graduates!=='welcomed'&&x.graduation!=='2027'
      || filter==='parked'&&!r.parked || filter==='stale'&&x.access!=='listing_expired'
      || filter==='detail'&&x.sourceStatus!=='detail'
      || filter==='unverified'&&!['secondary','missing','unavailable'].includes(x.sourceStatus)
      || filter==='multi'&&x.assignment!=='multiple' || filter==='indiana'&&!x.state?.includes('IN')
      || filter==='core'&&(x.miles==null||x.miles>30||x.state!=='IL'||x.assignment!=='reported')
      || filter==='outer'&&(x.miles==null||x.miles<=30||x.miles>40||x.state!=='IL'||x.assignment!=='reported')
      || filter==='tracking'&&r.action.stage==='review'&&!r.action.nextDate&&!r.action.note
      || filter==='shortlist'&&!r.history.some(j=>j.change==='featured')
      || filter==='changes'&&!changeTypes.has(x.change)) return false;
    return !q || normalize([x.title,x.area,x.employer,x.trackerId,x.requisitionIds?.join(' '),x.requisition,x.evidence.join(' '),
      x.addresses.join(' '),x.zip,x.roleName,x.pay,x.schedule,x.mentor,x.guarantee,x.workload,x.experience,
      r.office?.name,r.office?.address,r.action.note,stages[r.action.stage]].join(' ')).includes(q);
  }).sort((a,b)=>filter==='tracking' ? (a.action.nextDate||'9999').localeCompare(b.action.nextDate||'9999') :
    (b.latest.date||'').localeCompare(a.latest.date||'') || (weight[a.latest.activity]??3)-(weight[b.latest.activity]??3) ||
    Number(Boolean(b.latest.graduation))-Number(Boolean(a.latest.graduation)) || a.latest.title.localeCompare(b.latest.title));
}
function listJobs() {
  const result=shown();
  for (const b of $('filters').children) b.setAttribute('aria-pressed',String(b.dataset.filter===$('filter').value));
  if (!result.some(item=>item.id===selected)) selected=result[0]?.id||'';
  const nav=$('list');nav.replaceChildren();
  if(review.state.reports.at(-1)?.scanner) nav.append(node('div',result.length+' jobs shown','callout'));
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
    if (job.sourceStatus) b.append(node('span',[evidenceLabel[job.sourceStatus],
      job.graduation?'Class of '+job.graduation:job.graduates==='welcomed'?'New grads welcome':'',
      job.miles==null?'':job.miles+' mi'].filter(Boolean).join(' · ')));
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
  dest.append(node('div',[when(job.date),activityLabel[job.activity],evidenceLabel[job.sourceStatus]].filter(Boolean).join(' · '),'eyebrow'),
    node('h2',job.title),node('p',[job.roleName,job.area,matchLabel[job.match.status],
      record.previousDates.length?'Previous checks '+record.previousDates.length:''].filter(Boolean).join(' · '),'muted'));
  if (record.parked) dest.append(node('p',job.parkReason,'callout caution'));
  else if (!record.current) dest.append(node('p','Earlier lead. It was absent from the latest individual cards. Current availability is unknown.','callout caution'));
  if (['missing','unavailable','secondary'].includes(job.sourceStatus)) dest.append(node('p',
    'The scanner could not verify the primary posting in this run. The terms may be from an earlier check or a secondary source.','callout caution'));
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
  dest.append(rows([['Employer',job.employer!==job.title?job.employer:''],['Location',job.addresses.join(' · ')],['Address basis',job.locationEvidence],
    ['Distance',job.miles==null?'':job.miles+' mi from the scanner’s center, straight line'],['Posting',job.requisitionIds?.join(' · ')||job.requisition],
    ['Posted',datePart(job.posted)?when(datePart(job.posted)):job.posted],['Eligibility',eligibility],['Experience',job.experience],['Ad wording',job.graduateNote],
    ['Start',job.confirmedStart?job.start:job.classNote||'Summer 2027 unconfirmed'],['Schedule',job.schedule],['Advertised pay',job.pay],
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
  if (job.trail?.length) {
    const audit=details('Scanner checks · '+job.trail.length);
    audit.append(rows(job.trail.slice().reverse().map(t=>[when(t.date),[evidenceLabel[t.status],
      t.expired?'Expired listing':'',t.change.replaceAll('_',' ')].filter(Boolean).join(' · ')])));
    audit.append(node('small','Tracker ID '+job.trackerId+'. Checked listings can differ from current vacancies.'));
    dest.append(audit);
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

function explore(title,description,items,filters,display) {
  const panel=details(title+' · '+items.length,'box');
  const search=node('input');search.type='search';search.setAttribute('aria-label','Search '+title);search.placeholder='Search '+title.toLowerCase();
  const select=node('select');select.setAttribute('aria-label','Filter '+title);
  for (const label of Object.keys(filters)) select.add(new Option(label,label));
  const status=node('p','','muted'),list=node('div',null,'scroll');list.tabIndex=0;
  panel.append(node('p',description,'muted'),select,search,status,list);
  function redraw(){
    if(!panel.open)return;
    const q=normalize(search.value);
    list.replaceChildren();
    let count=0;
    for (const item of items) {
      if (!filters[select.value](item)) continue;
      const {heading,contents,links,extra}=display(item);
      if (q&&!normalize([heading,...contents.map(v=>v[1])].join(' ')).includes(q)) continue;
      const card=node('div',null,'block');card.append(node('h3',heading));
      for (const [key,value] of contents) if(value) card.append(node('p',key+' · '+value,'muted'));
      const refs=node('div',null,'refs');
      for(const [name,href] of links||[]) if(href)refs.append(link(name+' ↗',href));
      if(extra)extra(refs);
      if(refs.childElementCount)card.append(refs);
      list.append(card);count++;
    }
    list.scrollTop=0;status.textContent=count+' shown';
  }
  panel.addEventListener('toggle',redraw);search.addEventListener('input',redraw);select.addEventListener('change',redraw);
  return panel;
}
let loadedLeads;
function addReferences(latest) {
  const container=$('reference');container.replaceChildren();
  if (!latest?.scanner)return;
  const {sales,sources,practices}=latest.scanner;
  if(practices.length) {
    // Matching the private office list is independent of the job roster. Calculate it only on demand.
    const placeholder=details('Practices · '+practices.length,'box');
    placeholder.addEventListener('toggle',()=>{
      if(!placeholder.open)return;
      if(loadedLeads?.report!==latest)loadedLeads={report:latest,rows:matchPractices(latest,directory.offices)};
      const panel=explore('Practices','A location match is useful for researching a practice. It does not imply an opening or a sale.',
        loadedLeads.rows,{'All practice leads':()=>true,'Office matched':x=>x.match.officeId,
          'Check location':x=>!x.match.officeId&&!x.match.outsideIllinois,'Outside Illinois':x=>x.match.outsideIllinois,
          'With a scanner job':x=>x.jobs.length},x=>({
          heading:x.name,contents:[['Address',[x.address,x.city,x.state].filter(Boolean).join(', ')],
            ['Directory',matchLabel[x.match.status]],['Last check',x.checked]],
          links:[['Practice source',x.url]],extra:refs=>{
            if(x.match.officeId)refs.append(officeLink({id:x.match.officeId}));
            for(const id of x.jobs){
              const found=review.records.find(r=>r.latest.trackerId===id);
              if(found)refs.append(btn('Show '+(found.latest.roleName||'job'),()=>{
                $('filter').value='all';$('search').value='';selected=found.id;listJobs();showDetail();
                $('detail').scrollIntoView({block:'start'});
              }));
            }
          }}));
      placeholder.replaceWith(panel);panel.open=true;
    });
    container.append(placeholder);
  }
  if(sales.length)container.append(explore('Sales','Broker and scanner claims. Check current status, dates and supporting documents directly. Listings remain separate from named practices.',
    sales,{'Operating practice candidates':x=>x.operating,'Other listings':x=>!x.operating,'All listings':()=>true},x=>({
      heading:x.title,contents:[['Area',x.area],['Category',x.kind],['Status',x.status],['Checked',x.checked],
        ['Asking',x.asking],['Collections',[x.collections,x.period].filter(Boolean).join(' · ')],
        ['Operatories',x.operatories],['Active patients',x.patients],['Transition',x.transition]],
      links:[['Listing',x.link]]})));
  if(sources.length)container.append(explore('Sources','The scanner reports how much it could check. Source counts and individual role counts measure different things.',
    sources,{'All job sources':()=>true,'Blocked or unresolved':x=>/blocked|unresolved/i.test(x.status),
      'Partial':x=>/partial/i.test(x.status),'Checked':x=>x.status==='Checked'},
    x=>({heading:x.name||x.id,contents:[['Coverage',x.status]]})));
}
function renderLower() {
  const root=$('lower');root.replaceChildren();
  const latest=review.state.reports.at(-1);
  addReferences(latest);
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
    ['Partial',latest.counts.partial],['Blocked',latest.counts.blocked],['Detailed listings',latest.counts.detailed],
    ['Secondary only',latest.counts.secondary],['Unavailable',latest.counts.unavailable],['Expired listing',latest.counts.expired],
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
function mergeInput(input) {
  if (!input.reports.length) throw new Error(input.warnings.join(' '));
  if (input.reports.some(r=>!r.date)) throw new Error('Choose the fallback date for undated content.');
  if (input.reports.some(r=>!r.changes.length&&!r.featured.length&&!r.index.length)) throw new Error('Include the job changes or the employment index.');
  const next=compareBriefings(input,directory.offices,review.state);
  const count=next.state.reports.length-review.state.reports.length;
  if (count>0) {
    const old=review;
    try {review=next;$('search').value='';$('filter').value='today';selected='';render();}
    catch(error){review=old;render();throw error;}
    dirty=true;
  }
  info(count>0 ? 'Imported '+count+' report'+(count===1?'':'s')+'. Save history before closing.':'Already in your history. No new cards added.');
}
function applyInput() {
  try {
    mergeInput(parseInput($('source').value,{date:$('dated').value||null,includeFollowUps:$('follow').checked}));
    $('source').value='';$('dated').value='';$('follow').checked=false;$('input').close();
  } catch(err) {
    $('inputStatus').textContent=err.message;
  }
}
async function importScannerFile(event) {
  const file=event.target.files[0];event.target.value='';if(!file)return;
  try {
    if(file.size>MAX_SCANNER_BYTES)throw new Error('Choose a single JSON state under 96 MB.');
    if(!/\.json$/i.test(file.name))throw new Error('Use the downloaded Chicagoland_Dentist_Search_State.json file.');
    info('Reading the scanner file locally…');$('scan').disabled=true;
    mergeInput(parseInput(await file.text()));
  } catch(err){info(err.message,true);}
  finally{$('scan').disabled=false;}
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
    if(file.size>MAX_SCANNER_BYTES) throw new Error();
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
$('scan').addEventListener('click',()=>$('scanFile').click());
$('scanFile').addEventListener('change',importScannerFile);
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
info(review.records.length?'Compare the scanner’s claims with dated office sources. Verify openings before applying.':'Import the downloaded search state JSON, paste a report or open your private history.');
