'use strict';
// All copy/check requests are served by the authenticated local worker.
// Paths, diagnostic messages and names are text nodes, never HTML commands.
window.ArenaStorage=(()=>{
 const {button,icon}=ArenaShell;
 const t=(k,...args)=>ArenaI18n.t(k,...args);
 const count=n=>(n||0).toLocaleString(ArenaI18n.locale);
 const bytes=n=>Number.isFinite(n)?ArenaFormat.bytes(n):'—';
 const node=(tag,style,text)=>{const e=document.createElement(tag);if(style)e.className=style;if(text)e.textContent=text;return e};
 const set=(el,val)=>{if(el.textContent!==val)el.textContent=val};
 const desktop=!!window.chrome?.webview;
 const health=$('#health'),main=node('section','ea-data panel');main.id='eaData';
 const head=node('div','ea-data-head');
 const heading=node('div','ea-storage-heading');
 heading.append(icon('disk'),node('h2','',t('Workspace storage')));
 const actions=node('div','ea-data-actions');
 const verify=button(t('Verify files'),'shield'),copy=button(t('Make compact copy'),'archive','primary');
 const open=button(t('Open workspace'),'files'),openCopy=button(t('Open copy'),'arrow','primary');
 const pin=button(t('Use at startup'),'check');
 verify.id='eaVerify';copy.id='eaMakeCopy';open.id='eaOpenWorkspace';pin.id='eaUseAtStartup';openCopy.id='eaOpenCopy';
 for(const b of [open,pin,openCopy])b.hidden=!desktop;
 actions.append(open,pin,verify,copy);head.append(heading,actions);
 const totals=node('div','ea-storage-stats');
 const volume=node('div','ea-volume'),free=node('div','ea-free'),track=node('div','ea-meter'),legend=node('div','ea-legend');
 const usedLabel=node('small','',t('Total managed storage')),used=node('strong','','—'),freeValue=node('strong','','—');
 const mainPath=node('code','ea-data-location');
 volume.append(usedLabel,used,mainPath);
 free.append(node('small','',t('Free drive space')),freeValue);
 totals.append(volume,free);
 const sections=[
  ['database_bytes',t('Working database'),'#739deb'],['archive_bytes',t('Game history'),'#43c69e'],
  ['backup_bytes',t('Recovery backups'),'#a68bfa'],['pgn_bytes',t('PGN files'),'#e9b664'],
  ['wal_bytes',t('Transaction journal'),'#e17c8d'],['temporary_bytes',t('Temporary cleanup files'),'#8394ac']
 ].map(([field,label,color])=>{
  const item=node('div','ea-legend-entry'),row=node('span'),mark=node('i'),value=node('b','','—');
  row.append(mark,label);mark.style.backgroundColor=color;item.append(row,value);legend.append(item);
  const segment=node('i');segment.style.backgroundColor=color;track.append(segment);
  return {field,label,item,value,segment};
 });
 const details=node('div','ea-archive-line'),worker=node('div','ea-worker-load');
 const progress=node('div','ea-storage-job');progress.hidden=true;
 const statusText=node('div','ea-copy-state');statusText.setAttribute('role','status');statusText.setAttribute('aria-live','polite');
 const statusTitle=node('strong'),statusNote=node('p','caption'),progressBar=node('progress');
 progressBar.max=100;progressBar.setAttribute('aria-label',t('Operation progress'));
 const stop=button(t('Stop at checkpoint'),'pause');
 stop.id='eaStopStorage';
 statusText.append(statusTitle,statusNote,progressBar);
 const jobActions=node('div','ea-data-actions');jobActions.append(stop,openCopy);
 progress.append(statusText,jobActions);
 main.append(head,totals,track,legend,details,progress,worker);health.prepend(main);
 const settingsPanel=$('.storage-panel');
 const controls=node('div','ea-recovery-controls');
 for(const child of [...settingsPanel.children]){
  if(child.classList.contains('panel-title'))continue;
  controls.append(child);
 }
 settingsPanel.append(controls);
 const earlier=$('#storageUsage');if(earlier)earlier.hidden=true;
 const foot=node('p','caption',t('Copy the entire workspace when moving computers. The database, records and backups belong together.'));
 controls.append(foot);
 let data=null,running=false,saveTarget='',lastReport='';
 const reserve=node('div','dialog-error ea-reserve');
 reserve.setAttribute('role','alert');reserve.hidden=true;
 const reserveText=node('span'),drive=button(t('Worker & recovery'),'disk');
 drive.onclick=()=>$('aside [data-view="health"]').click();
 reserve.append(reserveText,drive);$('#storageWarning').after(reserve);
 function status(s){
  running=!!(s.active_games||s.player_active||s.maintenance);
  const guard=s.space_reserve;
  reserve.hidden=!guard?.low;
  if(guard?.low){
   set(reserveText,guard.free==null?t('Free space could not be measured. Check the workspace drive before resuming.'):
     t('Free space fell below the workspace reserve. Review disk space before resuming.')+' '+bytes(guard.free)+' / '+bytes(guard.threshold))
  }
  if(state.view!=='health')return;
  const m=s.durability?.moves,r=s.durability?.results;
  const list=[[t('Worker memory'),bytes(s.worker_rss_bytes)]];
  if(m?.samples){
   list.push([t('Move save · p95'),ArenaI18n.number(m.p95_ms,{maximumFractionDigits:2})+' ms']);
   list.push([t('Moves per commit'),ArenaI18n.number(m.committed/Math.max(1,m.batches),{maximumFractionDigits:1})]);
   list.push([t('Result queue'),count(r?.pending)]);
  }
  if(s.processes?.reused_processes)list.push([t('Process reuses'),count(s.processes.reused_processes)]);
  if(s.backup?.history_reused_bytes)list.push([t('History reused'),bytes(s.backup.history_reused_bytes)]);
  const key=JSON.stringify(list);
  if(lastReport!==key){
   worker.replaceChildren();lastReport=key;
   for(const [k,v] of list){const item=node('span');item.append(node('span','',k),node('strong','',v));worker.append(item)}
   worker.title=t('The 95th percentile uses the most recent 512 move saves. This time is outside the engine clock.');
  }
  main.classList.toggle('ea-in-play',running);
 }
 function render(s){
  data=s;
  if(!s)return;
  set(used,bytes(s.total_bytes));set(mainPath,s.workspace_folder||'');
  mainPath.title=s.workspace_folder||'';
  set(freeValue,bytes(s.free_disk_bytes));
  for(const part of sections){
   const amount=s[part.field]||0;
   set(part.value,bytes(amount));
   part.segment.style.flexGrow=String(amount);
   part.segment.hidden=amount===0;part.segment.title=part.label+' · '+bytes(amount);
  }
  const a=s.archive;
  if(a){
   const bits=a.attempts?
    [t('{0} archived attempts',count(a.attempts)),t('{0} plies',count(a.plies)),t('{0} history files',count(a.files)),
     t('Move data')+' '+bytes(a.move_bytes),t('Diagnostics')+' '+bytes(a.log_bytes)]:
    [t('A compact copy separates completed game history from the working database.')];
   if(a.omitted)bits.push(t('{0} routine protocol lines omitted by choice',count(a.omitted)));
   set(details,bits.join('  ·  '));
  }
  const m=s.maintenance||{};
  const job=['compact','verify'].includes(m.action);
  verify.disabled=copy.disabled=!!m.busy;
  pin.disabled=open.disabled=!!m.busy;
  progress.hidden=!job&&!s.last_copy;
  if(!progress.hidden){
   const path=m.destination||s.last_copy;
   if(path&&m.action==='compact')saveTarget=path;
   const failed=!!m.error;
   progress.classList.toggle('ea-job-error',failed);
   set(statusTitle,failed?t('Operation stopped'):job?ArenaI18n.message(m.phase):t('Compact copy ready'));
   const report=m.report;
   const summary=[];
   if(failed)summary.push(m.error);
   else if(m.busy){
    if(Number.isFinite(m.percent))summary.push(ArenaI18n.number(m.percent,{maximumFractionDigits:1})+'%');
    if(m.attempts)summary.push(t('{0} of {1} attempts',count(m.copied),count(m.attempts)));
    if(m.to_check)summary.push(t('{0} of {1} databases',count(m.checked),count(m.to_check)));
    if(m.elapsed_seconds)summary.push(ArenaResults.duration(m.elapsed_seconds));
   }else if(m.stopped){
    if(m.action==='compact')summary.push(t('Choose the same destination to resume. The original is unchanged.'));
   }else if(report&&m.action==='compact'){
    summary.push(t('{0} attempts',count(report.counts.attempts)),t('Working database')+' '+bytes(report.database_bytes),
                 t('Game history')+' '+bytes(report.records_bytes),t('Verified recovery')+' '+bytes(report.recovery_bytes));
    if(report.external_outputs_disconnected)summary.push(t('External PGN output is disconnected in the copy.'));
   }else if(report&&m.action==='verify'){
    summary.push(t('{0} databases checked',count(report.verified_databases)),
                 t('{0} history files checked',count(report.verified_archives)));
   }
   if(path&&(!m.busy||m.action==='compact'))summary.push(path);
   set(statusNote,summary.join(' · '));
   progressBar.hidden=!m.busy;
   if(!Number.isFinite(m.percent))progressBar.removeAttribute('value');else progressBar.value=m.percent;
   openCopy.hidden=!desktop||!s.last_copy||m.busy||!!failed||!!m.stopped;
   stop.hidden=!m.busy||!job;
   stop.disabled=false;
  }
 }
 async function start(payload){
  await api('storage',payload);storageBusy=true;$('#modal').close();await refreshStorage();
 }
 stop.onclick=safely(async()=>{
  const response=await api('storage',{action:'stop'});
  if(response.stopping)set(statusNote,t('Finishing the current checkpoint…'));
 });
 function modalLine(title,text){
  return '<div class="ea-copy-fact"><strong>'+esc(title)+'</strong><span>'+esc(text)+'</span></div>';
 }
 const readyText=()=>running?t('Pause and drain all games and experiments first.'):t('Play remains paused during this operation.');
 verify.onclick=safely(async()=>{
  modal(t('Verify workspace files'),'<div class="ea-copy-dialog">'+
   modalLine(t('Verification'),t('Check the database, game history and each recovery copy, including checksums and record references.'))+
   modalLine(t('Before starting'),readyText())+
   modalLine(t('Workspace'),data?.workspace_folder||'')+'</div>',
   '<button class="primary" id="eaVerifyConfirm">'+esc(t('Start verification'))+'</button>');
  $('#eaVerifyConfirm').onclick=safely(()=>start({action:'verify'}));
 });
 copy.onclick=safely(async()=>{
  if(!data)render(await api('storage'));
  const target=saveTarget||data.copy_suggestion;
  const working=data.database_bytes+data.archive_bytes;
  const reserve=2.35*working+data.pgn_bytes+512*1024*1024;
  modal(t('Make a compact copy'),'<div class="ea-copy-dialog">'+
    modalLine(t('Original workspace'),data.workspace_folder)+
    '<p class="ea-copy-intro">'+esc(t('This creates a separate workspace. Games, ratings, clocks and existing diagnostics are retained. Your current folder stays in place.'))+'</p>'+
    '<label for="eaDestination">'+esc(t('New workspace folder'))+'</label><div class="ea-copy-path"><textarea id="eaDestination" rows="2" autocomplete="off" spellcheck="false"></textarea><button id="eaChooseParent">'+esc(t('Choose parent folder'))+'</button></div>'+
    '<p class="caption">'+esc(t('Choose a new folder outside this workspace. To resume an interrupted copy, use the same destination.'))+'</p>'+
    modalLine(t('Space to plan for'),t('Allow about {0} of temporary free space. Actual needs depend on the saved games and may differ.',bytes(reserve)))+
    modalLine(t('Before starting'),readyText())+
    modalLine(t('After copying'),t('Open the new folder with Engine Arena 2 or later. External PGN destinations must be reconnected in the copy.'))+
    '</div>','<button id="eaCopyConfirm" class="primary">'+esc(t('Create or resume copy'))+'</button>');
  const input=$('#eaDestination');input.required=true;input.value=target;
  $('#eaChooseParent').onclick=safely(async()=>{
   const [base]=await browse(true);if(!base)return;
   const basename=input.value.split(/[\\/]/).filter(Boolean).at(-1)||'EngineArena-Compact';
   input.value=base.replace(/[\\/]$/,'')+(base.includes('\\')?'\\':'/')+basename;
  });
  $('#eaCopyConfirm').onclick=safely(async()=>{
   if(!input.reportValidity())return;
   await start({action:'compact',destination:input.value.trim()});
  });
 });
 function desktopCommand(type){
  if(desktop)window.chrome.webview.postMessage({type});
 }
 open.onclick=()=>desktopCommand('openWorkspace');
 openCopy.onclick=()=>desktopCommand('openCompactCopy');
 pin.onclick=()=>desktopCommand('setStartupWorkspace');
 if(desktop)window.chrome.webview.addEventListener('message',e=>{
  if(e.data?.type==='workspaceResult')notify(e.data.message,!!e.data.error);
 });
 function wireSetup(root,draft){
  const budget=$('#tconcurrency')?.closest('.editor-section');
  if(!budget||$('#tRecording'))return;
  const group=node('div','ea-recording');
  group.innerHTML='<div class="ea-record-title"><label for="tRecording">'+esc(t('Game recording'))+'</label><select id="tRecording"></select></div>'+
    '<p id="eaRecordingHint" class="caption"></p>'+
    '<div id="eaReuseGroup"><label><input type="checkbox" id="tReuseProcesses"> '+esc(t('Reuse engine processes between games'))+'</label>'+
    '<p class="caption">'+esc(t('Optional for two-engine CPU matches with pondering off. Both engines must offer Clear Hash. Reuse sends Clear Hash, ucinewgame and isready. Fresh processes remain the default.'))+'</p>'+
    '<p id="eaReuseAlert" class="caption" hidden>'+esc(t('Process reuse can change playing conditions. It is marked in testing PGNs and recorded as a separate rating configuration.'))+'</p></div>';
  budget.append(group);
  const policy=$('#tRecording'),reuse=$('#tReuseProcesses');
  const descriptions={
   auto:[t('Automatic'),t('Use compact history for new tournaments with 10,000 or more scheduled games and for compact workspaces. All saved diagnostics are kept.')],
   archive:[t('Compact archive'),t('Keep every saved move, evaluation, clock, PGN and diagnostic line in checked history files.')],
   lean:[t('Competition logs'),t('Keep moves, evaluations, clocks, final PVs, PGNs and fault evidence. Omit routine search and position chatter on successful first attempts. Omitted lines cannot be recovered.')],
   classic:[t('Classic storage'),t('Keep history inside SQLite. Large events take longer to back up.')]
  };
  for(const [key,row] of Object.entries(descriptions))policy.add(new Option(row[0],key));
  policy.value=draft?.settings?.recording_mode||'auto';reuse.checked=!!draft?.settings?.reuse_engines;
  function refresh(){
   const ready=$('#tformat').value==='match'&&!$('#tponder').checked;
   reuse.disabled=!ready;
   $('#eaReuseGroup').hidden=!ready;
   $('#eaReuseAlert').hidden=!ready||!reuse.checked;
   set($('#eaRecordingHint'),(descriptions[policy.value]||descriptions.auto)[1]);
   group.classList.toggle('ea-light-recording',policy.value==='lean');
  }
  for(const e of [policy,reuse,$('#tformat'),$('#tponder')])e.addEventListener('change',refresh);
  refresh();return refresh;
 }
 function setupSettings(){
  const reuse=$('#tReuseProcesses');
  return {recording_mode:$('#tRecording')?.value||'auto',reuse_engines:!!(reuse?.checked&&!reuse.disabled)};
 }
 return {status,render,wireSetup,setupSettings};
})();
