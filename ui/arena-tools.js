'use strict';
window.ArenaTools=(()=>{
 const {button,icon}=ArenaShell;
 const t=(key,...values)=>ArenaI18n.t(key,...values);
 function el(tag,cls,text){
  const e=document.createElement(tag);if(cls)e.className=cls;if(text)e.textContent=text;return e;
 }
 function navTo(name){$('aside [data-view="'+name+'"]')?.click()}
 function text(e,value){if(e.textContent!==value)e.textContent=value}
 const start=$('#empty'),add=$('#emptyAdd');
 const banner=el('div','ea-hero-copy'),heroTitle=el('h2'),heroDesc=el('p');
 const subtitle=el('div','ea-kicker',t('Engine Arena'));
 const actions=el('div','ea-welcome-actions');
 const browseFolder=button(t('Add folder'),'files');
 browseFolder.id='eaWelcomeFolder';
 browseFolder.onclick=()=>{navTo('engines');$('#scanFolder').click()};
 const create=button(t('New tournament'),'plus','primary');
 create.onclick=()=>$('#newTournament').click();
 const open=button(t('Open workspace'),'files');
 open.onclick=()=>$('#eaOpenWorkspace').click();
 open.hidden=!window.chrome?.webview;
 actions.append(add,browseFolder,create,open);
 banner.append(subtitle,heroTitle,heroDesc,actions);
 const signposts=el('div','ea-signposts');
 for(const [key,label,detail,action] of [
  ['engines',t('Engine library'),t('Add executables and configure UCI options.'),()=>navTo('engines')],
  ['presets',t('Time controls & presets'),t('Save a clock, opening position or test setup.'),()=>navTo('presets')],
  ['shield',t('Worker & recovery'),t('Verify files or make a compact copy.'),()=>navTo('health')]]){
  const b=el('button','ea-signpost');b.type='button';const txt=el('div');
  txt.append(el('strong','',label),el('small','',detail));b.append(icon(key),txt,icon('arrow'));b.onclick=action;signposts.append(b);
 }
 start.replaceChildren(banner);start.after(signposts);
 function libraryChanged(){
  const total=state.libraryTotal||0;
  const none=!state.tid&&$('#tournamentPicker').options.length<=1;
  $('#overview').classList.toggle('ea-new',none);
  signposts.hidden=start.hidden;
  start.classList.toggle('ea-has-library',!!total);
  create.hidden=total<1;add.hidden=total>=2;browseFolder.hidden=total>=2;
  add.classList.toggle('primary',!total);
  text(add,total?t('Add an opponent'):t('Add your first engine'));
  text(heroTitle,total?t('Set up a tournament'):t('Start with an engine'));
  text(heroDesc,total?t('{0} profiles in the library. Choose a field, set the clock and review the pairings before play.',total.toLocaleString(ArenaI18n.locale)):
       t('Add a UCI engine to play a game, or bring in a folder of engines to run your first tournament.'));
 }
 function libraryRows(){
  for(const row of $$('#engineTable tbody tr')){
   const cell=row.querySelector('td:nth-child(2)'),path=row.querySelector('.path-cell');
   if(!cell||!path)continue;
   const identity=cell.querySelector('small'),name=cell.querySelector('b');
   if(identity&&name&&identity.textContent===name.textContent)identity.hidden=true;
   if(!path.dataset.compact){
    const full=path.title||path.textContent;
    path.title=full;path.textContent=full.split(/[\\/]/).at(-1)||full;path.dataset.compact='1';
    path.dataset.help=full;
   }
   const check=row.querySelector('input[data-engine]');
   if(check&&!check.dataset.bound){
    check.dataset.bound='1';
    const select=()=>row.classList.toggle('ea-selected',check.checked);
    check.addEventListener('change',select);select();
   }
  }
 }
 const addMore=button(t('New tournament'),'plus','primary');
 addMore.id='eaSelectionStart';
 addMore.onclick=()=>$('#newTournament').click();
 $('.engine-selection-bar')?.append(addMore);
 const enginePanel=$('#engineTable')?.closest('.panel');
 if(enginePanel){
  const hint=enginePanel.querySelector('p.caption');
  if(hint){
   const help=button(t('Help'),'help','ea-library-help subtle');help.title=hint.textContent;
   help.onclick=()=>{hint.hidden=!hint.hidden;help.setAttribute('aria-expanded',String(!hint.hidden))};
   help.setAttribute('aria-expanded','false');hint.hidden=true;
   enginePanel.querySelector('.panel-title').append(help);
  }
 }
 // Search, time category, version choice and reference stay on the main row.
 // Additional evidence filters are folded only when they are not constraining the view.
 const center=$('#ratingCenter');
 const filters=center.querySelector('.rc-filters'),advanced=el('div','ea-rc-advanced');
 const filterButton=button(t('Filters & columns'),'gear','ea-show-filters');
 filterButton.id='eaRatingFilters';filterButton.setAttribute('aria-expanded','false');
 advanced.id='eaRatingOptions';filterButton.setAttribute('aria-controls',advanced.id);
 const title=$('#rcTitle');
 const table=title.closest('.panel');
 table.classList.add('ea-rc-results');
 for(const key of ['rcHardware','rcCondition','rcFailures']){
  const label=document.getElementById(key).closest('label');advanced.append(label);
 }
 const legend=center.querySelector('.rc-hero > div:first-child');
 if(legend)legend.classList.add('ea-rc-description');
 filters.append(filterButton);
 filters.after(advanced);
 const rcMore=el('div','ea-rc-options');
 const settings=table.querySelector('.rc-display-controls');
 const showID=el('label','ea-id-option'),checkID=el('input');
 checkID.type='checkbox';checkID.id='eaShowConfig';showID.append(checkID,t('Show configuration IDs'));
 settings.append(showID);
 checkID.onchange=()=>{
  displayPrefs.showConfigurationIDs=checkID.checked;
  center.classList.toggle('ea-show-ids',checkID.checked);
  saveDisplay();
 };
 rcMore.append(center.querySelector('.rc-range'),settings);
 advanced.after(rcMore);
 const activeFilters=el('div','ea-rc-active');activeFilters.hidden=true;
 rcMore.after(activeFilters);
 const toggleRatings=on=>{
  center.classList.toggle('ea-filtering',on);
  filterButton.setAttribute('aria-expanded',String(on));
  advanced.hidden=rcMore.hidden=!on;
  text(filterButton.querySelector('span'),on?t('Close filters'):t('Filters & columns'));
  if(RatingDesk.data)ratingsChanged(RatingDesk.data);
 };
 filterButton.onclick=()=>toggleRatings(advanced.hidden);
 toggleRatings(false);
 const h=$('#rcSearchHelp');
 if(h)$('#rcSearch').title=h.textContent;
 const nav=el('div','ea-rc-subhead');
 $('#rcReference').before(nav);
 nav.append($('#rcReference'),$('#rcLoading'));
 const referenceText=el('span','ea-rc-name');
 referenceText.append(icon('ratingCenter'),t('Rating lists'));
 center.querySelector('.rc-hero').prepend(referenceText);
 function ratingsChanged(r){
  globalThis.ArenaCompare?.settings();
  center.classList.toggle('ea-has-results',!!r.total);
  checkID.checked=!!displayPrefs.showConfigurationIDs;
  center.classList.toggle('ea-show-ids',checkID.checked);
  const filtered=[];
  for(const id of ['rcHardware','rcCondition','rcFailures','rcRange']){
   const e=document.getElementById(id);
   if(!e||e.disabled||e.selectedIndex<=0)continue;
   const label=e.closest('label')?.firstChild?.textContent?.trim();
   const value=id==='rcRange'&&r.opponent_range?'±'+r.opponent_range.elo+' Elo':e.selectedOptions[0].textContent;
   filtered.push([label,value].filter(Boolean).join(' · '));
  }
  activeFilters.hidden=filtered.length===0||!advanced.hidden;
  text(activeFilters,filtered.join('     •     '));
  filterButton.classList.toggle('ea-filtered',!!filtered.length);
  const rows=center.querySelectorAll('.rc-table tbody tr');
  rows.forEach((row,i)=>{
   const rank=r.items[i]?.rank;
   if(!rank||rank>3||r.category==='all')delete row.dataset.podium;
   else row.dataset.podium=rank;
   const item=r.items[i];
   if(!item)return;
   const name=row.querySelector('.rc-name'),entry=name?.querySelector('.rc-engine');
   if(entry){
    const profiles=name.querySelector('small.rc-profiles');
    const id=name.querySelector('small:not(.rc-profiles)');
    // Always retain distinct library labels and all uncalibrated statuses.
    if(profiles)profiles.classList.toggle('ea-repeated',item.profile_names?.length===1&&
       item.profile_names[0].trim().toLowerCase()===item.name.split(' · ')[0].trim().toLowerCase());
    if(id){
     id.classList.toggle('ea-short-id',item.status==='estimated');
     entry.title=[item.name,id.textContent].join(' · ');
    }
   }
   const scoreHead=$('#rcHeads [data-rc-sort="score"]')?.closest('th');
   const score=scoreHead&&row.cells[scoreHead.cellIndex];
   if(score&&Number.isFinite(item.score)){
    score.classList.add('ea-score');
    score.style.setProperty('--score',Math.max(0,Math.min(100,item.score))+'%');
   }
  });
 }
 // A single scrollable editor preserves every saved setup field and validation
 // target. The section index follows the portion being edited.
 function organizeSetup(root,signal){
  const dialog=$('#modal'),list=dialog.querySelector('.dialog-index');
  if(!list)return;
  const sections=[...root.querySelectorAll(':scope > .editor-section')];
  const controls=[...list.querySelectorAll('button')];
  if(!sections.length)return;
  const resources=$('#tconcurrency')?.closest('section');
  const position=sections.indexOf(resources);
  if(position>=0&&controls[position]){
   const label=t('Resources & recording');
   text(controls[position],label);text(resources.querySelector('h3'),label);
  }
  for(const [i,b] of controls.entries()){
   b.dataset.step=String(i+1).padStart(2,'0');
   if(sections[i])b.setAttribute('aria-controls',sections[i].id);
  }
  const activate=()=>{
   if(!root.isConnected)return;
   const top=root.getBoundingClientRect().top+65;
   let index=0;
   for(let i=0;i<sections.length;i++)if(sections[i].getBoundingClientRect().top<=top)index=i;
   if(root.scrollTop+root.clientHeight>=root.scrollHeight-3)index=sections.length-1;
   controls.forEach((b,k)=>{
    b.classList.toggle('active',index===k);
    if(index===k)b.setAttribute('aria-current','step');else b.removeAttribute('aria-current');
   });
  };
  let frame=0;
  root.addEventListener('scroll',()=>{if(!frame)frame=requestAnimationFrame(()=>{frame=0;activate()})},{signal,passive:true});
  const tc=$('#tcontrol');
  const presets=el('div','ea-quick-clocks');
  presets.append(el('span','',t('Clock presets')));
  for(const [caption,control] of clockPresets()){
   const b=button(caption);b.type='button';
   b.title=control.kind==='staged'?t('40 moves in 15 minutes, repeating'):tcText(control);
   b.onclick=()=>{
    const preset=$('#tpreset');
    if(preset.value!=='')preset.value='';
    tc.innerHTML=tcEditor('ttc',control);wireTc('ttc');
    tc.querySelector('[data-tc=kind]').dispatchEvent(new Event('change',{bubbles:true}));
    $('#tname').refreshSetup?.();
   };
   presets.append(b);
  }
  tc.before(presets);
  const summary=$('.schedule-summary');
  if(summary){
   const label=el('span','ea-game-unit',t('scheduled games'));
   for(const child of [...summary.childNodes])if(child.nodeType===Node.TEXT_NODE||child.nodeName==='BR')child.remove();
   $('#totalPreview').after(label);
  }
  activate();
 }
 libraryChanged();libraryRows();
 function clockPresets(){
  return [
     ['1 + 0',{kind:'fischer',seconds:1,increment:0}],
     ['10 + 0.1',{kind:'fischer',seconds:10,increment:.1}],
     ['60 + 1',{kind:'fischer',seconds:60,increment:1}],
     ['3′ + 2',{kind:'fischer',seconds:180,increment:2}],
     ['40 / 15′',{kind:'staged',stages:[{moves:40,seconds:900,increment:0}],repeat:true}]
  ];
 }
 return {libraryChanged,libraryRows,organizeSetup,ratingsChanged,clockPresets};
})();
