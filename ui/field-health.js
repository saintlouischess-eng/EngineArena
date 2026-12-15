'use strict';
// All numbers in a view belong to the same committed tournament snapshot.
// Opening a square only changes a Game Finder filter, never the tournament.
window.ArenaCoverage=(()=>{
 const {icon,button}=ArenaShell;
 const t=(key,...args)=>ArenaI18n.t(key,...args);
 const n=x=>x==null?'—':Number(x).toLocaleString(ArenaI18n.locale,{maximumFractionDigits:2});
 const el=(tag,c='',s)=>{const v=document.createElement(tag);if(c)v.className=c;if(s!==undefined)v.textContent=s;return v};
 const act=(label,key,fn,style)=>{
  const b=button(label,key,style);b.onclick=safely(fn);return b
 };
 const open=act(t('Field coverage'),'boards',()=>show());
 open.id='eaOpenCoverage';$('#tournamentReport').after(open);
 const labels={
  map:t('Matchup map'),entries:t('Engine coverage'),admission:t('Catch-up'),problems:t('Failures')
 };
 const modes={catch_up:labels.admission,balanced:t('Balanced'),after_existing:t('After existing schedule')};
 const maxRows=25;
 function csv(r){
  function value(x){
   if(typeof x==='string'&&/^\s*[=+\-@]/.test(x))x="'"+x;
   return '"'+String(x??'').replaceAll('"','""')+'"'
  }
  const out=[['Tournament','Snapshot UTC','Slot','Name','Games','Wins','Draws','Losses','Complete opening pairs',
   'Current opponents','Covered opponents','Component size','Admission','Running','Catch-up target','Shortfall',
   'Official failures','Failed attempts incl. replaced']];
  for(const e of r.entries)out.push([r.name,new Date(r.snapshot*1000).toISOString(),e.slot+1,e.name,e.games,
   e.wins,e.draws,e.losses,e.pairs,e.opponents,e.completed_opponents,e.group_size,e.admission,e.running,
   e.parity,e.admission==='catch_up'?e.shortfall:null,e.failures,e.historical]);
  download('engine-coverage.csv','\ufeff'+out.map(row=>row.map(value).join(',')).join('\r\n')+'\r\n','text/csv;charset=utf-8')
 }
 function makeSummary(data,root){
  const block=el('div','ea-cover-summary');
  const add=(label,value,detail,key)=>{
   const part=el('div','ea-cover-stat'),labelNode=el('div');
   labelNode.append(icon(key),el('span','',label));part.append(labelNode,el('strong','',value),el('small','',detail));block.append(part)
  };
  const range=data.games_range;
  add(t('Active engines'),n(data.active),t('{0} games per engine · median',n(range[1])),'engines');
  if(data.matchups){
   add(t('Matchups covered'),n(data.complete_links)+' / '+n(data.matchups),
       data.components===1?t('All engines connected'):t('{0} connected groups',n(data.components)),'boards');
  }
  add(data.paired?t('Completed pairs'):t('Official games'),n(data.paired?data.pairs:data.official),
      data.paired?t('{0} single legs so far',n(data.unmatched)):t('Single games'),'history');
  add(t('Official failures'),n(data.faults),t('{0} failed attempts in total',n(data.fault_attempts)),'health');
  root.replaceChildren(block)
 }
 function selection(options,now,fn){
  const s=el('select');for(const [k,v] of options)s.add(new Option(v,String(k)));
  s.value=String(now);s.onchange=()=>fn(s.value);return s;
 }
 function pager(count,from,size,move){
  const wrap=el('div','ea-cover-page');
  const prev=act(t('Previous'),null,()=>move(Math.max(0,from-size)));
  const next=act(t('Next'),null,()=>move(from+size));
  prev.disabled=!from;next.disabled=from+size>=count;
  wrap.append(prev,el('span','',n(count?from+1:0)+'–'+n(Math.min(count,from+size))+' / '+n(count)),next);
  return wrap
 }
 function groupMap(tid,d,root,load){
  const m=d.matrix;
  const people=m.slots.map((id,i)=>d.entries[m.offset+i]);
  const buckets=new Map();
  for(const [a,b,w,x,l,p] of m.links){
   buckets.set(a+'/'+b,[w,x,l,p]);buckets.set(b+'/'+a,[l,x,w,p])
  }
  const bar=el('div','ea-cover-bar');
  const coverage=people.length*(people.length-1)/2;
  const span=el('div','ea-cover-legend');
  const size=selection([10,16,20,32].map(k=>[k,n(k)+' × '+n(k)]),m.limit,v=>load(0,Number(v)));
  size.setAttribute('aria-label',t('Matchup map'));
  bar.append(el('strong','',t('{0} of {1} matchups in view',n(m.complete),n(coverage))),size,
             pager(d.active,m.offset,m.limit,x=>load(x,m.limit)));
  const details=el('div','ea-cover-readout');
  details.setAttribute('role','status');
  details.textContent=t('Select a square to see the official games for both engines.');
  const table=el('table','ea-heatmap');
  table.setAttribute('aria-label',t('Matchup map'));
  const head=el('thead'),h=el('tr'),body=el('tbody');
  h.append(el('th','',t('By tournament points')));
  for(const e of people){
   const col=el('th','',n(e.order));col.title=e.name;col.scope='col';h.append(col)
  }
  head.append(h);table.append(head,body);
  const grid=el('div','ea-cover-scroll');grid.append(table);
  let current=null;
  const identify=(a,b,series)=>{
   const [w,draws,l,pairs]=series;
   const count=w+draws+l;
   return a.name+'  ·  '+w+'–'+draws+'–'+l+'  ·  '+b.name+'   /   '+t('Games')+' '+n(count)+
     (d.paired?'  ·  '+t('Completed pairs')+' '+n(pairs):'')
  };
  for(const [i,a] of people.entries()){
   const tr=el('tr'),title=el('th');title.scope='row';
   const player=act(n(a.order)+'   '+a.name,null,()=>ArenaFinder.show(tid,{first:a.slot}),'subtle');
   player.title=a.name;title.append(player);tr.append(title);
   for(const [j,b] of people.entries()){
    const td=el('td');tr.append(td);
    if(i===j){td.className='ea-diagonal';td.textContent='·';continue}
    const series=buckets.get(a.slot+'/'+b.slot)||[0,0,0,0];
    const [w,x,l,p]=series,count=w+x+l;
    const eligible=d.paired?p:count;
    const label=identify(a,b,series);
    const cell=el('button',eligible?'met':count?'partial':'unplayed',eligible?n(eligible):count?'◐':'');
    cell.type='button';cell.title=label;cell.setAttribute('aria-label',label);
    cell.dataset.matchup=a.slot+'/'+b.slot;
    cell.tabIndex=current?-1:0;
    if(!current)current=cell;
    const select=()=>{
     details.textContent=label;
     if(current)current.tabIndex=-1;current=cell;cell.tabIndex=0
    };
    cell.onfocus=select;cell.onpointerenter=()=>{details.textContent=label};
    cell.onclick=safely(async()=>{select();await ArenaFinder.show(tid,{first:a.slot,second:b.slot})});
    cell.onkeydown=event=>{
     const dir={ArrowRight:[0,1],ArrowLeft:[0,-1],ArrowUp:[-1,0],ArrowDown:[1,0]}[event.key];
     if(!dir)return;
     event.preventDefault();let r=i+dir[0],c=j+dir[1];
     if(r===c){r+=dir[0];c+=dir[1]}
     body.rows[r]?.cells[c+1]?.querySelector('button')?.focus();
    };
    td.append(cell)
   }
   body.append(tr)
  }
  for(const [cls,label] of [['met',d.paired?t('Completed pairs'):t('Official games')],['partial',t('Single leg')],['unplayed',t('No games')]]){
   if(cls==='partial'&&!d.paired)continue;
   const dot=el('i',cls),item=el('span','',label);item.prepend(dot);span.append(item)
  }
  root.append(bar,span,details,grid);
 }
 function rowsView(tid,d,mode,root){
  const bar=el('div','ea-cover-bar'),q=el('input'),page=el('div','ea-cover-pager');
  q.type='search';q.placeholder=t('Search by name');q.setAttribute('aria-label',q.placeholder);
  const selected=mode==='problems'?d.problems:mode==='admission'?d.entries.filter(e=>e.admission):d.entries;
  const admissions=mode==='admission',problems=mode==='problems';
  let offset=0,sort=admissions?'gap':problems?'faults':'opponents';
  const viewport=el('div','ea-cover-scroll');
  const options=admissions?[['gap',t('Largest shortfall')],['games',t('Fewest games')],['name',t('Name')]]:
   problems?[['faults',t('Official failures')],['attempts',t('All attempts')],['name',t('Name')]]:
   [['opponents',t('Fewest opponents')],['games',t('Fewest games')],['points',t('By tournament points')],['name',t('Name')]];
  const order=selection(options,sort,v=>{sort=v;offset=0;render()});order.setAttribute('aria-label',t('Sort by'));
  bar.append(q,order,page);root.append(bar);
  if(admissions)root.append(el('div','ea-cover-readout',
      t('Catch-up uses the earlier entrants’ average, including games in play. It changes as they play.')));
  if(problems)root.append(el('div','ea-cover-readout',
      t('Official losses count once. All attempts include replaced results and retries. Diagnostic games are excluded.')));
  root.append(viewport);
  function render(){
   const term=q.value.trim().toLocaleLowerCase(ArenaI18n.locale);
   const rows=selected.filter(e=>!term||e.name.toLocaleLowerCase(ArenaI18n.locale).includes(term)).sort((a,b)=>{
    const diff=sort==='opponents'?a.completed_opponents-b.completed_opponents:sort==='points'?a.order-b.order:
     sort==='name'?a.name.localeCompare(b.name,ArenaI18n.locale):sort==='gap'?b.shortfall-a.shortfall:sort==='faults'?b.official-a.official:sort==='attempts'?b.attempts-a.attempts:a.games-b.games;
    return diff||a.slot-b.slot
   });
   const table=el('table','ea-coverage-table'),head=el('thead'),h=el('tr'),body=el('tbody');
   const headers=problems?[t('Engine'),t('Termination'),t('All attempts'),t('Official losses')]:
    admissions?[t('Engine'),t('Scheduling'),t('Official games'),t('Active'),t('Current target'),t('Shortfall')]:
    [t('Engine'),t('Games'),t('W/D/L'),t('Opponents'),t('Covered opponents'),t('Group size'),t('Official failures')];
   for(const label of headers){const th=el('th','',label);th.scope='col';h.append(th)}
   head.append(h);table.append(head,body);
   for(const row of rows.slice(offset,offset+maxRows)){
    const tr=el('tr'),who=el('td');
    const label=act(row.name,null,problems?()=>showEngineFailures(tid,row.slot,row.reason):()=>ArenaFinder.show(tid,{first:row.slot}),'subtle');
    who.append(label);if(row.withdrawn)who.append(el('small','',t('Withdrawn')));tr.append(who);
    const cells=problems?[ArenaI18n.message(row.reason.replaceAll('_',' ')),n(row.attempts),n(row.official)]:
     admissions?[modes[row.admission]||row.admission,n(row.games),n(row.running),n(row.parity),row.parity==null?'—':n(row.shortfall)]:
     [n(row.games),[row.wins,row.draws,row.losses].map(n).join(' / '),n(row.opponents),n(row.completed_opponents),n(row.group_size),n(row.failures)];
    for(const val of cells)tr.append(el('td','',val));
    if(problems?row.official:admissions?row.shortfall:row.failures)tr.lastChild.classList.add('ea-attention');
    body.append(tr)
   }
   page.replaceChildren(pager(rows.length,offset,maxRows,v=>{offset=v;render()}));
   viewport.replaceChildren(rows.length?table:el('div','ea-list-empty',selected.length?t('No matches'):problems?t('No failures recorded.'):t('No newcomers recorded.')));
   viewport.scrollTop=0
  }
  q.oninput=()=>{offset=0;render()};render()
 }
 async function show(tid=state.tid,initial='map'){
  if(!tid)return;
  modal(t('Field coverage'),'<div id="eaCoverage"></div>');
  const root=$('#eaCoverage'),summary=el('div'),tabs=el('div','ea-cover-tabs'),view=el('div','ea-cover-view');
  const caption=el('p','ea-cover-caption'),foot=$('#modal .modal-foot'),title=el('div','ea-cover-title'),when=el('span');
  const name=el('strong');
  title.append(name,when);
  root.append(title,summary,tabs,caption,view);
  let mode=Object.hasOwn(labels,initial)?initial:'map',data=null,request=0;
  const refresh=act(t('Refresh'),'history',()=>load(data?.matrix.offset||0,data?.matrix.limit||16));
  const save=act(t('Export CSV'),'export',()=>{if(data)csv(data)});save.id='eaCoverageCsv';
  foot.prepend(save,refresh);
  const nav={};
  for(const [key,label] of Object.entries(labels)){
   const b=act(label,null,()=>{mode=key;paint()});b.dataset.coverageTab=key;
   b.disabled=true;tabs.append(b);nav[key]=b;
  }
  function paint(){
   view.replaceChildren();
   if(!data)return;
   for(const [key,b] of Object.entries(nav))b.setAttribute('aria-pressed',String(key===mode));
   const qualification=data.paired?t('A matchup is covered once both colors have an official result in the same opening pair.'):t('A matchup is covered after one official game.');
   const context=t('Coverage counts opponents in the active field. It does not determine Elo or schedule completion.');
   caption.textContent=mode==='map'||mode==='entries'?qualification+' '+context:'';
   caption.hidden=!caption.textContent;
   if(mode==='map')groupMap(tid,data,view,load);else rowsView(tid,data,mode,view)
  }
  async function load(offset=0,limit=16){
   const id=++request;
   save.disabled=refresh.disabled=true;
   when.textContent=t('Loading…');
   for(const b of Object.values(nav))b.disabled=true;
   try{
    const r=await api('tournaments/'+tid+'/coverage?'+new URLSearchParams({limit,offset}));
    if(!root.isConnected||request!==id)return;
    data=r;name.textContent=r.name;name.title=r.name;
    when.textContent=t('Snapshot')+' · '+new Date(r.snapshot*1000).toLocaleTimeString(ArenaI18n.locale);
    makeSummary(r,summary);
    nav.map.hidden=r.active<2;nav.admission.hidden=!r.entries.some(e=>e.admission);
    nav.admission.textContent=labels.admission+(r.catching_up?'  ·  '+n(r.catching_up):'');
    nav.problems.textContent=labels.problems+'  ·  '+n(r.faults);
    if(nav[mode].hidden)mode='entries';
    paint()
   }catch(error){
    if(root.isConnected&&request===id){when.textContent='';view.replaceChildren(el('p','pairing-error',ArenaI18n.message(error.message)))}
   }finally{
    if(request===id){refresh.disabled=false;save.disabled=!data;for(const b of Object.values(nav))b.disabled=!data}
   }
  }
  await load(0,innerHeight<960?10:16)
 }
 return {show};
})();
