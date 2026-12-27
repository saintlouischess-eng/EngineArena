'use strict';
/* One set of standings, clocks, move lists and board renderers. The desk
   arranges those panels without rewriting any saved Studio geometry. */
window.ArenaDesk=(()=>{
 const {icon,button,iconOnly,labelButton}=ArenaShell;
 const t=(k,...a)=>ArenaI18n.t(k,...a);
 const n=value=>Number(value||0).toLocaleString(ArenaI18n.locale);
 const root=$('#overview'),host=$('#tournamentContent'),toolbar=$('.tournament-toolbar');
 const metrics=$('#tournamentContent .metrics'),progress=$('.tournament-progress');
 const selection=$('.tournament-selection'),queue=$('.queue-banner');
 const current=$('#tournamentState'),results=$('.reports-menu');
 let lastStatus=null,currentTab='standings',previewKey='',previewRow=null;
 const el=(tag,cls='',text='')=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e};
 const set=(e,value)=>{if(e.textContent!==String(value))e.textContent=value};
 const tools=el('details','ea-actions');
 const more=el('summary');more.append(icon('more'));labelButton(more,t('Tournament actions'));
 const menu=el('div','ea-actions-menu');
 // Keep the same export actions in Table options and the main Results menu.
 // The latter stays reachable while watching games, moves or engine output.
 if(results){
  const downloads=el('div','ea-standing-files');
  downloads.setAttribute('role','group');
  downloads.setAttribute('aria-label',t('Standings'));
  downloads.append(el('div','ea-menu-label',t('Standings')));
  for(const [suffix,target,title] of [
   ['Text','exportStatsText',t('Text…')],['Csv','exportStats',t('CSV')],['Json','exportStatsJson',t('JSON')]
  ]){
   const item=el('button','subtle',title);
   item.type='button';
   item.id='eaStandings'+suffix;
   item.setAttribute('aria-label',t('Standings')+' · '+title);
   item.onclick=()=>document.getElementById(target).click();
   downloads.append(item);
  }
  results.querySelector('.reports-menu-items').append(downloads);
 }
 const manage=el('div','ea-menu-label',t('Tournament actions'));
 const diagnose=button(t('Diagnose tournament'),'health');
 diagnose.id='diagnoseTournament';
 diagnose.onclick=safely(()=>ArenaDiagnostics.open(state.tid));
 menu.append(manage,diagnose,$('#editTournament'),$('#extendTournament'));
 const allocation=button(t('CPU allocation'),'gear');
 allocation.id='cpuAllocation';
 allocation.onclick=safely(()=>{tools.open=false;return openCpuPool()});
 menu.insertBefore(allocation,diagnose.nextSibling);
 if(queue){
  const add=$('#queueAddCurrent'),open=$('#queueOpen');
  if(add)menu.append(add);if(open)menu.append(open);
 }
 menu.append($('#cancel'),$('#deleteTournament'));
 tools.append(more,menu);toolbar.append(tools);
 const toggle=(box,control)=>{
  const open=box.open;
  if(!open)return;
  box.open=false;
  if(control)box.querySelector('summary')?.focus({preventScroll:true});
 };
 for(const box of [tools,results]){
  if(!box)continue;
  box.addEventListener('toggle',()=>{
   if(box.open)for(const other of [tools,results])if(other&&other!==box)toggle(other);
  });
  box.addEventListener('click',e=>{if(e.target.closest('button'))toggle(box)});
 }
 document.addEventListener('pointerdown',e=>{
  for(const box of [tools,results])if(box&&!box.contains(e.target))toggle(box);
 },true);
 document.addEventListener('keydown',e=>{
  if(e.key!=='Escape'||document.querySelector('dialog[open]'))return;
  for(const box of [tools,results])if(box?.open)toggle(box,true);
  if(capacity.open)toggle(capacity,true);
 });
 const saveButton=button('','shield','ea-safe');
 saveButton.id='eaSafe';saveButton.querySelector('span').replaceWith($('#saveMetric'));
 saveButton.onclick=()=>$('aside [data-view="health"]').click();
 if(metrics.children[3])metrics.children[3].classList.add('ea-old-save');
 toolbar.insertBefore(saveButton,$('.tournament-run'));
 const conditions=el('div','ea-conditions');
 const conditionsText=el('span');
 conditions.append(icon('presets'),conditionsText);
 selection.append(conditions);
 const settings=$('#formatStatus');
 if(settings)menu.insertBefore(settings,manage);
 const note=$('#tournamentNote');
 const recovery=el('div','ea-recovery-line');
 recovery.id='tournamentRecovery';recovery.hidden=true;
 const recoveryText=el('span');recoveryText.setAttribute('role','status');
 const inspect=button(t('Diagnose tournament'),'health');
 inspect.id='reviewTournamentPause';inspect.onclick=safely(()=>ArenaDiagnostics.open(state.tid));
 recovery.append(recoveryText,inspect);note.after(recovery);
 const capacity=el('details','ea-capacity');
 const edit=el('summary');edit.append(icon('gear'));labelButton(edit,t('Concurrent games'));
 const editBody=el('div','ea-capacity-popup');
 editBody.append($('.concurrency-control'),$('#concurrencyNote'));
 const processorSettings=button(t('CPU allocation'),'gear','subtle');
 processorSettings.id='capacityCpu';
 processorSettings.onclick=safely(()=>{capacity.open=false;return openCpuPool()});
 editBody.append(processorSettings);
 capacity.append(edit,editBody);
 $('#activeMetric').parentElement.append(capacity);
 $('#applyConcurrency').addEventListener('click',()=>{
  if($('#liveConcurrency').checkValidity())toggle(capacity);
 });
 $('#liveConcurrency').addEventListener('keydown',e=>{
  if(e.key==='Enter'){e.preventDefault();$('#applyConcurrency').click()}
 });
 capacity.addEventListener('toggle',()=>{if(capacity.open){$('#liveConcurrency').focus();$('#liveConcurrency').select()}});

 async function openCpuPool(){
  const tid=state.tid,s=state.snapshot?.settings;
  if(!s||state.snapshot.id!==tid)return;
  const endpoint='cpu-pool?tid='+encodeURIComponent(tid);
  const d=await api(endpoint);
  if(!d.policy)throw Error(t('CPU allocation is available in the Windows desktop worker.'));
  if(tid!==state.tid)return;
  const p=d.policy;
  modal(t('CPU allocation'),ArenaI18n.h`<div id="eaCPU">
   <section class="cpuIntro"><div><small>ALL WORKSPACES</small><h3 id="cpuHeading"></h3></div><span id="cpuAvail"></span></section>
   <div id="cpuChips"></div><div class="cpuLegend"><span>This workspace</span><span>Other workspaces</span><span>Free</span><span>Reserved</span></div>
   <p id="cpuReason" role="status"></p><p id="cpuVerified"></p>
   <div class="cpuPanels">
    <section><h3>This tournament</h3><p id="cpuTitle"></p>
     <label>Concurrent games<input type="number" id="cpuGames" min="1" step="1" required></label>
     <label>CPU budget · 0 for automatic<input type="number" id="cpuBudget" min="0" max="1024" step="1" required></label>
     <p id="cpuPonder"></p><p id="cpuEstimate"></p><p>Lower the limit here first, then raise it in the receiving workspace. Games in progress keep their CPUs until they finish.</p>
     <button type="button" id="cpuApplyGames">Apply tournament limits</button>
    </section>
    <section><h3>Shared settings</h3>
     <label><input id="cpuStrict" type="checkbox">Strict CPU affinity</label>
     <label>Physical cores to reserve<input type="number" id="cpuReserve" min="0" step="1" required></label>
     <label><input id="cpuSMT" type="checkbox">Allow SMT siblings</label>
     <label><input id="cpuSmall" type="checkbox">Use ordinary memory pages only</label>
     <p id="cpuAdvice"></p><button type="button" id="cpuApplyPolicy">Apply to all workspaces</button>
    </section>
   </div>
   <h3>Live assignments</h3><div id="cpuRows"></div><p id="cpuMessage" role="status"></p></div>`);
  const root=$('#eaCPU'),alive=()=>root.isConnected&&$('#modal').open&&state.tid===tid;
  $('#cpuGames').value=s.concurrency;$('#cpuBudget').value=s.cpu_budget||0;
  $('#cpuTitle').textContent=state.snapshot.name;
  $('#cpuPonder').textContent=t(s.ponder?'Ponder on · add both engines’ threads.':'Ponder off · share CPUs and use the larger thread count.');
  $('#cpuStrict').checked=!!p.enabled;$('#cpuSMT').checked=!!p.smt;$('#cpuSmall').checked=!!p.ordinary_pages;
  $('#cpuReserve').value=p.reserve;$('#cpuReserve').max=Math.max(0,d.physical-1);
  let revision=p.revision,latest=d;
  const estimate=()=>{
   const cost=latest.worst||1,limit=Number($('#cpuGames').value);
   const cap=Math.min(Number($('#cpuBudget').value)||latest.logical,latest.policy.enabled?latest.order.length:latest.logical);
   const boards=Math.min(limit,Math.floor(cap/cost));
   $('#cpuEstimate').textContent=t('CPUs per largest pairing · {0}. Up to {1} such games before other workloads and memory limits.',cost,boards);
  };
  $('#cpuBudget').oninput=$('#cpuGames').oninput=estimate;
  const advice=()=>{
   const reserved=Number($('#cpuReserve').value);
   $('#cpuAdvice').textContent=!d.available?t('This machine needs a single Windows processor group for strict affinity.'):
    (!reserved?t('No dedicated headroom. Windows can still interrupt chess engines. '):'')+
    t('Settings apply to this Windows user. Drain all games before switching enforcement or memory policy.');
  };
  $('#cpuReserve').oninput=advice;advice();
  const mask=v=>v.cpus.length?v.cpus.join(', '):t('Unrestricted');
  function paint(x){
   if(!alive())return;
   latest=x;estimate();
   const enabled=!!x.policy.enabled,owners=new Map(),rows=document.createDocumentFragment();
   const local=x.leases.filter(l=>l.local);
   for(const l of x.leases){
    const v=l.placement;
    for(const cpu of [...v.white.cpus,...v.black.cpus])owners.set(cpu,l);
    const line=el('div','cpuLease');
    const who=el('div');who.append(el('strong','',l.workspace+(l.number?' · #'+n(l.number):'')),el('small','',l.title));
    line.append(who,el('span','',t('White')+' '+mask(v.white)),el('span','',t('Black')+' '+mask(v.black)));
    if(!l.number){line.lastChild.textContent='';line.children[1].textContent='CPU '+mask(v.white)}
    rows.append(line);
   }
   $('#cpuHeading').textContent=enabled?t('{0} of {1} CPUs assigned',owners.size,x.order.length):t('Windows scheduling');
   $('#cpuAvail').textContent=t('{0} physical · {1} logical',x.physical,x.logical);
   const chips=document.createDocumentFragment();
   for(const i of x.cpus){
    const l=owners.get(i),kind=l?(l.local?'local':'peer'):x.free.includes(i)?'free':'reserved';
    const chip=el('span',kind,String(i));chip.title=l?l.workspace+' · '+l.title+' #'+l.number:t(kind);
    chips.append(chip);
   }
   $('#cpuChips').replaceChildren(chips);$('.cpuLegend').hidden=$('#cpuChips').hidden=!enabled;
   $('#cpuRows').replaceChildren(rows);
   if(!x.leases.length)$('#cpuRows').append(el('p','',t('No engines running.')));
   $('#cpuReason').textContent=x.policy.revision!==revision?t('The policy changed elsewhere. Reopen this panel before editing it.'):
    (x.wait?t(x.wait)+' · ':'')+t('{0} running here · {1} elsewhere',local.length,x.leases.length-local.length);
   const r=x.readback;
   $('#cpuVerified').textContent=enabled&&r&&r.expected?
    t('Windows mask checks here · {0} of {1} processes read · {2} violations this session',r.checked,r.expected,x.violations):'';
   if(enabled&&r&&Date.now()/1000-r.time>8)$('#cpuVerified').textContent=t('Windows mask samples are out of date.');
   $('#cpuSMT').disabled=x.logical===x.physical;
   $('#cpuStrict').disabled=$('#cpuSmall').disabled=!!x.leases.length||!x.available;
   $('#cpuApplyPolicy').disabled=!x.available||x.policy.revision!==revision;
  }
  const valid=ids=>ids.every(id=>$(id).reportValidity());
  $('#cpuApplyGames').onclick=safely(async()=>{
   if(!alive()||!valid(['#cpuGames','#cpuBudget']))return;
   await api('tournaments/'+tid+'/concurrency',{concurrency:Number($('#cpuGames').value),cpu_budget:Number($('#cpuBudget').value)});
   if(alive()){$('#cpuMessage').textContent=t('Tournament limits saved.');await refreshTournament()}
  });
  $('#cpuApplyPolicy').onclick=safely(async()=>{
   if(!alive()||!valid(['#cpuReserve']))return;
   const x=await api(endpoint,{revision,enabled:$('#cpuStrict').checked,reserve:Number($('#cpuReserve').value),
    smt:$('#cpuSMT').checked,ordinary_pages:$('#cpuSmall').checked});
   if(alive()){revision=x.policy.revision;paint(x);$('#cpuMessage').textContent=t('Shared CPU policy saved.')}
  });
  paint(d);
  async function poll(){
   if(!alive())return;
   try{paint(await api(endpoint))}catch(e){if(alive())$('#cpuMessage').textContent=e.message}
   if(alive())setTimeout(poll,2000)
  }
  setTimeout(poll,2000);
 }
 document.addEventListener('pointerdown',e=>{if(!capacity.contains(e.target))toggle(capacity)},true);
 const runningBudget=el('span','ea-limit'),scheduled=el('span','ea-limit');
 $('#activeMetric').after(runningBudget);$('#completedMetric').after(scheduled);
 const balance=el('article','ea-balance');
 const bars=el('div','ea-result-bar');bars.setAttribute('role','img');
 const dots=el('div','ea-wdl');
 const colors=[['white',t('White'),t('White wins')],['draws',t('Draws'),t('Draws')],['black',t('Black'),t('Black wins')]];
 const wdl=colors.map(([key,label,description])=>{
  const d=el('span','ea-outcome-'+key),total=el('b'),share=el('span','ea-result-share');
  d.append(el('i'),el('span','ea-result-name',label),total,share);dots.append(d);
  const b=el('span','ea-outcome-'+key);bars.append(b);
  return {d,total,share,b,description,key};
 });
 let lastBreakdown='';
 balance.append(dots,bars);metrics.append(balance);
 const throughput=el('article','ea-rate');
 const rateLabel=el('label','',t('Games / hour')),rate=el('strong'),sub=el('small');
 throughput.append(rateLabel,rate,sub);metrics.append(throughput);
 const sublabels=[t('Official games'),t('Running now'),t('Opening pairs')];
 for(let i=0;i<3;i++){
  const a=metrics.children[i];
  a.classList.add('ea-counter');set(a.querySelector('label'),sublabels[i]);
 }
 const progressWrap=el('div','ea-race');
 progress.before(progressWrap);progressWrap.append(metrics,progress);
 // The pace clock belongs to the tournament worker. This panel only renders
 // the latest committed snapshot. It also works when the wide metric is hidden.
 const paceButton=el('button','ea-pace-button',t('Pace')+' ▾');
 paceButton.type='button';paceButton.id='paceButton';
 const panel=el('section','ea-pace-panel');
 panel.id='pacePanel';panel.setAttribute('popover','auto');
 panel.setAttribute('aria-labelledby','paceHeading');
 paceButton.setAttribute('popovertarget',panel.id);
 paceButton.setAttribute('aria-label',t('Tournament performance'));
 progress.append(paceButton);root.append(panel);
 const head=el('div','ea-pace-head'),title=el('strong','',t('Tournament performance'));
 title.id='paceHeading';
 const dismiss=el('button','','×');
 dismiss.type='button';dismiss.setAttribute('aria-label',t('Close'));dismiss.onclick=()=>panel.hidePopover();
 head.append(title,dismiss);
 const finish=el('strong','ea-pace-date'),countdown=el('small'),summary=el('div','ea-pace-summary');
 summary.append(el('small','',t('Estimated finish')),finish,countdown);
 const rows=el('div','ea-pace-grid');
 rows.append(el('small','',t('Window')),el('small','',t('Active time')),el('small','',t('Games')),el('small','',t('Games / hour')));
 const periods=[600,3600,10800,86400].map((width,i)=>{
  const row=el('div','ea-pace-row'),span=el('span'),count=el('span'),speed=el('strong');
  row.append(el('span','',['10 min','1 h','3 h','24 h'][i]),span,count,speed);
  rows.append(row);
  return {width,span,count,speed};
 });
 const projection=el('div','ea-pace-day'),daily=el('strong');
 projection.append(el('span','',t('Projected games / day')),daily);
 const basis=el('small','ea-pace-info');
 panel.append(head,summary,rows,projection,basis);
 function positionPace(){
  const b=paceButton.getBoundingClientRect();
  panel.style.left=Math.max(8,Math.min(innerWidth-panel.offsetWidth-8,b.right-panel.offsetWidth))+'px';
  panel.style.top=Math.max(8,Math.min(innerHeight-panel.offsetHeight-8,b.bottom+7))+'px';
 }
 panel.addEventListener('toggle',()=>{if(panel.matches(':popover-open'))positionPace()});
 window.addEventListener('resize',()=>{if(panel.matches(':popover-open'))positionPace()});
 throughput.addEventListener('click',()=>paceButton.click());
 const localFinish=new Intl.DateTimeFormat(ArenaI18n.locale,{year:'numeric',month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
 const shortRate=new Intl.NumberFormat(ArenaI18n.locale,{maximumFractionDigits:1});
 const paceDuration=s=>s<60?Math.floor(s)+' s':(s>=3600?Math.floor(s/3600)+'h ':'')+Math.floor(s%3600/60)+'m';
 let paceId=null;
 function showPace(s){
  const p=s.progress||{},h=p.pace,estimate=p.status==='estimated';
  if(paceId!==s.id){if(panel.matches(':popover-open'))panel.hidePopover();paceId=s.id}
  const when=new Date((p.finish_at||0)*1000);
  const date=estimate&&p.finish_at&&Number.isFinite(+when)?localFinish.format(when):'—';
  const duration=$('#etaMetric').textContent;
  set(finish,date==='—'?duration:date);
  set(countdown,date==='—'?'':duration);
  for(const {width,span,count,speed} of periods){
   const m=h?.windows?.[width+''];
   set(span,m?.seconds?paceDuration(m.seconds):'—');
   set(count,m?.seconds?n(m.games):'—');
   set(speed,m?.seconds>=10?shortRate.format(m.rate):'—');
  }
  set(daily,estimate&&p.daily_games?n(Math.round(p.daily_games)):'—');
  const interval=h?.forecast?.seconds||0;
  set(basis,t('Active play only. Forecast uses up to 3 hours at current limits.')+
      (interval?' · '+paceDuration(interval)+' · '+n(h.forecast.games)+' '+t('Games'):''));
  if(estimate&&date!=='—'){
   const extra=s.knockout?.unbounded?' · '+t(' Additional KO tiebreaks can increase the game total and remaining time.'):'';
   set($('#paceMetric'),date+extra);
   set(sub,(interval>=10800?'3 h':paceDuration(interval))+' · '+t('Active time'));
  }
  paceButton.title=t('Tournament performance');
  if(panel.matches(':popover-open'))positionPace();
 }

 const deskTabs=el('div','ea-tabs');deskTabs.id='eaWorkspaceViews';
 deskTabs.setAttribute('role','group');deskTabs.setAttribute('aria-label',t('Tournament views'));
 const tabDefs=[
  ['standings',t('Standings'),'standings'],['games',t('Games'),'history'],
  ['live',t('Live boards'),'boards'],['search',t('Engine search'),'analysis'],['moves',t('Game moves'),'moves'],
  ['studio',t('Custom layout'),'layout']
 ];
 const tabs={};
 const wide=matchMedia('(min-width:2220px) and (min-height:960px)');
 const ultra=matchMedia('(min-width:3400px) and (min-height:1080px)');
 for(const [id,label,key] of tabDefs){
  const b=button(label,key,'ea-tab');tabs[id]=b;b.dataset.deskTab=id;
  b.onclick=()=>select(id,true);deskTabs.append(b);
 }
 const tabCount=el('b','ea-tab-count');tabs.live.append(tabCount);
 const info=el('div','ea-desk-info');
 const format=el('span'),estimate=el('span');
 info.append(format,estimate);
 deskTabs.insertBefore(info,tabs.studio);
 dock.before(deskTabs);
 const standings=panels.standings,focus=panels.focus;
 function options(panel,cls,title){
  const b=button(title,'gear','ea-options');
  b.classList.add(cls);
  b.setAttribute('aria-expanded','false');
  b.onclick=()=>{
   const show=panel.classList.toggle('ea-configuring');
   b.setAttribute('aria-expanded',String(show));panel.scrollTop=0;measure();
  };
  panel.querySelector('.panel-title').append(b);return b;
 }
 const columns=options(standings,'ea-stand-options',t('Table options'));
 const boardOptions=options(focus,'ea-board-options',t('Board tools'));
 labelButton(boardOptions,t('Board tools'));
 const expand=focus.querySelector('[data-expand]');
 expand.classList.add('ea-expand-icon');
 labelButton(expand,t('Expand'));
 const previewTitle=el('strong','ea-preview-heading',t('Final position'));
 boardOptions.before(previewTitle);
 const explanation=el('span','ea-stand-explain');columns.before(explanation);
 const allColumns=button(t('All columns'),'layout','ea-column-count');
 allColumns.setAttribute('aria-pressed','false');
 allColumns.onclick=()=>{
  displayPrefs.dashboardAllColumns=!displayPrefs.dashboardAllColumns;
  showColumns();saveDisplay();
 };
 standings.querySelector('.results-controls').prepend(allColumns);
 function showColumns(){
  const active=!!displayPrefs.dashboardAllColumns;
  standings.classList.toggle('ea-all-columns',active);allColumns.setAttribute('aria-pressed',String(active));
 }
 const frozen=el('div','ea-frozen');frozen.hidden=true;
 const gameLine=el('div','ea-finish-title'),score=el('strong','ea-finish-score'),gameNo=el('span'),replay=button(t('Replay'),'history','subtle');
 gameLine.append(gameNo,score,replay);
 const black=el('div','ea-nameplate ea-black'),white=el('div','ea-nameplate ea-white');
 const frozenBoard=el('div','ea-frozen-board');frozen.append(gameLine,black,frozenBoard,white);
 $('#focusContent').after(frozen);
 replay.onclick=safely(async()=>{if(previewRow)await gameDetail(previewRow.id,previewRow.official)});
 const previews=new Map();
 function drawPreview(tournament,row,board){
  previewRow=row;
  set(previewTitle,row?t('Final position'):t('Starting position'));
  const index=row?n(row.number+1):'';
  set(gameNo,row?t('Game')+' '+index+' · '+ArenaI18n.message(row.reason.replaceAll('_',' ')):'');
  set(score,row?row.result:'');replay.hidden=!row;
  for(const [div,name] of [[white,t('White')],[black,t('Black')]]){
   const key=div===white?'white':'black';
   div.replaceChildren(el('i'),el('strong','',row?.[key]||name),el('span','',row?name:''));
  }
  frozen.insertBefore(state.flip?white:black,frozenBoard);
  frozen.append(state.flip?black:white);
  updateBoard(frozenBoard,board.fen,board.uci||'');
  frozen.hidden=false;
  focus.classList.add('ea-has-preview');
 }
 async function preview(tournament){
  const row=tournament.featured_game;
  const key=[tournament.id,row?.id,row?.official||'',Number(state.flip),state.pieceSet].join('/');
  if(!['paused','completed'].includes(tournament.state)||state.live.some(g=>g.tid===tournament.id)){
   previewKey='';frozen.hidden=true;focus.classList.remove('ea-has-preview');return;
  }
  if(key===previewKey)return;
  previewKey=key;
  const initial=tournament.initial_fen;
  if(!row){
   frozen.hidden=true;focus.classList.remove('ea-has-preview');
   if(initial&&!tournament.official_games)drawPreview(tournament,null,{fen:initial});
   return;
  }
  if(previewRow?.id!==row.id){frozen.hidden=true;focus.classList.remove('ea-has-preview')}
  try{
   let board=previews.get(row.official);
   if(!board){
    const d=await api('games/'+row.id+'/moves?after=last&limit=1&attempt='+encodeURIComponent(row.official));
    if(d.attempt?.id!==row.official||!d.attempt.official)return;
    const last=d.items.at(-1);
    board={fen:last?.fen||row.fen,uci:last?.uci||''};previews.set(row.official,board);
    if(previews.size>6)previews.delete(previews.keys().next().value);
   }
   if(key===previewKey&&state.tid===tournament.id)drawPreview(tournament,row,board);
  }catch(error){
   if(key===previewKey&&state.tid===tournament.id){
    frozen.hidden=true;focus.classList.remove('ea-has-preview');
    notify(ArenaI18n.message(error.message),true);
   }
  }
 }
 function measure(){
  if(!host.offsetWidth||currentTab==='studio')return;
  const top=Math.ceil(dock.getBoundingClientRect().top+window.scrollY);
  const size=Math.max(390,Math.min(1440,innerHeight-top-14));
  const value=size+'px';
  if(root.style.getPropertyValue('--ea-deck-height')!==value)root.style.setProperty('--ea-deck-height',value);
  fitGrid();
 }
 let pendingFrame=0;
 function scheduleMeasure(){
  if(!pendingFrame)pendingFrame=requestAnimationFrame(()=>{pendingFrame=0;measure()});
 }
 const watch=new ResizeObserver(scheduleMeasure);
 watch.observe(recovery);
 for(const node of [deskTabs,toolbar,progressWrap,note,$('main>header'),queue,$('#error'),$('#notice'),$('#sprtPanel'),$('#storageWarning'),$('.completion-card')])if(node)watch.observe(node);
 queueMicrotask(()=>{const pane=$('.ea-reserve');if(pane)watch.observe(pane)});
 addEventListener('resize',scheduleMeasure);
 const grid=$('#liveBoards'),maxBoards=$('#boardCount');
 if(!maxBoards.querySelector('option[value="28"]'))maxBoards.add(new Option('28','28'),maxBoards.querySelector('option[value="32"]')||maxBoards.options[4]);
 const fit=button(t('Fit boards'),'boards','ea-fit');
 const fittedColumns=new Option(t('Automatic'),'fit');fittedColumns.disabled=true;
 $('#liveBoardsAcross').add(fittedColumns);
 fit.id='eaAutoFit';fit.title=t('Fit the visible boards to the available space');
 $('#liveBoardsAcross').closest('label').before(fit);
 const dotsCount=el('span','ea-how-many',t('Show'));
 const countLabel=el('label','ea-board-count');maxBoards.before(countLabel);countLabel.append(dotsCount,maxBoards);
 function wantsPanel(id){
  if(state.view!=='overview')return false;
  if(panels[id]?.classList.contains('floating-panel'))return true;
  if(currentTab==='studio'||currentTab===id)return true;
  if(id==='focus')return currentTab!=='live';
  if(!root.classList.contains('ea-active-boards')||!['standings','games'].includes(currentTab))return false;
  return (id==='live'&&ultra.matches)||(wide.matches&&['moves','search'].includes(id));
 }
 function autoFit(){
  const card=displayPrefs.panels?.live||{};
  return displayPrefs.fitLiveBoards??!(card.cardColumns||card.cardWidth);
 }
 function fitGrid(){
  if(!grid.clientWidth||!grid.clientHeight||!wantsPanel('live'))return;
  const on=autoFit()&&currentTab!=='studio';
  grid.classList.toggle('ea-fit-grid',on);
  fit.setAttribute('aria-pressed',String(on));
  if(!on){
   if($('#liveBoardsAcross').value==='fit')applyLiveCardSize();
   return;
  }
  const count=Math.max(1,grid.querySelectorAll('.board-card').length);
  const width=grid.clientWidth-22,height=grid.clientHeight-22;
  const em=parseFloat(getComputedStyle(grid).fontSize)||14;
  const all=$('#liveTournamentScope').value==='all';
  const extra=em*6.55+13+(all?em*1.65:0);
  let best=-1,columns=1;
  const max=Math.min(count,16,Math.max(1,Math.floor(width/(10.5*em))));
  let side=false;
  for(let c=1;c<=max;c++){
   const rows=Math.ceil(count/c);
   const w=(width-(c-1)*10)/c,h=(height-(rows-1)*10)/rows;
   const card=Math.min(w-22,h-extra);
   if(card>best){best=card;columns=c;side=false}
   const small=w<390||h<em*15;
   const horizontal=Math.min(w-Math.max(em*(small?7.6:13),small?111:190)-(small?36:44),h-18-(all?em*1.65:0));
   if(horizontal>best+12&&horizontal>=em*9&&w>=290&&h>=em*11.5){
    best=horizontal;columns=c;side=true;
   }
  }
  const min=(count>12?5.9:9)*em;
  if(best<min){columns=max;best=Math.min((width-(columns-1)*10)/columns-22,min*1.35);side=false}
  const square=Math.max(80,Math.floor(best));
  const signature=[columns,square,count,side].join('/');
  const title=t('Auto · {0} across',n(columns));
  if(fittedColumns.textContent!==title)fittedColumns.textContent=title;
  if($('#liveBoardsAcross').value!=='fit')$('#liveBoardsAcross').value='fit';
  if(grid.dataset.fitted===signature)return;
  grid.dataset.fitted=signature;
  grid.classList.toggle('ea-side-clocks',side);
  grid.classList.toggle('ea-tight-cards',square<200);
  grid.style.setProperty('--ea-boards-across',columns);
  grid.style.setProperty('--ea-board-size',square+'px');
 }
 fit.onclick=()=>{displayPrefs.fitLiveBoards=!autoFit();fitGrid();saveDisplay()};
 $('#liveBoardsAcross').addEventListener('change',()=>{displayPrefs.fitLiveBoards=false;fitGrid();saveDisplay()});
 maxBoards.addEventListener('change',scheduleMeasure);
 $('#liveTournamentScope').addEventListener('change',scheduleMeasure);
 new ResizeObserver(scheduleMeasure).observe(grid);
 function paintCard(card,g){
  const name=card.querySelectorAll('.clock-name');
  for(const label of name){
   const side=label.parentElement.dataset.clockSide;
   if(label.dataset.name!==g[side]?.name){
    label.dataset.name=g[side]?.name||'';
    label.title=label.textContent;
   }
  }
  let telemetry=card.querySelector('.ea-card-facts');
  if(!telemetry){
   telemetry=el('div','ea-card-facts');
   for(const label of [t('Last move'),t('Depth'),t('Evaluation')]){
    const slot=el('div');slot.append(el('span','',label),el('b'));telemetry.append(slot);
   }
   card.append(telemetry);
  }
  const fields=telemetry.querySelectorAll('b');
  const info=g.info||{};
  set(fields[0],g.san||'—');
  set(fields[1],info.depth??'—');
  set(fields[2],Number.isFinite(info.mate)?'#'+info.mate:Number.isFinite(info.cp)?(info.cp>0?'+':'')+(info.cp/100).toFixed(2):'—');
  telemetry.title=t('White perspective');
 }
 for(const media of [wide,ultra])media.addEventListener('change',()=>{renderBoards();scheduleMeasure()});
 function select(id,persist=false){
  if(!tabs[id])id='standings';
  currentTab=id;root.dataset.desk=id;
  if(id==='studio')grid.classList.remove('ea-fit-grid');
  for(const [k,b] of Object.entries(tabs))b.setAttribute('aria-pressed',String(id===k));
  if(persist){
   displayPrefs.workspaceMode=id==='studio'?'studio':'desk';displayPrefs.deskTab=id;
   if(id!=='studio'){
    // Do not overwrite a user's saved geometry just because a panel was hidden.
    for(const panel of [panels[id],focus])if(panel&&!panel.classList.contains('floating-panel'))panel.hidden=false;
   }else applyDisplay();
   saveDisplay();
   if(id==='games'||id==='studio')safely(refreshGames)();
   if(state.tid)renderBoards();
  }
  scheduleMeasure();
 }
 function sync(){
  focus.classList.toggle('ea-custom-clock',!!displayPrefs.panels?.focus?.clocks);
  const floating=Object.values(displayPrefs.panels||{}).some(p=>p?.floating||p?.maximized);
  const studio=displayPrefs.workspaceMode==='studio'||(!displayPrefs.workspaceMode&&floating);
  const id=studio?'studio':displayPrefs.deskTab&&displayPrefs.deskTab!=='studio'?displayPrefs.deskTab:'standings';
  select(id);
  if(!studio)for(const panel of [panels[id],focus])if(panel&&!panel.classList.contains('floating-panel'))panel.hidden=false;
  showColumns();
  if(state.snapshot&&state.snapshot.id===state.tid)preview(state.snapshot);
 }
 function status(s){
  lastStatus=s;
  const count=state.live.filter(g=>g.tid===state.tid).length;
  root.classList.toggle('ea-active-boards',!!count);
  set(tabCount,n(count));tabCount.hidden=count===0;
  if(queue){
   const q=s.tournament_queue||{};
   queue.classList.toggle('ea-queued',q.mode==='running'||q.mode==='finish_current'||Number(q.remaining)>0);
  }
  current.classList.toggle('ea-disconnected',state.connected===false);
 }
 function render(s){
  if(!s||state.tid!==s.id)return;
  root.dataset.run=s.state;
  const panelTitle=standings.querySelector('.panel-title h2');
  if(panelTitle)set(panelTitle,s.state==='completed'?t('Final standings'):s.state==='paused'?t('Standings'):t('Live standings'));
  const selected=$('#tournamentPicker').selectedOptions[0];
  if(selected&&selected.value===s.id)set(selected,s.name);
  const tc=tcText(s.settings.time_control);
  set(conditionsText,tc+' · '+n(s.participants)+' '+t('participants'));
  if(conditions.title!==conditionsText.textContent)conditions.title=conditionsText.textContent;
  const text=s.settings.format.replaceAll('_',' ');
  set(format,ArenaI18n.message(text.charAt(0).toUpperCase()+text.slice(1)));
  set(estimate,s.settings.recording_mode==='lean'?t('Competition logs'):
      s.recording==='archive'?t('Compact archive'):t('Classic storage'));
  note.classList.toggle('ea-has-warning',!!(s.warning||s.dependency||s.note||s.settings.rr_withdrawn_retained?.length));
  if(s.warning&&!s.note&&!s.dependency)set(note,ArenaI18n.message(s.warning));
  const assistance=ArenaDiagnostics.message(s,lastStatus);
  recovery.hidden=!assistance;
  if(assistance)set(recoveryText,assistance);
  set(scheduled,' / '+n(s.total));set(runningBudget,' / '+n(s.settings.concurrency));
  saveButton.classList.toggle('ea-save-error',!!s.saving_error);
  const safe=lastStatus?.snapshot_current&&lastStatus?.backup?.phase==='ready';
  set($('#saveMetric'),s.saving_error?t('Save failure'):safe?t('Protected'):t('Saved'));
  saveButton.title=s.saving_error||(safe?t('Verified recovery copy ready'):t('Committed to the workspace. Recovery copies update separately.'));
  const outcome=s.outcomes;
  balance.hidden=!outcome;
  const breakdown=outcome?[s.official_games,outcome.white,outcome.draws,outcome.black,ArenaI18n.locale].join('/'):'';
  if(outcome&&breakdown!==lastBreakdown){
   let a11y=[];
   for(const item of wdl){
    const count=outcome[item.key];
    const shown=n(count),pct=ArenaFormat.resultPercent(count,s.official_games);
    set(item.total,shown);set(item.share,pct);
    item.b.style.flexGrow=String(count);item.b.hidden=count===0;
    item.d.title=item.description+' · '+shown+' ('+pct+')';a11y.push(item.d.title);
   }
   bars.setAttribute('aria-label',a11y.join(', '));bars.title=a11y.join(' · ');
  }
  lastBreakdown=breakdown;
  if(s.progress?.games_per_hour){
   set(rateLabel,t('Games / hour'));set(rate,shortRate.format(s.progress.games_per_hour));
   set(sub,t('Recent pace'));
  }else{
   set(rateLabel,t('Draw rate'));
   set(rate,outcome?wdl[1].share.textContent:'—');
   set(sub,t('Official games'));
  }
  showPace(s);
  const detail=$('#paceMetric').textContent;
  progress.title=s.progress?.games_per_hour?shortRate.format(s.progress.games_per_hour)+' '+t('Games / hour')+' · '+detail:detail;throughput.title=t('Tournament performance')+' · '+detail;
  set(explanation,(s.confidence??95)+'% '+t('CI')+' · '+(s.settings.paired?t('Opening pairs'):t('Games')));
  standings.classList.toggle('ea-is-ko',!!s.knockout);
  for(const [i,r] of [...$('#standings tbody').rows].entries()){
   const rank=s.standings[i]?.rank;
   if(rank&&rank<=3)r.dataset.podium=String(rank);else delete r.dataset.podium;
  }
  preview(s);
  scheduleMeasure();
 }
 const beforeReveal=revealFocusPanel;
 revealFocusPanel=function(id){
  if(currentTab!=='studio'&&tabs[id])select(id,true);
  return beforeReveal(id);
 };
 document.addEventListener('click',e=>{
  if(!e.target.closest)return;
  if(e.target.closest('#addGraph')&&currentTab!=='studio')select('studio',true);
  if(e.target.closest('aside [data-view=overview]'))scheduleMeasure();
  if(e.target.closest('[data-focus-flip],#flipBoards')&&state.snapshot)requestAnimationFrame(()=>preview(state.snapshot));
 },true);
 sync();
 return {render,status,sync,select,wantsPanel,paintCard,wantsGames:()=>wantsPanel('games'),tab:()=>currentTab,measure:scheduleMeasure};
})();
