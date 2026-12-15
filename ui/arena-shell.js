'use strict';
// The desktop frame is independent of the saved board/graph layout. All actions
// call the same controls as pointer use, including existing confirmation steps.
window.ArenaShell=(()=>{
 const t=(key,...args)=>ArenaI18n.t(key,...args);
 const symbols={
  overview:'M3 3h7v10H3zM14 3h7v6h-7zM3 17h7v4H3zM14 13h7v8h-7z',
  tournamentQueue:'M4 5h16M4 11h9M4 17h6M16 13l5 4-5 4z',
  events:'M7 4h10v6a5 5 0 0 1-10 0zM7 6H3q0 7 5 7m9-7h4q0 7-5 7M12 15v5m-4 0h8',
  ratingCenter:'M4 20h16M6 16v-4m6 4V9m6 7V6M4 8l5-4 4 1 6-3',
  playerArena:'M8 3l3 2 6 1 3 6-3 2-3-2q-4 2 0 6M6 18Q2 11 9 7l-1-4M5 21h13M6 18h11M14 9h.1',
  engines:'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  presets:'M12 21a9 9 0 1 1 9-9 9 9 0 0 1-9 9zm0-14v5l4 2',
  experiments:'M8 3h8M10 3v7l-6 9q-.8 2 2 2h12q2.8 0 2-2l-6-9V3M7 15h10',
  health:'M2 12h5l3-9 4 18 3-9h5',
  broadcast:'M9 12a3 3 0 1 0 6 0 3 3 0 1 0-6 0M6.5 6.5a8 8 0 0 0 0 11m11 0a8 8 0 0 0 0-11M4 4a11 11 0 0 0 0 16m16-16a11 11 0 0 1 0 16',
  rail:'M3 4h18v16H3zM9 4v16',
  search:'M4 10.5a6.5 6.5 0 1 1 13 0 6.5 6.5 0 1 1-13 0M15 15l6 6',
  gear:'M3 7h4m4 0h10M3 17h10m4 0h4M7 4h4v6H7zm6 10h4v6h-4z',
  theme:'M12 3a9 9 0 1 0 8 12A8 8 0 0 1 12 3z',
  language:'M3 5h10M8 3v2m2 0q0 7-7 10M5 8q2 4 6 5m1 8 5-13 5 13m-8-4h6',
  help:'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M9 9a3 3 0 1 1 4 2.8q-1 .5-1 2.2m0 3v.1',
  plus:'M12 5v14M5 12h14',chart:'M3 3v17h18M6 15l5-6 4 3 6-8',
  arrow:'M5 12h14m-6-6 6 6-6 6',
  lightning:'M13 2 5 14h6l-1 8 9-13h-7l1-7z',
  chevron:'M6 9l6 6 6-6',check:'M5 12l5 5 9-10',x:'M6 6l12 12M18 6 6 18',
  shield:'M12 3 4 6v6q1 6 8 9 7-3 8-9V6zM9 12l2 2 4-5',
  boards:'M3 3h18v18H3zM12 3v18M3 12h18',
  standings:'M4 20h16M5 16v-6h4v6M10 16V4h4v12M15 16v-4h4v4',
  history:'M4 4v5h5M4 9a9 9 0 1 1 0 7M12 8v5l3 2',
  moves:'M6 4h14M6 12h14M6 20h14M2 4h.1M2 12h.1M2 20h.1',
  layout:'M3 4h18v16H3zM14 4v16M3 10h11',
  analysis:'M2 17h4l4-9 4 12 4-16 2 6h2',
  more:'M5 11a1 1 0 1 1 0 2 1 1 0 1 1 0-2M12 11a1 1 0 1 1 0 2 1 1 0 1 1 0-2M19 11a1 1 0 1 1 0 2 1 1 0 1 1 0-2',
  files:'M4 5h6l2 2h9v13H3V5zM3 10h18',
  archive:'M3 4h18v5H3zM5 9v11h14V9m-9 4h4',
  play:'M7 4v16l13-8z',pause:'M7 5v14M17 5v14',
  flag:'M5 21V4q4-2 8 0t7 0v10q-3 2-7 0t-8 0',
  export:'M12 3v12M7 10l5 5 5-5M4 15v5h16v-5',
  expand:'M8 4H4v4m12-4h4v4M4 16v4h4m8 0h4v-4',
  close:'M6 6l12 12M6 18 18 6',
  disk:'M4 9V6a8 3 0 0 1 16 0v12a8 3 0 0 1-16 0V9M4 6a8 3 0 0 0 16 0M4 12a8 3 0 0 0 16 0',
  bolt:'M13 2 5 14h6l-1 8 9-13h-7l1-7z',
 };
 function icon(key){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');svg.classList.add('ea-icon');
  const p=document.createElementNS(svg.namespaceURI,'path');p.setAttribute('d',symbols[key]||symbols.overview);svg.append(p);
  return svg;
 }
 function button(label,key,style=''){
  const b=document.createElement('button');b.type='button';b.className='ea-btn '+style;
  if(key)b.append(icon(key));
  const text=document.createElement('span');text.textContent=label;b.append(text);return b;
 }
 function iconOnly(label,key){
  const b=button(label,key,'ea-icon-only');labelButton(b,label);return b;
 }
 function labelButton(b,label){
  b.setAttribute('aria-label',label);b.title=label;
 }
 const body=document.body,rail=$('aside'),header=$('main > header'),navigation=$('aside nav');
 body.classList.add('ea-suite');
 const narrow=matchMedia('(max-width:1439px)');
 const collapse=iconOnly(t('Toggle sidebar'),'rail');collapse.id='eaToggleSidebar';
 const jump=button(t('Find'),'search','ea-find');jump.id='eaQuickFind';jump.title=t('Find a screen or open a game by number');
 jump.setAttribute('aria-label',jump.title);
 const shortcut=document.createElement('kbd');shortcut.textContent='Ctrl K';jump.append(shortcut);
 const hardware=$('.hardware-bar'),hardwareButton=$('#configureHardware');
 const actions=header.querySelector('.header-actions');
 header.querySelector('div').classList.add('ea-heading');
 header.prepend(collapse);
 if(hardware){
  header.insertBefore(hardware,actions);
  labelButton(hardwareButton,hardwareButton.textContent);
  hardwareButton.classList.add('ea-icon-only','ea-btn');
  hardwareButton.prepend(icon('gear'));
 }
 actions.prepend(jump);
 const newButton=$('#newTournament');
 if(newButton){
  newButton.textContent=newButton.textContent.replace(/^[＋+]\s*/,'');
  newButton.prepend(icon('plus'));newButton.classList.add('ea-btn');
 }
 const quick=$('#quickMatch');
 if(quick){quick.prepend(icon('bolt'));quick.classList.add('ea-btn')}
 const graph=$('#addGraph');
 if(graph){labelButton(graph,graph.textContent.trim());graph.classList.add('ea-btn','ea-icon-only');graph.replaceChildren(icon('chart'))}
 const names={};
 for(const b of navigation.querySelectorAll('button[data-view]')){
  const name=b.dataset.view,span=b.querySelector('span'),count=b.querySelector('b');
  const title=span?.textContent.trim()||b.textContent.trim();
  names[name]=title;labelButton(b,title);
  const text=span||document.createElement('span');text.textContent=title;
  b.replaceChildren(icon(name),text);if(count)b.append(count);
  if(['engines','health'].includes(name))b.classList.add('ea-nav-divider');
 }
 navigation.setAttribute('aria-label',t('Workspace'));
 const footer=$('aside .side-bottom'),tools=document.createElement('div');
 tools.className='ea-rail-tools';
 const connected=document.createElement('div');connected.className='ea-connection';
 const dot=footer.querySelector('.status-dot'),sideStatus=$('#sideStatus');
 const caption=document.createElement('span');caption.textContent=t('Local worker');
 connected.append(dot,caption,sideStatus);
 const credit=footer.querySelector('p');
 const creditText=credit.querySelector('.designer-credit');
 const build=document.createElement('span');build.textContent=(credit.firstChild?.textContent||'').trim();build.className='ea-build';
 const items=[...footer.querySelectorAll('button')];
 for(const b of items){
  const title=b.textContent.trim();labelButton(b,title);
  const key=b.id==='theme'?'theme':b.id==='languageButton'?'language':b===displayButton?'gear':'help';
  b.prepend(icon(key));b.classList.add('ea-btn','ea-icon-only');tools.append(b);
 }
 credit.replaceChildren(build,creditText);footer.replaceChildren(connected,tools,credit);
 const brand=$('aside .brand');
 brand.title='Engine Arena '+build.textContent;
 brand.setAttribute('aria-label','Engine Arena '+build.textContent);
 const brandName=brand.querySelector('div');
 if(brandName){
  brandName.firstChild.textContent='Engine Arena';
  brandName.querySelector('small').textContent=t('UCI testing studio');
 }
 function apply(){
  const compact=typeof displayPrefs.compactNav==='boolean'?displayPrefs.compactNav:narrow.matches;
  body.classList.toggle('ea-compact-nav',compact);
  collapse.setAttribute('aria-expanded',String(!compact));
  rail.dataset.collapsed=String(compact);
  const theme=typeof effectiveTheme==='function'?effectiveTheme():'dark';
  const dark=theme==='dark'||(!displayPrefs.theme&&theme!=='light');
  if(!$('#theme svg'))$('#theme').prepend(icon('theme'));
  if(!$('#languageButton svg'))$('#languageButton').prepend(icon('language'));
  body.dataset.eaMode=dark?'midnight':theme;
 }
 narrow.addEventListener('change',apply);
 collapse.onclick=()=>{displayPrefs.compactNav=!body.classList.contains('ea-compact-nav');apply();saveDisplay()};
 function status(s){
  const error=!!s.error||!state.connected;
  connected.classList.toggle('ea-fault',error);
  connected.title=error?(s.error||t('Worker connection lost — saved results retained')):sideStatus.textContent;
  caption.textContent=error?t('Needs attention'):t('Local worker');
  const count=$$('#hardwareReadings .hardware-reading').length;
  header.classList.toggle('ea-long-hardware',count>3);
  if(hardwareButton)hardwareButton.title=hardwareButton.getAttribute('aria-label')+' · '+$('#hardwareFreshness').textContent;
 }
 const palette=document.createElement('dialog');
 palette.id='eaCommands';palette.setAttribute('aria-label',t('Quick find'));
 palette.innerHTML='<div class="ea-command-input"><input autocomplete="off" role="combobox" aria-autocomplete="list" aria-controls="eaCommandChoices" aria-expanded="true"><kbd>Esc</kbd></div><div id="eaCommandChoices" role="listbox"></div>';
 palette.firstChild.prepend(icon('search'));body.append(palette);
 const input=palette.querySelector('input'),choices=palette.querySelector('[role=listbox]');
 input.placeholder=t('Find a screen or open a game by number');input.setAttribute('aria-label',input.placeholder);
 let list=[],active=0;
 function commands(){
  const results=[];
  for(const [key,title] of Object.entries(names)){
   const b=navigation.querySelector('[data-view="'+key+'"]');
   if(!b||b.hidden)continue;
   results.push({label:title,key,run:()=>b.click()});
  }
  for(const [id,key] of [['newTournament','plus'],['quickMatch','bolt'],['configureHardware','gear'],
      ['theme','theme'],['languageButton','language'],['tournamentReport','chart'],['eaOpenCoverage','boards'],['exportPgn','export'],['addGraph','chart']]){
   const b=document.getElementById(id);
   if(!b||b.disabled||b.hidden||(!state.tid&&['tournamentReport','eaOpenCoverage','exportPgn','addGraph'].includes(id)))continue;
   results.push({label:b.getAttribute('aria-label')||b.textContent.trim(),key,run:()=>b.click()});
  }
  results.push({label:displayButton.getAttribute('aria-label'),key:'layout',run:()=>displayButton.click()});
  return results;
 }
 function select(n){
  active=list.length?(n+list.length)%list.length:0;
  for(const [i,b] of [...choices.querySelectorAll('button')].entries())b.setAttribute('aria-selected',String(i===active));
  const target=choices.children[active];
  if(list.length&&target){input.setAttribute('aria-activedescendant',target.id);target.scrollIntoView({block:'nearest'})}
  else input.removeAttribute('aria-activedescendant');
 }
 function run(i){
  const command=list[i];if(!command)return;
  palette.close();requestAnimationFrame(()=>command.run());
 }
 function filter(){
  const q=input.value.trim().toLocaleLowerCase(ArenaI18n.locale);
  list=commands().filter(c=>c.label.toLocaleLowerCase(ArenaI18n.locale).includes(q));
  const match=/^#?(\d{1,15})$/.exec(q);
  if(match&&state.tid&&Number(match[1])>0){
   const n=String(Number(match[1]));
   list.unshift({label:t('Open game')+' #'+n,key:'history',run:()=>{
    navigation.querySelector('[data-view=overview]').click();
    $('#gameNumber').value=n;$('#findGame').click();
   }});
  }
  choices.replaceChildren();
  list.forEach((cmd,i)=>{
   const b=button(cmd.label,cmd.key);b.setAttribute('role','option');b.id='eaCommand'+i;b.tabIndex=-1;b.append(icon('arrow'));
   b.onmousedown=e=>e.preventDefault();b.onclick=()=>run(i);choices.append(b);
  });
  if(!list.length){
   const msg=document.createElement('p');msg.textContent=t('No matches');choices.append(msg);
  }
  select(0);
 }
 jump.onclick=()=>{if(document.querySelector('dialog[open]'))return;input.value='';palette.showModal();filter();input.focus()};
 input.oninput=filter;
 input.onkeydown=e=>{
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();select(active+(e.key==='ArrowDown'?1:-1))}
  if(e.key==='Enter'){e.preventDefault();run(active)}
 };
 document.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!e.altKey){
   if(palette.open){e.preventDefault();palette.close()}
   else if(!document.querySelector('dialog[open]')){e.preventDefault();jump.click()}
  }
 });
 palette.onclick=e=>{if(e.target===palette)palette.close()};
 apply();
 const display=applyDisplay;
 applyDisplay=function(...args){const result=display(...args);apply();window.ArenaDesk?.sync();return result};
 return {apply,icon,button,iconOnly,labelButton,status,names};
})();
