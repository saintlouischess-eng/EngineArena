'use strict';
window.ArenaFinder=(()=>{
 const {button,iconOnly}=ArenaShell;
 const t=(key,...values)=>ArenaI18n.t(key,...values);
 const number=n=>Number(n).toLocaleString(ArenaI18n.locale);
 const el=(tag,cls='',text='')=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!=='')e.textContent=text;return e};
 const open=button(t('Find games'),'search','ea-tab ea-find-games');
 open.id='eaFindGames';open.title=t('Find games')+' · Ctrl+G';open.setAttribute('aria-keyshortcuts','Control+G');
 const menu=button(t('Find games'),'search');
 menu.id='eaFindFromList';$('#gameFilter').before(menu);
 const more=document.querySelector('.ea-desk-info');more.before(open);
 const previous=new Map();
 function numberField(title,value){
  const input=el('input');input.type='number';input.step='1';input.min='1';input.max='9007199254740991';
  input.value=value??'';input.placeholder='—';
  const label=el('label','',title);label.append(input);
  return {input,label};
 }
 function choice(title,options,current){
  const select=el('select');
  for(const [key,label] of options)select.add(new Option(label,key));
  if([...select.options].some(o=>o.value===current))select.value=current;
  const label=el('label','',title);label.append(select);
  return {select,label};
 }
 function resultLabel(result){return result==='1/2-1/2'?'½–½':result||'—'}
 function playerPicker(name,roster,tid,current,side){
  const wrap=el('div','ea-find-player'),search=el('input');
  search.type='search';search.placeholder=t('Filter by name or ID');search.setAttribute('aria-label',name+' · '+search.placeholder);
  const {select,label}=choice(name,[]);select.id='eaPlayer'+side;
  const desc=p=>'#'+(p.slot+1)+' · '+p.name;
  function update(items,selected){
    select.replaceChildren(new Option(t('All engines'),''));
    for(const p of items)select.add(new Option(desc(p),String(p.slot)));
    if(selected!=null&&items.some(p=>String(p.slot)===String(selected)))select.value=String(selected);
    else if(search.value.trim()&&items.length===1)select.selectedIndex=1;
    if(!items.length&&search.value.trim())select.replaceChildren(new Option(t('No matches'),''));
    select.disabled=!items.length&&!!search.value.trim();
  }
  update(roster.players,current);
  let timer,generation=0,pending=false;
  search.oninput=()=>{
   const q=search.value.trim().toLocaleLowerCase(ArenaI18n.locale);
   const selected=select.value,request=++generation;
   clearTimeout(timer);
   pending=false;
   if(roster.more&&q){
    pending=true;
    select.replaceChildren(new Option(t('Searching…'),''));select.disabled=true;
    timer=setTimeout(safely(async()=>{
     if(!wrap.isConnected)return;
     try{
      const r=await api('tournaments/'+tid+'/finder?view=roster&q='+encodeURIComponent(q));
      if(request!==generation||!wrap.isConnected)return;
      update(r.players,selected);
     }finally{
      if(request===generation&&wrap.isConnected){
       pending=false;select.dispatchEvent(new Event('change',{bubbles:true}));
      }
     }
    }),180);
   }else update(roster.players.filter(p=>/^#\d+$/.test(q)?q==='#'+(p.slot+1):!q||desc(p).toLocaleLowerCase(ArenaI18n.locale).includes(q)),selected);
  };
  wrap.append(label,search);return {wrap,select,search,pending:()=>pending};
 }
 async function show(tid=state.tid,restored=null){
  if(!tid)return;
  const base='tournaments/'+tid+'/finder';
  modal(t('Find games'),'<div id="eaFinder"></div>');
  const host=$('#eaFinder'),footer=$('#modal .modal-foot');
  const message=el('p','ea-find-status',t('Loading configurations…'));
  message.setAttribute('role','status');host.append(message);
  const filters=restored||previous.get(tid)||{};
  const query=new URLSearchParams({view:'roster',first:filters.first??'',second:filters.second??''});
  const roster=await api(base+'?'+query);
  if(!host.isConnected)return;
  const controls=el('div','ea-find-controls');
  const a=playerPicker(t('Engine'),roster,tid,filters.first,'A');
  const b=playerPicker(t('Opponent'),roster,tid,filters.second,'B');
  const orientation=choice(t('Color'),[['either',t('Either color')],['white',t('White')],['black',t('Black')]],filters.color);
  const outcome=choice(t('Result'),[['any',t('Any result')],['win',t('Engine wins')],['draw',t('Draw')],['loss',t('Engine losses')],['decisive',t('Decisive')],['white',t('White wins')],['black',t('Black wins')]],filters.result);
  const reason=choice(t('Termination'),[['',t('Any reason')],['failed',t('Failures')],['checkmate',t('Checkmate')],['timeout',t('Time forfeit')],['crash',t('Crash')],['illegal_move',t('Illegal move')],['stalemate',t('Stalemate')],['threefold_repetition',t('Threefold repetition')],['manual_adjudication',t('Manual adjudication')]],filters.reason);
  const pair=numberField(t('Opening pair'),filters.pair);pair.input.id='eaPairNumber';
  const game=numberField(t('Game number'),filters.number);game.input.id='eaGameNumber';
  const marked=el('input');marked.type='checkbox';marked.id='eaJustSaved';marked.checked=filters.marked==='1';
  const label=el('label','ea-marked');
  label.append(marked,t('Bookmarks')+' ('+number(roster.marks)+')');
  const find=button(t('Find games'),'search','primary'),clear=button(t('Clear')),prev=button(t('Newer')),next=button(t('Older'));
  find.id='eaSearchGames';prev.id='eaNewer';next.id='eaOlder';
  controls.append(a.wrap,b.wrap,orientation.label,outcome.label,reason.label);
  const line=el('div','ea-find-line');
  if(roster.paired)line.append(pair.label);
  line.append(game.label,label,clear,find);
  const view=el('div','ea-find-list');
  host.prepend(controls,line);
  host.append(view);
  const pages=el('div','ea-find-pages');pages.append(prev,next);footer.prepend(pages);
  const cursors=[{}];let position=0,following=null,run=0;
  const params=()=>({
   first:a.select.value,second:b.select.value,color:orientation.select.value,result:outcome.select.value,
   reason:reason.select.value,number:game.input.value,pair:pair.input.value,marked:marked.checked?'1':'0'
  });
  const sync=()=>{
   const enabled=a.select.value!=='';
   b.select.disabled=!enabled||b.pending()||!!(b.search.value&&!b.select.options[1]);b.search.disabled=!enabled;orientation.select.disabled=!enabled;
   if(!enabled){b.select.value='';orientation.select.value='either';if(['win','loss'].includes(outcome.select.value))outcome.select.value='any'}
   for(const option of outcome.select.options)if(['win','loss'].includes(option.value))option.disabled=!enabled;
  };
  a.select.onchange=sync;a.search.addEventListener('input',()=>setTimeout(sync,0));sync();
  async function load(reset=false){
   if(!game.input.reportValidity()||!pair.input.reportValidity())return;
   if(a.pending()||b.pending()){message.textContent=t('Searching…');return}
   if(reset){cursors.splice(1);position=0;view.scrollTop=0}
   sync();const q=params(),current=++run;
   previous.set(tid,q);if(previous.size>8)previous.delete(previous.keys().next().value);
   prev.disabled=true;next.disabled=true;find.disabled=true;
   message.textContent=t('Searching…');
   if(a.select.disabled&&a.search.value||b.select.disabled&&b.search.value&&a.select.value){
    message.textContent=t('No matches');find.disabled=false;view.replaceChildren();return;
   }
   for(const item of [a,b])if(item.search.value.trim()&&!item.select.disabled&&item.select.value===''){
    message.textContent=t('Select an engine from the matching names.');find.disabled=false;view.replaceChildren();item.select.focus();return;
   }
   try{
    const r=await api(base+'?'+new URLSearchParams({...q,...cursors[position]}));
    if(!host.isConnected||run!==current)return;
    following=r.next;
    message.textContent=roster.name+' · '+(q.marked==='1'?t('Saved attempts'):t('Official games'))+
         ' · '+(r.items.length?t('{0} shown, highest game number first',number(r.items.length)):t('No matches'));
    view.replaceChildren();
    if(!r.items.length){
     view.append(el('p','ea-empty-filter',t('No games match these filters.')));
    }else{
     const table=el('table'),head=el('thead'),tr=el('tr'),body=el('tbody');
     for(const value of [t('Game'),t('White'),t('Black'),t('Result'),t('Plies'),t('Termination'),t('Opening pair')]){
      const th=el('th','',value);th.scope='col';tr.append(th);
     }
     head.append(tr);table.append(head,body);view.append(table);
     for(const item of r.items){
      const row=el('tr');const cell=el('td');
      const gameBtn=button((item.note!==null?'★ ':'')+'#'+number(item.number+1));
      gameBtn.dataset.gid=item.id;
      gameBtn.onclick=safely(()=>gameDetail(item.id,item.attempt));
      gameBtn.title=item.opening||t('Replay');
      cell.append(gameBtn);
      const players=[item.white_name,item.black_name].map(name=>el('td','ea-find-name',name));
      const reasonText=el('td','ea-find-reason',ArenaI18n.message((item.reason||item.mode||'').replaceAll('_',' ')));
      if(!item.is_official)reasonText.append(el('small','',t('Not official')+' · '+t('Attempt')+' '+item.seq));
      const pairCell=el('td');
      if(roster.paired&&item.is_official){
       const link=button(number(item.pair_no+1)+' · '+(item.leg+1));link.dataset.pair=item.pair_no+1;
       link.title=t('View both colors');link.onclick=safely(()=>pairView(tid,item.pair_no+1));pairCell.append(link);
      }else pairCell.textContent='—';
      row.append(cell,...players,el('td','ea-find-result',resultLabel(item.result)),el('td','',number(item.plies)),reasonText,pairCell);
      body.append(row);
      if(item.note){
       const note=el('tr','ea-find-note'),td=el('td','',item.note);td.colSpan=7;note.append(td);body.append(note);
      }
     }
    }
    view.scrollTop=0;prev.disabled=position===0;next.disabled=!following;
   }catch(error){if(current===run){message.textContent=error.message;view.replaceChildren();following=null}}
   finally{if(current===run)find.disabled=false}
  }
  const dirty=()=>{
   ++run;find.disabled=false;prev.disabled=next.disabled=true;
   message.textContent=t('Apply the filters to update the list.');
  };
  controls.addEventListener('change',dirty);line.addEventListener('change',dirty);
  controls.addEventListener('input',dirty);line.addEventListener('input',dirty);
  find.onclick=()=>load(true);
  clear.onclick=()=>{previous.delete(tid);safely(show)(tid,{})};
  prev.onclick=()=>{if(position>0){--position;load()}};
  next.onclick=()=>{if(following){cursors[++position]=following;load()}};
  host.onkeydown=e=>{if(e.key==='Enter'&&e.target.matches('input[type=search],input[type=number]')){e.preventDefault();load(true)}};
  await load();
 }
 function returnAction(tid){const back=button(t('Find games'),'search','subtle');back.onclick=safely(()=>show(tid));return back}
 async function pairView(tid,index){
  const route='tournaments/'+tid+'/opening-pair/'+index;
  const info=await api(route);
  modal(t('Opening pair')+' '+number(info.pair),'<div id="eaPair"></div>');
  const host=$('#eaPair'),footer=$('#modal .modal-foot');
  const first=info.games[0],second=info.games[1];
  const heading=el('div','ea-pair-label');
  heading.append(el('span','',info.name),el('span','',first.opening));
  const label=el('div','ea-pair-result');
  if(info.first_engine_score!==null){
   const format=n=>n===.5?'½':n===1.5?'1½':String(n);
   label.append(el('strong','',first.white_name),el('b','',format(info.first_engine_score)+' – '+format(2-info.first_engine_score)),el('strong','',first.black_name));
  }else label.textContent=info.complete?t('Complete pair'):t('No complete reversed-color pair yet.');
  const grid=el('div','ea-pair-grid');
  host.append(heading,label,grid);
  for(const g of info.games){
   const tile=el('article');
   const top=el('div','ea-pair-top');const replay=button(t('Replay'),'history','subtle');
   replay.disabled=!g.official;replay.onclick=safely(()=>gameDetail(g.id,g.official));
   top.append(el('span','',t('Game')+' '+number(g.number+1)),el('strong','',resultLabel(g.result)),replay);
   const board=el('div','ea-pair-board');updateBoard(board,g.fen,g.last_move||'');
   const caption=el('p','',g.official?
     [ArenaI18n.message(g.reason.replaceAll('_',' ')),g.last_san,t('{0} plies',number(g.plies))].filter(Boolean).join(' · '):
     t('Awaiting an official result'));
   const name=side=>el('div','ea-pair-player',t(side==='white'?'White':'Black')+' · '+g[side+'_name']);
   tile.append(top,name(state.flip?'white':'black'),board,name(state.flip?'black':'white'),caption);grid.append(tile);
  }
  const exportButton=button(t('Export both games'),'export','primary');exportButton.disabled=!info.complete;
  exportButton.title=t('Engine testing')+' · PGN';exportButton.id='eaExportPair';
  exportButton.onclick=safely(async()=>{
   const result=await savePgn('/api/'+route+'?export=pgn','opening-pair-'+info.pair+'.pgn');
   if(result.path)notify(t('Saved ')+result.path);
  });
  footer.prepend(returnAction(tid),exportButton);
 }
 function clockEvidence(host,attempt){
  const x=attempt?.clock_audit;
  host.replaceChildren();host.hidden=!x;
  if(!x)return;
  const ms=value=>Math.abs(value)>0&&Math.abs(value)<.000001?
     (value<0?'−':'')+'<0.001 ms':
     ArenaI18n.number(value*1000,{minimumFractionDigits:0,maximumFractionDigits:3})+' ms';
  const heading=el('div','ea-time-title');
  const side=t(x.side==='white'?'White':'Black');
  heading.append(ArenaShell.icon('presets'),el('strong','',t('Clock audit')+' · '+side));
  const reason=attempt.reason==='hang'?t('Search watchdog'):t('Time forfeit');
  heading.append(el('span','',reason));
  const values=el('div','ea-time-details');
  const fact=(label,v)=>{
   if(!Number.isFinite(v))return;
   const line=el('div');line.append(el('small','',label),el('strong','',ms(v)));values.append(line);
  };
  fact(t('Clock before search'),x.clock_before);
  fact(t('Tolerance'),x.tolerance);
  fact(t('Overhead'),x.overhead);
  fact(t('Allowance'),x.allowance);
  fact(x.kind==='deadline'?t('Waited'):t('Reply time'),x.kind==='before_search'?null:x.elapsed);
  fact(t('Late by'),x.late_by);
  fact(t('Handling after receipt'),x.processed_after);
  fact(t('Quit command at'),x.quit_at);
  fact(t('Pipe timestamp'),x.pipe_at);
  const description=x.kind==='deadline'?t('No reply was available at the deadline. Wait time is not a move receipt.'):
     x.kind==='before_search'?t('No search was sent. The available time was already exhausted.'):
     t('The reply arrived after the limit. Time spent handling it is excluded.');
  host.append(heading,values,el('p','',description));
  if(x.after_quit)host.append(el('p','',t('The reader observed a move after shutdown began. The quit command may have prompted the reply.')));
  if(x.legacy)host.append(el('small','',t('Times from the original termination message are rounded.')));
 }
 function replay(g){
  const picker=$('#attemptPicker');
  if(!picker)return;
  const title=$('#dialogTitle'),header=title.parentElement;
  const pairButton=button(t('View pair'),'boards');
  const noteButton=button(t('Bookmark'),'history');
  pairButton.id='eaViewPair';noteButton.id='eaBookmark';
  const back=returnAction(g.tid);
  header.querySelector('[data-close]').before(back,pairButton,noteButton);
  pairButton.hidden=!(g.paired??state.snapshot?.settings?.paired)||g.invalid===1;
  pairButton.onclick=safely(()=>pairView(g.tid,g.pair_no+1));
  const panel=el('div','ea-note-editor'),input=el('textarea');
  panel.hidden=true;input.rows=2;input.maxLength=1600;input.placeholder=t('Private note for this attempt');input.setAttribute('aria-label',input.placeholder);
  const save=button(t('Save bookmark'),null,'primary'),remove=button(t('Remove'),null,'danger-quiet'),hint=el('span','caption');
  save.id='eaBookmarkSave';remove.id='eaBookmarkRemove';input.id='eaBookmarkText';
  hint.textContent=t('Bookmarks are private to this workspace and stay out of PGNs.');
  panel.append(input,hint,remove,save);
  $('#modal .modal-body').prepend(panel);
  const chosen=()=>g.attempts[Number(picker.value)];
  const evidence=el('div','ea-clock-evidence');evidence.id='eaClockEvidence';
  $('#attemptResult').after(evidence);
  function refresh(){
   const a=chosen();panel.hidden=true;noteButton.hidden=!a;
   clockEvidence(evidence,a);
   if(a?.cpu_assignment){
    evidence.hidden=false;
    evidence.append(el('p','',t('CPU affinity at launch')+' · '+['white','black'].map(side=>
     t(side==='white'?'White':'Black')+' '+(a.cpu_assignment[side]?.join(', ')||'—')).join('    /    ')));
   }
   if(a?.delay_review){
    const review=a.delay_review;
    evidence.hidden=false;
    const heading=el('div','ea-time-title');
    heading.append(ArenaShell.icon('presets'),el('strong','',t('Timing review')),
                   el('span','',ArenaDiagnostics.delayLabel(review.kind)));
    evidence.append(heading);
    if(!review.complete)evidence.append(el('p','',t('Monitoring did not cover the entire game.')));
    if(review.events.length){
     evidence.append(el('p','',t('A delay overlapped play. This alone does not prove it changed the result.')));
     const details=el('details');
     details.append(el('summary','',t('Probe observations')+' · '+review.observations));
     for(const e of review.events){
      const ms=e.shared_ms??e.overlap_ms;
      details.append(el('p','',[e.utc,t(e.side==='white'?'White':'Black'),t('Ply')+' '+e.ply,
       ArenaDiagnostics.delayLabel(e.kind),ms+' ms',e.terminal?t('Final search'):t('Completed search')].join(' · ')));
     }
     if(review.observations>review.events.length)details.append(el('p','',t('Showing the 16 priority observations.')));
     evidence.append(details);
    }
   }
   if(!a)return;
   noteButton.classList.toggle('ea-starred',!!a.bookmark);
   noteButton.querySelector('span').textContent=a.bookmark?'★ '+t('Saved'):t('Bookmark');
   input.value=a.bookmark?.note||'';remove.hidden=!a.bookmark;
   noteButton.title=a.bookmark?.note||t('Private note for this attempt');
  }
  noteButton.onclick=()=>{panel.hidden=!panel.hidden;if(!panel.hidden){panel.scrollIntoView({block:'nearest'});input.focus()}};
  const apply=saved=>safely(async()=>{
   const a=chosen();if(!a)return;
   const value=await api('tournaments/'+g.tid+'/games/'+g.id+'/bookmark/'+a.id,{saved,note:input.value});
   if(!picker.isConnected)return;
   a.bookmark=value.saved?{note:value.note}:null;refresh();
  });
  save.onclick=apply(true);remove.onclick=apply(false);picker.addEventListener('change',refresh);refresh();
 }
 open.onclick=menu.onclick=safely(()=>show());
 document.addEventListener('keydown',e=>{
  if(e.ctrlKey&&!e.altKey&&e.key.toLowerCase()==='g'&&state.tid&&!document.querySelector('dialog[open]')){
   e.preventDefault();open.click();
  }
 });
 return {show,pairView,replay};
})();
