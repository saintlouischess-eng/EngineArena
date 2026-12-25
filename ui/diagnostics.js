'use strict';
// Controls are always bound to the tournament and pause ticket that opened the dialog.
window.ArenaDiagnostics=(()=>{
 const t=(v,...args)=>ArenaI18n.t(v,...args);
 const fmt=v=>Number(v).toLocaleString(ArenaI18n.locale);
 const modes={strict:'Strict',warn:'Warn',disabled:'Disabled'};
 const help=mode=>t({
  strict:'Use an unused position for this matchup and clock. If none is available, pause. The color reversal always keeps its opening.',
  warn:'Pause before a repeat, even when a replacement is available. Choose how to proceed after the boards drain.',
  disabled:'Play scheduled repeats, even with missing historical positions. Repeats still count in the results and can affect ratings. Other tournaments keep their own rules.'
 }[mode]||'Unknown mode');
 function message(s,status){
  if(s.saving_error||status?.error)return t('Resolve the worker or saving error before resuming.');
  if(s.note?.startsWith('Opening history: '))return s.state==='draining'?t('Opening check stopped new starts. Waiting for the active boards to finish.'):t('Review the blocked opening before resuming.');
  if(s.dependency||s.state==='paused'&&s.note)return t('Review the reason for this pause.');
  if(s.settings.opening_protection==='disabled')return t('Repeat protection is disabled for this tournament. Repeated games can affect ratings.');
  if(s.settings.opening_protection==='warn')return t('Warn mode will pause this tournament before any repeated position.');
  return '';
 }
 const html=(tag,cls,body)=>'<'+tag+' class="'+cls+'">'+body+'</'+tag+'>';
 const p=text=>html('p','',esc(text));
 const row=(key,value)=>html('div','ea-health-row',html('span','',esc(t(key)))+html('b','',esc(String(value))));
 const box=(label,body)=>html('section','ea-health-box',html('h3','',esc(t(label)))+body);
 function delayLabel(kind){
  return t(({shared:'Shared delay',worker:'Worker delay',external:'External probe delay',
   loop:'Event loop delay',clear:'No detected delay',unknown:'Incomplete monitoring'})[kind]||'Unknown');
 }
 function timing(d){
  const list=d.delay_reviews||[];
  const status=t(({active:'Monitoring',starting:'Starting',unavailable:'Incomplete monitoring'})[d.probes]||'Unavailable');
  const rows=list.map((g,i)=>{
   const x=g.evidence,ev=x.events.find(e=>e.kind===x.kind);
   const text=delayLabel(x.kind)+(ev?' · '+(ev.shared_ms??ev.overlap_ms)+' ms':'')+
    (ev&&!ev.terminal&&['timeout','hang'].includes(g.reason)?' · '+t('Earlier search'):'');
   return '<button type="button" class="ea-review" data-review="'+i+'"><span>#'+fmt(g.number+1)+' · '+
    esc(g.white+' / '+g.black)+'</span><span>'+esc(t(g.reason.replaceAll('_',' ')))+'</span><span>'+
    esc(text)+'</span></button>';
  }).join('');
  const offset=d.review_offset||0;
  const nav=(offset?'<button type="button" data-review-page="'+(offset-100)+'">'+esc(t('Previous'))+'</button>':'')+
            (d.more_reviews?'<button type="button" data-review-page="'+(offset+100)+'">'+esc(t('Next'))+'</button>':'');
  return html('section','ea-health-match',row('Clock monitoring',status)+
   (list.length||offset?'<details><summary>'+esc(t('Timing review'))+' · '+(offset?fmt(offset+1)+'–':'')+fmt(offset+list.length)+(d.more_reviews?'+':'')+'</summary>'+
    p(t('Official games only. Time forfeits and watchdogs appear first. Open a game for search details.'))+
    (nav?html('div','ea-choices',nav):'')+
    '<div class="ea-reviews">'+rows+'</div></details>':p(t('No timing reviews recorded since monitoring began.'))));
 }
 function summary(d){
  const r=d.support,g=r.storage;
  const failureRows=d.failures.map(f=>p(f.name+' · '+f.reason+' · '+t('{0} attempts, {1} official',f.attempts,f.official))).join('');
  const heading=html('section','ea-health-status '+r.severity,
   html('small','',esc(t(d.headline)))+p(t(d.advice))+(d.detail?p(d.detail):''));
  const pair=d.pair?html('div','ea-health-match',
    html('b','',esc(d.pair.players.join(' vs ')))+p(t('Game {0} · {1} {2}',fmt(d.pair.number),r.paired?t('Pair'):t('Assignment'),fmt(d.pair.pair))+
    ' · '+[...new Set(d.pair.clocks.map(c=>tcText(c)))].join(' / '))+
    '<details><summary>'+esc(t('Starting position (FEN)'))+'</summary>'+html('code','',esc(d.pair.fen))+'</details>'):'';
  const resources=box('Scheduling',row('Boards',r.active_games+' / '+r.concurrency)+row('CPU budget',fmt(r.cpu_budget))+
   row('Memory budget',fmt(r.memory_budget_mb)+' MiB')+row('Available RAM',fmt(r.available_mb)+' MiB')+
   row('Pending games over budget',r.over_budget+' / '+r.pending_games_sampled)+
   d.conflicts.map(a=>p('#'+a.game+' · '+a.why)).join('')+
   (r.queue_hold?p(t('On hold in Tournament manager.')):''));
  const storage=box('Workspace',row('Free space',g.free_gib===null?t('Unknown'):fmt(g.free_gib)+' GiB')+row('Free-space reserve',fmt(g.reserve_gib)+' GiB')+
   row('Pending saves',fmt(r.saving_pending))+row('Official games',fmt(r.official))+
   row('Database',r.database_quick_check===null?t('Checking…'):r.database_quick_check?t('Quick check passed'):t('Check failed')));
  const opening=box('Openings',row('Protection',t(modes[r.protection]))+row('Original positions',fmt(r.opening_count))+
   row('Extra positions',fmt(r.supplement_count))+row('Exceptions used',fmt(r.exceptions_used))+row('Permissions pending',fmt(r.exceptions_pending))+
   row('Missing records in workspace',fmt(r.missing_records_in_workspace)));
  const failures=box('Engine checks',row('Recorded fingerprints checked',r.engine_files?fmt(r.engine_files.checked):t('Checking…'))+
    row('File issues',r.engine_files?fmt(r.engine_files.faults):'…')+
    (r.engine_files?.unverified?row('Without a fingerprint',fmt(r.engine_files.unverified)):'')+
    row('Official failure losses',fmt(r.official_failures))+
    (Object.entries(r.failure_attempts).filter(([,count])=>count).map(([reason,n])=>row(reason.replaceAll('_',' '),fmt(n))).join(''))+
    (d.file_issues.length?p(t('Check the original engine and network files. Restore the exact tested versions.')):'')+
    d.file_issues.map(v=>p(v.name+' · '+t(v.issue))).join('')+
    (d.failures.length?'<details><summary>'+esc(t('Failures by engine · first 12'))+'</summary>'+failureRows+'</details>':''));
  return heading+pair+'<div id="eaTiming">'+timing(d)+'</div><div id="diagDecisionSlot"></div>'+html('div','ea-health-grid',opening+storage+resources+failures);
 }
 function controls(d){
  const r=d.support,hold=d.pair;
  if(!d.can_change)return p(t('To change opening protection, pause and drain this tournament and resolve any saving or worker problems first.'));
  const replaceable=hold&&!hold.started&&['fixed','repeat','exhausted'].includes(r.opening_problem);
  const once=r.opening_problem==='missing'?t('Allow unverified position once'):r.paired?t('Allow this pair once'):t('Allow this game once');
  return ArenaI18n.h`<section class="ea-health-options"><h3>Opening options for this tournament</h3>
   <div class="ea-choices">${hold?'<button type="button" id="diagOnce">'+esc(once)+'</button>':''}
   ${hold&&r.protection!=='disabled'?'<button type="button" id="diagDisable">'+esc(t('Allow repeats for this tournament'))+'</button>':''}
   </div>
   ${replaceable?ArenaI18n.h`<details id="diagSupply"><summary>Supply additional openings</summary>
    <p>Choose a PGN, EPD, FEN or Polyglot file. New fallback positions are used only when the original selection would repeat. This includes fixed starts. Both colors keep the same position. Started pairs stay unchanged.</p>
    <div class="ea-choices"><button id="diagBrowse">Choose file…</button><span id="diagFilename"></span>
    <label for="diagDepth">Maximum plies</label><input id="diagDepth" type="number" min="0" step="1" value="${Number(d.depth)}">
    <button id="diagAdd" disabled>Add positions</button></div></details>`:''}
   <div class="ea-choices"><label for="diagMode">Protection</label><select id="diagMode">${Object.entries(modes).map(([value,label])=>'<option value="'+value+'" '+(value===r.protection?'selected':'')+'>'+esc(t(label))+'</option>').join('')}</select>
   <button id="diagApply" disabled>Change mode</button></div>
   <p id="diagHelp" class="caption">${esc(help(r.protection))}</p>
   <div id="diagConfirm" hidden></div></section>`;
 }
 let sequence=0;
 async function open(tid){
  if(!tid||tid!==state.tid)throw Error(t('Select a tournament first.'));
  const seq=++sequence,base='tournaments/'+tid;
  modal(t('Diagnose tournament'),'<div id="eaHealth"><div id="diagBody"></div><div id="diagControls"></div><p id="diagStatus" role="status"></p></div>',
   ArenaI18n.h`<button id="diagReload">Recheck</button><button disabled id="diagExport">Export support report</button>`);
  const root=$('#eaHealth'),dialog=$('#modal');
  const alive=()=>seq===sequence&&root.isConnected&&dialog.open;
  const status=text=>{if(alive())$('#diagStatus').textContent=text};
  const updateStatus=err=>{
   if(!alive()){notify(ArenaI18n.message(err.message),true);return}
   const node=$('#diagStatus');
   node.dataset.error='true';node.setAttribute('role','alert');
   status(ArenaI18n.message(err.message));node.scrollIntoView({block:'nearest'});
  };
  const close=$('#modalContent .modal-foot [data-close]');
  $('#diagReload').onclick=safely(()=>open(tid));
  status(t('Checking this tournament…'));
  try{
   const early=await api(base+'/diagnostics');
   if(!alive())return;
   function bind(report,ready){
    for(const button of root.querySelectorAll('[data-review]')){
     const g=report.delay_reviews[Number(button.dataset.review)];
     button.onclick=safely(()=>{sequence++;return gameDetail(g.id,g.aid)});
    }
    for(const button of root.querySelectorAll('[data-review-page]')){
     button.disabled=!ready;
     button.onclick=safely(async()=>{
      const page=await api(base+'/diagnostics?review_offset='+Number(button.dataset.reviewPage));
      if(!alive()||!button.isConnected)return;
      $('#eaTiming').innerHTML=timing(page);
      const details=$('#eaTiming details');
      if(details)details.open=true;
      bind(page,true);
     });
    }
   }
   $('#diagBody').innerHTML=summary(early);bind(early,false);
   if(early.support.state==='paused')close.textContent=t('Keep paused');
   status(t('Checking the database and engine files. Large workspaces can take a moment.'));
   const d=await api(base+'/diagnostics?files=1');
   if(!alive())return;
   const expanded=$('#diagBody .ea-health-match .ea-reviews')?.parentElement.open;
   $('#diagBody').innerHTML=summary(d);bind(d,true);
   const list=$('#diagBody .ea-health-match .ea-reviews');
   if(expanded&&list)list.parentElement.open=true;
   if(d.can_change)$('#diagDecisionSlot').append($('#diagControls'));
   $('#diagControls').innerHTML=controls(d);
   status(t('Support report excludes names, paths, IDs, moves, options and raw logs.'));
   $('#diagExport').disabled=false;
   $('#diagExport').onclick=()=>download('EngineArena-support.json',JSON.stringify(d.support,null,2));
   if(!d.can_change)return;
   close.textContent=t('Keep paused');
   const r=d.support,mode=$('#diagMode'),confirmBox=$('#diagConfirm');
   const change=()=>{
    confirmBox.hidden=true;
    $('#diagApply').disabled=mode.value===r.protection;
    $('#diagHelp').textContent=help(mode.value);
   };
   mode.onchange=change;
   const prepare=(decision,description)=>{
    const repeat=decision.action==='once'||decision.mode==='disabled';
    const warn=repeat?t('These games count normally and may affect your ratings. The original history stays intact.'):t('Existing results and ratings stay intact.');
    confirmBox.hidden=false;
    confirmBox.innerHTML=p(description)+' '+p(warn)+ArenaI18n.h`<div class="ea-choices">
     <button id="diagSave">Apply and stay paused</button>
     ${!d.managed?'<button class="primary" id="diagResume">'+esc(t('Apply and resume'))+'</button>':''}
     <button id="diagCancel">Cancel</button></div>`;
    $('#diagCancel').onclick=()=>{confirmBox.hidden=true};
    const apply=async resume=>{
     if(!alive()||state.tid!==tid)throw Error(t('Select this tournament again.'));
     const buttons=[...$('#modalContent').querySelectorAll('button,select,input')],initial=buttons.map(b=>b.disabled);
     buttons.forEach(b=>b.disabled=true);
     const prevent=e=>e.preventDefault();
     dialog.addEventListener('cancel',prevent);
     let saved=false;
     try{
      const statusBox=$('#diagStatus');
      delete statusBox.dataset.error;
      confirmBox.append(statusBox);
      status(t('Verifying and saving the decision…'));
      const result=await api(base+'/opening-decision',{...decision,revision:d.revision,ticket:d.pair?.ticket||null,confirmed:true});
      saved=true;
      if(resume)await api(base+'/action',{action:'start'});
      if(alive())dialog.close();
      await refreshTournament();
      const msg=result.added?t('Added {0} extra positions.',fmt(result.added)):t('Opening decision saved.');
      notify(msg+' '+(resume?t('Resume requested.'):d.managed?t('Resume from the queue or event controls.'):t('Tournament remains paused.')));
     }catch(err){
      if(alive())root.append($('#diagStatus'));
      if(saved&&alive()){$('#diagControls').replaceChildren();status(t('Saved. Resume separately. ')+ArenaI18n.message(err.message));}
      else updateStatus(err);
     }finally{
      dialog.removeEventListener('cancel',prevent);
      buttons.forEach((b,i)=>b.disabled=initial[i]);
     }
    };
    $('#diagSave').onclick=safely(()=>apply(false));
    if($('#diagResume'))$('#diagResume').onclick=safely(()=>apply(true));
    confirmBox.scrollIntoView({block:'nearest'});$('#diagCancel').focus({preventScroll:true});
   };
   $('#diagApply').onclick=()=>prepare({action:'mode',mode:mode.value},help(mode.value));
   if($('#diagOnce'))$('#diagOnce').onclick=()=>prepare({action:'once'},t('Allow just this assignment, including its color reversal and any retries. Future pairings keep their existing protection.'));
   if($('#diagDisable'))$('#diagDisable').onclick=()=>prepare({action:'mode',mode:'disabled'},help('disabled'));
   if($('#diagBrowse')){
    let path='';
    $('#diagBrowse').onclick=safely(async()=>{
     const [f]=await browse(false,false,'Opening files|*.pgn;*.epd;*.fen;*.bin|All files|*.*')||[];
     if(!f||!alive())return;
     path=f;$('#diagFilename').textContent=f.split(/[\\/]/).pop();confirmBox.hidden=true;$('#diagAdd').disabled=false;
    });
    $('#diagDepth').oninput=()=>{confirmBox.hidden=true};
    $('#diagAdd').onclick=()=>{
     const depth=$('#diagDepth');
     if(!path||!depth.value||!depth.reportValidity())return;
     prepare({action:'supply',path,depth:Number(depth.value)},t('Add fallback positions from {0} and use Strict protection. This can replace a repeated fixed start for future pairs.', $('#diagFilename').textContent));
    };
   }
  }catch(err){updateStatus(err)}
 }
 return {open,help,message,delayLabel};
})();
