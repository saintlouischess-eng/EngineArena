'use strict';
// Secondary workspaces share the existing actions and validation. Only render
// the page of stored positions being viewed, never a board for every FEN.
window.ArenaSections=(()=>{
 const {button,icon}=ArenaShell;
 const t=(key,...args)=>ArenaI18n.t(key,...args);
 const n=i=>Number(i).toLocaleString(ArenaI18n.locale);
 const el=(tag,cls='',value)=>{
  const e=document.createElement(tag);if(cls)e.className=cls;if(value!==undefined)e.textContent=value;return e
 };
 const set=(node,value)=>{if(node.textContent!==value)node.textContent=value};
 const make=(label,key,fn,cls='')=>{const b=button(label,key,cls);b.onclick=fn;return b};
 const styleButton=(b,key,label)=>{
  b.classList.add('ea-btn');
  b.replaceChildren(icon(key),el('span','',label||b.textContent.replace(/^[+＋]\s*/,'').trim()));
 };
 const go=view=>$('aside [data-view="'+view+'"]')?.click();
 const info=(e,key,label)=>{
  const item=el('span','ea-setting');
  item.append(icon(key),el('span','',label));e.append(item)
 };
 const library=$('#presets');
 const shortcuts=el('div','ea-preset-choices');
 const heading=el('div','ea-rule-label');
 heading.append(icon('presets'),el('strong','',t('Clock presets')));
 shortcuts.append(heading);
 for(const [name,control] of ArenaTools.clockPresets()){
  const b=make(name,null,()=>{
   editPreset();
   const box=$('#presetName');if(!box)return;
   box.value=name;
   const wrap=el('div');
   wrap.innerHTML=tcEditor('ptc',structuredClone(control));
   $('#ptc').replaceWith(...wrap.childNodes);wireTc('ptc');
  });
  b.title=control.kind==='staged'?t('40 moves in 15 minutes, repeating'):tcText(control);
  shortcuts.append(b)
 }
 const title=library.querySelector('.panel-title');
 title.after(shortcuts);
 styleButton($('#savePreset'),'plus');styleButton($('#newPosition'),'plus');
 $('#savePreset').classList.add('primary');
 async function useInSetup(row,isOpening){
  await newTournament();
  if(!$('#tname')||!$('#modal').open)return;
  if(isOpening){
   const selected=$('#tsavedPosition');
   selected.value=row.name;
   if(selected.value!==row.name)throw Error(t('The saved position has changed. Reopen setup.'));
   $('#topeningSource').value='saved';
   $('#topeningSource').dispatchEvent(new Event('change',{bubbles:true}));
   selected.dispatchEvent(new Event('change',{bubbles:true}));
   $('.dialog-index [data-step="04"]')?.click();
  }else{
   const index=state.presets.findIndex(p=>p.name===row.name&&JSON.stringify(p.settings)===JSON.stringify(row.settings));
   if(index===-1)throw Error(t('The saved preset changed. Reopen setup.'));
   const select=$('#tpreset');select.value=String(index);
   select.dispatchEvent(new Event('change',{bubbles:true}));
   $('#tponder')?.dispatchEvent(new Event('change',{bubbles:true}));
   $('.dialog-index [data-step="03"]')?.click()
  }
 }
 function preset(p,i){
  const card=el('article','preset ea-preset'),data=p.settings;
  const top=el('div','ea-preset-head');
  top.append(el('h3','',p.name),el('span','ea-clock-label',tcText(data.time_control)));
  const tags=el('div','ea-set-tags');
  info(tags,'engines',t('Threads per engine')+'  '+n(data.threads||1));
  info(tags,'disk',n(data.hash||1024)+' MB');
  info(tags,'boards',data.paired?t('Paired openings'):t('Single games'));
  info(tags,'analysis',t('Ponder')+' '+t(data.ponder?'On':'Off'));
  const row=el('div','ea-preset-actions');
  const edit=make(t('Edit'),null,()=>editPreset(p));edit.dataset.editPreset=i;
  const copy=make(t('Save a copy'),null,()=>editPreset(p,true));copy.dataset.copyPreset=i;
  const del=make(t('Delete…'),null,()=>deletePreset(p),'danger-quiet');del.dataset.deletePreset=i;
  const use=make(t('Use in setup'),'arrow',safely(()=>useInSetup(p,false)),'ea-preset-use');
  row.append(use,edit,copy,del);
  card.append(top,tags,row);
  return card;
 }
 function position(p,i){
  const card=el('article','preset ea-position');
  const board=el('div','ea-set-board');
  board.setAttribute('aria-hidden','true');board.innerHTML=boardHtml(p.fen,'',false);
  const detail=el('div','ea-position-detail'),row=el('div','position-actions');
  detail.append(el('h3','',p.name),el('small','',[(p.chess960?'Chess960':t('Standard chess')),
    p.fen.split(/\s+/)[1]==='b'?t('Black to move'):t('White to move')].join('  ·  ')));
  const fen=el('details','ea-fen');
  fen.append(el('summary','','FEN'),el('code','',p.fen));
  const edit=make(t('Edit position'),null,()=>editPosition(p));edit.dataset.editPosition=i;
  const save=make(t('Export FEN'),null,()=>download('starting-position.fen',p.fen+'\n','text/plain'));save.dataset.exportPosition=i;
  const text=make(t('Text…'),null,()=>textExport(p.name,()=>ArenaText.report(p.name,[ArenaText.fields([[t('Variant'),p.chess960?'Chess960':t('Standard chess')]]),t('FEN: ')+p.fen])));text.dataset.textPosition=i;
  row.append(make(t('Use in setup'),'arrow',safely(()=>useInSetup(p,true)),'ea-preset-use'),edit,save,text);
  detail.append(fen,row);card.append(board,detail);return card
 }
 function pages(id,draw,empty){
  const root=$('#'+id);
  const bar=el('div','ea-pages'),search=el('input'),prev=button(t('Previous')),next=button(t('Next')),range=el('span');
  search.type='search';search.placeholder=t('Search by name');search.setAttribute('aria-label',search.placeholder);
  range.setAttribute('role','status');bar.append(search,prev,range,next);root.before(bar);
  const length=8;
  let items=[],start=0;
  function page(){
   if(library.hidden)return;
   const q=search.value.toLocaleLowerCase(ArenaI18n.locale).trim();
   const visible=q?items.filter(r=>r.name.toLocaleLowerCase(ArenaI18n.locale).includes(q)):items;
   const total=visible.length;start=Math.max(0,Math.min(start,Math.floor(Math.max(0,total-1)/length)*length));
   const end=Math.min(start+length,total),nodes=[];
   for(let i=start;i<end;i++)nodes.push(draw(visible[i],i));
   if(!total){
    const holder=el('div','ea-list-empty');
    holder.append(icon(id==='presetList'?'presets':'boards'),el('strong','',q?t('No matches'):empty));nodes.push(holder)
   }
   root.replaceChildren(...nodes);
   prev.disabled=start===0;next.disabled=end>=total;bar.hidden=items.length<=length&&!search.value;
   set(range,(total?n(start+1):'0')+'–'+n(end)+' / '+n(total));
  }
  search.oninput=()=>{start=0;page()};prev.onclick=()=>{start-=length;page()};next.onclick=()=>{start+=length;page()};
  return values=>{items=values;page()};
 }
 const presets=pages('presetList',preset,t('No saved presets. Use New preset to create one.'));
 const positions=pages('positionList',position,t('No saved positions yet.'));
 const experiments=$('#experiments'),experimentTools=experiments.querySelector('.toolbar');
 const choose=make(t('Choose engines'),'engines',()=>go('engines'));
 choose.id='eaSelectExperimentProfiles';
 const chosen=el('span','ea-experiment-count');
 const note=experimentTools.querySelector('.muted');
 experimentTools.prepend(choose,chosen);
 function badge(){
  const count=state.selected?.size||0;
  choose.classList.toggle('primary',!count);
  set(chosen,t('{0} selected',n(count)));
 }
 function shape(body){
  const frame=el('div','ea-diagram');
  frame.setAttribute('aria-hidden','true');
  frame.innerHTML='<svg viewBox="0 0 150 76" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'+body+'</svg>';
  return frame;
 }
 const art={
  finals:'<path d="M23 10h28v16h24v24H51v16H23M23 38h28V26M23 50h28m24-12h21"/><circle cx="111" cy="38" r="16"/><path d="m103 37 6 6 10-11"/>',
  season:'<path d="M22 15h63m-63 15h42m-42 15h58m-58 15h29M100 52V16l-10 10m10-10 10 10m11 0v34l-10-10m10 10 10-10"/>',
  custom:'<path d="m41 26 22 20m18-22 18 26m-18 7h17M71 28v18m35-2 14-20"/><circle cx="31" cy="19" r="11"/><rect x="61" y="8" width="20" height="20" rx="4"/><circle cx="71" cy="56" r="10"/><rect x="98" y="45" width="20" height="20" rx="4"/><circle cx="123" cy="16" r="9"/>',
  suite:'<rect x="32" y="9" width="58" height="58" rx="4"/><path opacity=".5" d="M32 24h58M32 38h58M32 52h58M47 9v58M61 9v58M75 9v58"/><path d="m101 38 9 9 17-21"/><path d="M40 60h14V31h14"/><circle cx="68" cy="31" r="3" fill="currentColor"/>',
  scaling:'<path d="M22 14v48h105"/><path d="M37 54v-9h9v9M61 54V34h9v20M85 54V22h9v32m15 0V11h9v43"/><path d="M33 36 57 25 83 12" opacity=".45"/>'
 };
 function option(kind,label,details,action){
  const box=el('article','ea-format-option ea-'+kind);
  const text=el('div');
  styleButton(action,'arrow');action.classList.remove('primary');
  text.append(el('h3','',label),el('p','',details),action);
  box.append(shape(art[kind]),text);return box;
 }
 const expOptions=el('div','ea-format-options');
 expOptions.append(
  option('suite',t('EPD accuracy suite'),t('Check best moves and avoid moves against a position file.'),$('#newSuite')),
  option('scaling',t('Thread scaling'),t('Compare search speed across repeated runs with different thread counts.'),$('#newBenchmark')));
 experimentTools.after(expOptions);experimentTools.append(note);
 const expHelp=experiments.querySelector('.panel-title');
 expHelp.prepend(icon('experiments'));
 expHelp.append($('#refreshExperiments'));
 for(const id of ['newSuite','newBenchmark']){
  const opener=$('#'+id);
  opener.addEventListener('click',e=>{
   if(!state.selected.size){
    e.preventDefault();e.stopImmediatePropagation();go('engines');notify(t('Select engine profiles in Engine library first.'));
   }
  },true)
 }
 const eventView=$('#events'),eventHead=eventView.querySelector('.queue-controls');
 const buttons=eventHead.querySelector('.queue-buttons');
 eventHead.querySelector('h2').textContent=t('Choose a format');
 const kinds=el('div','ea-format-options');
 kinds.append(
  option('finals',t('Groups and divisions'),t('Advance qualifiers to a final or set up promotion and relegation.'),$('#newEvent')),
  option('season',t('Season competition'),t('Carry division results and qualification into the next season.'),$('#newSeason')),
  option('custom',t('Custom competition'),t('Connect stages with your own tournament formats and qualification rules.'),$('#newCircuit')));
 eventHead.after(kinds);
 const caption=eventHead.querySelector('.caption');
 kinds.after(caption);
 const eventTable=eventView.querySelector('.table-scroll'),eventPager=eventView.querySelector('.pager');
 const actions=el('div','ea-events-heading'),titleText=el('h2','',t('Saved events'));
 actions.append(icon('events'),titleText,buttons);
 eventTable.before(actions);
 const filter=el('div','ea-list-empty');
 filter.append(icon('events'),el('strong','',t('No saved events yet.')));
 actions.after(filter);
 const refreshEvents=$('#eventsRefresh'),delSelected=refreshEvents.nextElementSibling,delAll=delSelected?.nextElementSibling;
 if(delSelected)delSelected.classList.add('danger-quiet');
 if(delAll)delAll.classList.add('danger-quiet');
 function eventList(){
  const any=$('#eventRows').childElementCount>0;
  filter.hidden=any;eventTable.hidden=!any;eventPager.hidden=!any&&$('#eventsPrev').disabled;
  if(delSelected)delSelected.disabled=typeof eventSelected==='undefined'||!eventSelected.size;
  if(delAll)delAll.disabled=!any&&$('#eventsPrev').disabled;
 }
 const changes=new MutationObserver(eventList);
 changes.observe($('#eventRows'),{childList:true});
 changes.observe($('#eventsPage'),{childList:true,characterData:true,subtree:true});
 eventView.addEventListener('change',eventList);eventList();
 const manager=$('#tournamentQueue');
 for(const row of manager.querySelectorAll('[data-execution-mode]')){
  row.querySelector('.mode-symbol')?.replaceChildren(icon(row.dataset.executionMode==='parallel'?'boards':'tournamentQueue'));
 }
 styleButton($('#queueRefresh'),'history');
 const screen=$('#broadcast');
 const intro=screen.querySelector('.panel'),launch=$('#launchBroadcast');
 const copy=el('div','ea-cast-copy');
 const label=el('span','ea-cast-kicker',t('Broadcast workspace'));
 label.prepend(icon('broadcast'));copy.append(label,...intro.children);
 intro.append(copy);intro.classList.add('ea-cast');
 copy.querySelector('h2').textContent=t('Broadcast Designer');
 copy.querySelector('p').textContent=t('Prepare scenes for OBS or YouTube while your tournaments run.');
 copy.querySelector('p.caption').textContent=t('Choose boards, graphs and ticker colors in a private preview. You decide when to apply a scene to the output.');
 styleButton(launch,'arrow',t('Open Broadcast Designer'));
 const image=el('div','ea-cast-image'),top=el('div','ea-cast-caption'),stage=el('div','ea-cast-stage');
 const positionView=el('div','ea-cast-position'),black=el('span','ea-cast-side'),white=el('span','ea-cast-side');
 const detail=el('div','ea-cast-detail'),current=el('strong'),score=el('strong','ea-clock-label');
 detail.append(black,score,white);stage.append(positionView,detail);
 top.append(icon('boards'),current);
 image.append(top,stage);
 intro.append(image);
 const initial='rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
 let last='',pending=false;
 function draw(fen,uci,who,title,mid){
  positionView.innerHTML=boardHtml(fen,uci||'',false);
  set(white,who?.white||t('White'));set(black,who?.black||t('Black'));
  set(current,title);set(score,mid)
 }
 async function cast(){
  if(screen.hidden||intro.hidden||pending)return;
  const g=state.live?.find(v=>v.tid===state.tid&&v.fen);
  const tournament=state.snapshot?.id===state.tid?state.snapshot:null;
  const row=tournament?.featured_game,version=[state.tid,g?.game||row?.official,g?.fen||'',state.pieceSet].join('|');
  if(version===last)return;
  if(g){
   draw(g.fen,g.last_move,{white:g.white?.name,black:g.black?.name},t('Live boards')+' · '+(tournament?.name||t('Game')),t('Live'));
  }else if(row?.official){
   pending=true;
   try{
    const r=await api('games/'+row.id+'/moves?after=last&limit=1&attempt='+encodeURIComponent(row.official));
    if(r.attempt?.id!==row.official||!r.attempt.official||state.tid!==tournament.id)return;
    const move=r.items.at(-1);
    draw(move?.fen||row.fen,move?.uci,row,t('Final position')+' · '+t('Game')+' '+n(row.number+1),row.result)
   }catch{draw(initial,'',null,t('Starting position'),'—')}
   finally{pending=false}
  }else draw(tournament?.initial_fen||initial,'',null,t('Starting position'),'—');
  last=version
 }
 function status(){
  if(!experiments.hidden)badge();
  if(!screen.hidden&&!document.hidden)cast();
 }
 status();
 return {presets,positions,status};
})();
