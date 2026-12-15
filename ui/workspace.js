'use strict';
// Preferences belong to the durable workspace, independent of the local HTTP port.
let displayPrefs={theme:'dark',fontSize:14,hoverHelp:true,board3dControls:true,pieceSet:'classic',boardMaterials:{light:'solid',dark:'solid'},boardCount:2,light:'#dae1d6',dark:'#718e88',split:65,panels:{},layouts:{}};
let preferenceTimer,preferenceSave=Promise.resolve();
function persistDisplay(){
 clearTimeout(preferenceTimer);const prefs=structuredClone(displayPrefs);
 preferenceSave=preferenceSave.catch(()=>{}).then(()=>api('preferences',prefs));return preferenceSave;
}
function saveDisplay(){clearTimeout(preferenceTimer);preferenceTimer=setTimeout(safely(persistDisplay),250)}
const panelNames={standings:ArenaI18n.t('Live standings'),live:ArenaI18n.t('Live boards'),games:ArenaI18n.t('Games & attempt history'),focus:ArenaI18n.t('Focused game'),search:ArenaI18n.t('Engine search'),moves:ArenaI18n.t('Game moves')};
const dock=document.createElement('div');dock.className='dock-workspace';dock.innerHTML=ArenaI18n.h('<div class="dock-column" data-dock="left"></div><div class="dock-divider" role="separator" tabindex="0" aria-label="Resize workspace columns" aria-orientation="vertical"></div><div class="dock-column" data-dock="right"></div>');
const oldGrid=$('.workspace-grid');oldGrid.before(dock);
const panels={standings:$('.standings-panel'),live:$('.live-panel'),games:$('.games-panel')};
panels.focus=document.createElement('div');panels.focus.className='panel';panels.focus.innerHTML=ArenaI18n.h('<div class="panel-title"><h2>Focused game</h2><select id="focusPicker" aria-label="Focused game"></select></div><div id="focusContent" class="focus-content"></div>');
panels.search=document.createElement('div');panels.search.className='panel';panels.search.innerHTML=ArenaI18n.h('<div class="panel-title"><h2>Engine search</h2><select id="searchGamePicker" aria-label="Search information game"></select><select id="searchSide" aria-label="Engine search perspective"><option value="auto">Follow thinking engine</option><option value="white">White engine</option><option value="black">Black engine</option></select></div><div id="searchContent" class="search-content"></div>');
function installPanel(id,panel){
 panel.dataset.panel=id;panel.classList.add('dock-panel');const handle=document.createElement('button');handle.className='dock-handle subtle';handle.textContent='⠿';handle.draggable=true;handle.title=ArenaI18n.t('Drag panel to either workspace column');handle.setAttribute('aria-label',ArenaI18n.t('Move ')+panelNames[id]);panel.querySelector('.panel-title').prepend(handle);
 handle.ondragstart=e=>{e.dataTransfer.setData('text/arena-panel',id);e.dataTransfer.effectAllowed='move';dock.classList.add('dragging')};handle.ondragend=()=>dock.classList.remove('dragging');
 const hide=document.createElement('button');hide.className='subtle';hide.textContent='×';hide.title=ArenaI18n.t('Hide panel');hide.onclick=()=>{displayPrefs.panels[id]={...displayPrefs.panels[id],visible:false};applyDisplay();saveDisplay()};panel.querySelector('.panel-title').append(hide);
 panel.addEventListener('pointerup',()=>{if(panel.style.height&&!panel.classList.contains('floating-panel')){displayPrefs.panels[id]={...displayPrefs.panels[id],height:Math.round(panel.getBoundingClientRect().height)};saveDisplay()}});
}
panels.moves=document.createElement('div');panels.moves.className='panel';panels.moves.innerHTML=ArenaI18n.h('<div class="panel-title"><h2>Game moves</h2></div><div id="gameMovesContent" class="game-moves-content"><p class="caption">Recorded moves follow the focused game.</p></div>');
for(const [id,panel] of Object.entries(panels))installPanel(id,panel);
oldGrid.remove();
for(const [id,panel] of Object.entries(panels))dock.querySelector(`[data-dock=${['live','focus','search','moves'].includes(id)?'right':'left'}]`).append(panel);
for(const column of dock.querySelectorAll('.dock-column')){
 column.ondragover=e=>{if(e.dataTransfer.types.includes('text/arena-panel')){e.preventDefault();e.dataTransfer.dropEffect='move'}};
 column.ondrop=e=>{const id=e.dataTransfer.getData('text/arena-panel');if(!panels[id])return;e.preventDefault();const target=e.target.closest('[data-panel]');if(target&&target!==panels[id])column.insertBefore(panels[id],target);else column.append(panels[id]);savePanelOrder();dock.classList.remove('dragging')};
}
function savePanelOrder(){for(const column of dock.querySelectorAll('.dock-column'))[...column.children].forEach((p,i)=>displayPrefs.panels[p.dataset.panel]={...displayPrefs.panels[p.dataset.panel],column:column.dataset.dock,order:i});saveDisplay()}
function applyDisplay(){
 if(typeof ArenaHelp!=='undefined')ArenaHelp.refresh();
 if(typeof syncGraphs==='function')syncGraphs();
 applyConfidenceDisplay();
 ArenaMaterials.apply(document.documentElement,displayPrefs.boardMaterials,displayPrefs);
 const fontSize=Number(displayPrefs.fontSize);displayPrefs.fontSize=Number.isFinite(fontSize)?Math.max(12,Math.min(24,fontSize)):14;
 document.documentElement.style.fontSize=displayPrefs.fontSize+'px';
 document.body.classList.toggle('light',displayPrefs.theme==='light');state.pieceSet=displayPrefs.pieceSet;$('#boardCount').value=String(displayPrefs.boardCount);document.documentElement.style.setProperty('--board-light',displayPrefs.light);document.documentElement.style.setProperty('--board-dark',displayPrefs.dark);dock.style.setProperty('--dock-split',Math.max(25,Math.min(80,displayPrefs.split))+'%');
 Object.keys(panels).sort((a,b)=>(displayPrefs.panels[a]?.order??({focus:0,moves:1,search:2,live:3}[a]??Object.keys(panels).indexOf(a)))-(displayPrefs.panels[b]?.order??({focus:0,moves:1,search:2,live:3}[b]??Object.keys(panels).indexOf(b)))).forEach(id=>{const p=displayPrefs.panels[id]||{},column=p.column||(['live','focus','search','moves'].includes(id)?'right':'left');dock.querySelector(`[data-dock=${column==='right'?'right':'left'}]`).append(panels[id]);panels[id].hidden=p.visible===false;panels[id].style.height=p.height?Math.max(200,p.height)+'px':''});renderBoards();
}
const divider=dock.querySelector('.dock-divider');
function resizeSplit(value){displayPrefs.split=Math.max(25,Math.min(80,value));dock.style.setProperty('--dock-split',displayPrefs.split+'%')}
divider.onpointerdown=e=>{divider.setPointerCapture(e.pointerId);divider.dataset.drag='yes'};divider.onpointermove=e=>{if(divider.dataset.drag){const rect=dock.getBoundingClientRect();resizeSplit(100*(e.clientX-rect.left)/rect.width)}};divider.onpointerup=()=>{delete divider.dataset.drag;saveDisplay()};divider.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();resizeSplit(displayPrefs.split+(e.key==='ArrowRight'?2:-2));saveDisplay()}};
$('#theme').onclick=()=>{displayPrefs.theme=displayPrefs.theme==='light'?'dark':'light';applyDisplay();saveDisplay()};$('#boardCount').onchange=()=>{displayPrefs.boardCount=Number($('#boardCount').value);renderBoards();saveDisplay()};
const displayButton=document.createElement('button');displayButton.className='subtle';displayButton.textContent=ArenaI18n.t('Display & layout');$('#theme').after(displayButton);
let displayDialog;
displayButton.onclick=safely(()=>displayDialog());
const intervalChoice=document.createElement('select');intervalChoice.id='confidenceMethod';intervalChoice.setAttribute('aria-label',ArenaI18n.t('Confidence interval method'));intervalChoice.innerHTML=ArenaI18n.h('<option value="normal">Normal approximation</option><option value="conservative">Conservative Hoeffding bound</option>');
panels.standings.querySelector('.panel-title').insertBefore(intervalChoice,$('#exportStats'));
function applyConfidenceDisplay(){
 state.confidence=Number(displayPrefs.confidence)||95;state.standSort=displayPrefs.standSort||'rank';state.standDirection=displayPrefs.standDirection||'asc';
 state.ciMethod=displayPrefs.ciMethod==='conservative'?'conservative':'normal';intervalChoice.value=state.ciMethod;if(typeof syncResultControls==='function')syncResultControls();
 panels.standings.querySelector(':scope > .caption').textContent=ArenaI18n.m`Δ Elo versus sampled opposition · ${state.confidence}% ${state.ciMethod==='conservative'?'conservative':'normal'} confidence intervals · complete opening pairs when paired. Select an engine for head-to-head results.`;
}
intervalChoice.onchange=safely(async()=>{displayPrefs.ciMethod=intervalChoice.value;applyConfidenceDisplay();++tournamentRefresh;await persistDisplay();if(state.tid)await refreshTournament();});
applyConfidenceDisplay();
let focusId='';
// Board annotations are local analysis marks and never modify official moves.
let annotationStart=null;
document.addEventListener('contextmenu',e=>{if(e.target.closest('.board'))e.preventDefault()});
document.addEventListener('pointerdown',e=>{const sq=e.target.closest('[data-square]'),board=sq?.closest('.board');if(!board)return;if(e.button===2){e.preventDefault();annotationStart={square:sq.dataset.square,board}}else if(e.button===0)board.querySelector('.board-arrows')?.replaceChildren()});
document.addEventListener('pointerup',e=>{if(e.button!==2||!annotationStart)return;const start=annotationStart;annotationStart=null;const sq=e.target.closest('[data-square]');if(!sq||sq.closest('.board')!==start.board)return;e.preventDefault();const center=s=>{let x=s.charCodeAt(0)-97,y=8-Number(s[1]);if(start.board.dataset.flip==='true'){x=7-x;y=7-y}return [x*100+50,y*100+50]},a=center(start.square),b=center(sq.dataset.square),svg=start.board.querySelector('.board-arrows');if(start.square===sq.dataset.square){svg.insertAdjacentHTML('beforeend',ArenaI18n.h`<circle cx="${a[0]}" cy="${a[1]}" r="39" fill="none" stroke="#f5b443" stroke-width="12"/>`)}else{const dx=b[0]-a[0],dy=b[1]-a[1],length=Math.hypot(dx,dy),ux=dx/length,uy=dy/length,tip=[b[0]-ux*7,b[1]-uy*7],base=[b[0]-ux*38,b[1]-uy*38];svg.insertAdjacentHTML('beforeend',ArenaI18n.h`<path d="M${a} L${base}" fill="none" stroke="#f5b443" stroke-width="18" stroke-linecap="round"/><path d="M${tip} L${base[0]-uy*25},${base[1]+ux*25} L${base[0]+uy*25},${base[1]-ux*25} Z" fill="#f5b443"/>`)}});
// Browser frame intervals and Event Timing are reported separately from engine throughput.
const frameSamples=[],eventSamples=[];let previousFrame=0,longTasks=0,longTaskMs=0;
function recordFrame(t){if(document.visibilityState==='visible'&&previousFrame){frameSamples.push(t-previousFrame);if(frameSamples.length>1800)frameSamples.shift()}previousFrame=document.visibilityState==='visible'?t:0;requestAnimationFrame(recordFrame)}requestAnimationFrame(recordFrame);
try{new PerformanceObserver(list=>{for(const entry of list.getEntries()){longTasks++;longTaskMs+=entry.duration}}).observe({type:'longtask',buffered:true})}catch{}
try{new PerformanceObserver(list=>{for(const entry of list.getEntries()){eventSamples.push(entry.duration);if(eventSamples.length>500)eventSamples.shift()}}).observe({type:'event',buffered:true,durationThreshold:16})}catch{}
const percentile=(v,p)=>v.length?[...v].sort((a,b)=>a-b)[Math.min(v.length-1,Math.floor(v.length*p))]:null;
setInterval(safely(async()=>{const metrics={time:new Date().toISOString(),client:window.chrome?.webview?'desktop':'browser',graph_panels:document.querySelectorAll('.graph-panel:not([hidden])').length,visible:document.visibilityState==='visible',visible_boards:Number($('#boardCount').value),frame_samples:frameSamples.length,frame_p50_ms:percentile(frameSamples,.5),frame_p95_ms:percentile(frameSamples,.95),frame_max_ms:frameSamples.length?Math.max(...frameSamples):null,event_samples:eventSamples.length,event_p95_ms:percentile(eventSamples,.95),long_tasks:longTasks,long_task_ms:longTaskMs};await api('ui-metrics',metrics)}),5000);
applyDisplay();
// Resolve a startup snapshot once. Navigation during the session must not repin it.
safely(async()=>{
 const prefs=await api('preferences');
 displayPrefs=ArenaLayouts.start({...displayPrefs,...prefs});
 applyDisplay();
})();
