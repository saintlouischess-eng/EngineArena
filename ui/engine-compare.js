'use strict';
// A settled comparison is a point-in-time report. Never rewrite rc_anchors.
window.ArenaCompare=(()=>{
 const {button,iconOnly}=ArenaShell;
 const t=(key,...values)=>ArenaI18n.t(key,...values);
 const number=(v,digits=0)=>Number.isFinite(v)?ArenaI18n.number(v,{minimumFractionDigits:digits,maximumFractionDigits:digits}):'—';
 const signed=(value,unit='')=>!Number.isFinite(value)?'—':(value>=.05?'+':'')+number(Math.abs(value)<.05?0:value,1)+unit;
 const pct=value=>Number.isFinite(value)?number(value,1)+'%':'—';
 const bounds=(interval,label='',formatter=signed)=>interval?formatter(interval[0])+' … '+formatter(interval[1])+label:t('Unavailable');
 const open=button(t('Compare engines'),'analysis');open.id='rcCompare';
 $('#rcAnchor').before(open);
 const saved=new Map();
 function settings(){
  open.disabled=RatingDesk.category==='all'||!RatingDesk.data;
  open.title=RatingDesk.category==='all'?t('Select one time category for comparison.'):t('Compare two configurations without moving the saved anchor.');
 }
 function field(label){
  const f=document.createElement('div');f.className='ea-choice';
  const prompt=document.createElement('label');prompt.textContent=label;
  const filter=document.createElement('input');
  filter.type='search';filter.autocomplete='off';filter.placeholder=t('Filter by name or ID');
  filter.setAttribute('aria-label',label+' · '+filter.placeholder);
  const select=document.createElement('select');select.setAttribute('aria-label',label);
  prompt.append(select);f.append(filter,prompt);
  return {f,select,filter};
 }
 function describe(row){
  return (row.rank?'#'+row.rank+'  ':'')+row.name+'  ·  '+(Number.isFinite(row.rating)?number(row.rating,1):'—')+'  ·  '+row.short_id;
 }
 function scores(v,unit){
  const title=t('Direct results');
  const record=v.record,observed=v.direct;
  const head=`<article><h3>${esc(title)}</h3><strong>${number(record.wins)} <em>${esc(t('W'))}</em> ${number(record.draws)} <em>${esc(t('D'))}</em> ${number(record.losses)} <em>${esc(t('L'))}</em></strong>
    <span>${number(record.games)} ${esc(t('games'))} · ${pct(record.score_pct)} · ${number(record.white_games)} ${esc(t('White'))} / ${number(record.black_games)} ${esc(t('Black'))}</span>
    <p>${esc(t('All direct official results in the selected source filters.'))}</p></article>`;
  const boundsText=[];
  if(observed.ci_pct)boundsText.push(t('Normal approximation')+' · '+unit+' · '+bounds(observed.ci_pct,'',pct));
  if(observed.conservative_pct)boundsText.push(t('Conservative bound')+' · '+unit+' · '+bounds(observed.conservative_pct,'',pct));
  if(!boundsText.length)boundsText.push(t('No eligible direct comparisons.'));
  const used=`<article><h3>${esc(t('Direct rating samples'))}</h3><strong>${pct(observed.score_pct)}</strong>
    <span>${esc(t('{0} pairs and {1} individual games',number(observed.pairs),number(observed.unpaired)))}</span>
    <p>${boundsText.map(line=>esc(line)).join('<br>')}</p></article>`;
  return head+used;
 }
 function fitCard(title,value,unit,holdout){
  if(!value)return '<article><h3>'+esc(title)+'</h3><p>'+esc(t('Select all opponents to exclude direct games without using them to choose a range.'))+'</p></article>';
  if(value.delta==null){
   const note=holdout?t('No finite comparison through the remaining field.'):t('Both configurations need finite ratings in the same reference group.');
   return '<article><h3>'+esc(title)+'</h3><strong>—</strong><p>'+esc(note)+'</p></article>';
  }
  const reason=value.ci?unit+' · '+bounds(value.ci,' Elo'):t('Not enough variation for a normal interval.');
  return '<article><h3>'+esc(title)+'</h3><strong>'+signed(value.delta,' Elo')+'</strong><span>'+esc(reason)+'</span><p>'+
    esc(t('Expected score'))+' '+pct(value.score_pct)+(value.los==null?'':' · '+esc(t('LOS'))+' '+pct(value.los))+'</p></article>';
 }
 function render(v,host){
  const scope=[v.pool,rcT(rcLabels[v.category]),...['rcHardware','rcCondition','rcFailures','rcRange'].map(id=>$('#'+id)?.selectedOptions[0]?.textContent).filter(Boolean)];
  if(v.filters.tid||v.filters.event)scope.push(t('Filtered competition or conditions'));
  const time=new Date(v.snapshot*1000).toLocaleString(ArenaI18n.locale);
  const unit=number(v.confidence,Number.isInteger(v.confidence)?0:2)+'% '+t('CI');
  const common=v.common,eligible=v.direct;
  const left='<b>'+esc(v.first.name)+'</b>',right='<b>'+esc(v.second.name)+'</b>';
  const comparison=common.opponents?
    [pct(common.first.score_pct)+' · '+number(common.first.games)+' '+t('games'),pct(common.second.score_pct)+' · '+number(common.second.games)+' '+t('games')]:
    ['—','—'];
  const row=(label,key,i)=>'<div><strong>'+label+'</strong><span>'+esc(comparison[i])+'</span><div class="ea-score-track" aria-hidden="true"><i style="width:'+Math.max(0,Math.min(100,common[key].score_pct||0))+'%"></i></div></div>';
  host.innerHTML='<p class="ea-compare-scope">'+esc(scope.join(' · '))+'</p>'+
   '<div class="ea-compare-reference"><span>'+left+' − '+right+'</span><span>'+esc(time)+'</span></div>'+
   '<div class="ea-compare-grid">'+fitCard(t('Rating difference'),v.gap,unit,false)+fitCard(t('Without direct games'),v.field_only,unit,true)+scores(v,unit)+'</div>'+
   '<div class="ea-common"><h3>'+esc(t('Common opponents'))+' · '+number(common.opponents)+'</h3>'+row(left,'first',0)+row(right,'second',1)+
   '<p>'+esc(t('Each shared opponent has equal weight. The two engines may have faced different openings or different numbers of games.'))+'</p></div>'+
   (v.record.games!==eligible.games?'<p class="ea-compare-caution">'+esc(t('Only {0} of {1} direct games are in the rating samples.',number(eligible.games),number(v.record.games)))+'</p>':'')+
   '<details class="ea-method"><summary>'+esc(t('How to read this comparison'))+'</summary><p>'+
   esc(t('All scores and gaps are from the first engine’s perspective. The difference is fitted with the other engine at zero, accounting for covariance. Your saved reference stays unchanged.'))+
   '</p><p>'+esc(t('The second fit removes all direct results between these two engines. It estimates a score from the remaining field. Each complete pair counts once, as does each unpaired game.'))+
   '</p><p>'+esc(t('The direct score uses independent samples. With few pairs or little variation the normal approximation can be too narrow. The conservative bound uses the full range of possible scores.'))+
   '</p><p>'+esc(t('Intervals and likelihood of superiority are approximate fixed-sample measures. A time category can include several clocks, books and machines. Use the exact conditions filter to narrow the evidence.'))+
   '</p></details>';
 }
 async function show(){
  if(RatingDesk.category==='all')throw Error(t('Select one time category for comparison.'));
  const query={view:'compare',offset:0,q:'',sort:'rating',direction:'desc'};
  const key=rcQuery(query);
  modal(t('Compare engines'),'<div id="eaCompare"><div class="ea-pick-compare"></div><div class="ea-contrast-results" aria-live="polite"></div></div>',
   '<button id="eaSaveComparison" disabled>'+esc(t('Save text'))+'</button><button class="primary" id="eaRefreshComparison" disabled>'+esc(t('Refresh'))+'</button>');
  const host=$('#eaCompare'),picks=host.firstChild,result=host.lastChild,save=$('#eaSaveComparison'),refresh=$('#eaRefreshComparison');
  result.textContent=t('Loading configurations…');
  const received=await api('rating-center?'+key);
  if(!host.isConnected)return;
  const choices=received.choices;
  if(choices.length<2){result.textContent=t('This view needs two rated configurations.');return}
  const left=field(t('First engine')),right=field(t('Second engine')),swap=iconOnly(t('Swap engines'),'arrow');
  left.select.id='eaCompareLeft';right.select.id='eaCompareRight';swap.id='eaSwap';
  left.select.parentElement.htmlFor=left.select.id;right.select.parentElement.htmlFor=right.select.id;
  picks.append(left.f,swap,right.f);
  let generation=0,plain='';
  const fill=(entry,preferred)=>{
   const term=entry.filter.value.trim().toLocaleLowerCase(ArenaI18n.locale),match=choices.filter(v=>!term||
    [v.name,v.id,v.short_id,...(v.profile_names||[])].some(name=>name?.toLocaleLowerCase(ArenaI18n.locale).includes(term)));
   entry.select.replaceChildren(...match.map(v=>new Option(describe(v),v.id)));
   if(match.some(v=>v.id===preferred))entry.select.value=preferred;
   entry.select.disabled=!match.length;
  };
  const displayed=(RatingDesk.data?.items||[]).map(x=>x.id);
  const preferred=saved.get(key)||displayed;
  fill(left,preferred[0]);fill(right,preferred[1]);
  if(right.select.value===left.select.value)right.select.selectedIndex=left.select.selectedIndex===0?1:0;
  const load=async()=>{
   const request=++generation;
   const first=left.select.value,second=right.select.value;
   save.disabled=true;refresh.disabled=true;
   if(!first||!second||first===second){
    result.textContent=t('Choose two distinct engine configurations.');
    return;
   }
   result.textContent=t('Calculating both comparisons…');
   try{
    const v=await api('rating-center?'+key+'&first='+encodeURIComponent(first)+'&second='+encodeURIComponent(second));
    if(request!==generation||!host.isConnected)return;
    saved.set(key,[first,second]);if(saved.size>10)saved.delete(saved.keys().next().value);
    render(v,result);
    plain=[describe(v.first),describe(v.second),'',result.querySelector('.ea-compare-scope').textContent,
           result.querySelector('.ea-compare-reference').innerText,'',
           ...[...result.querySelectorAll('.ea-compare-grid article')].map(row=>row.innerText),
           '',result.querySelector('.ea-common').innerText,result.querySelector('.ea-compare-caution')?.textContent||'',
           ...[...result.querySelectorAll('.ea-method p')].map(p=>p.textContent)].join('\n');
    save.disabled=false;
   }catch(err){if(request===generation)result.textContent=err.message}
   finally{if(request===generation)refresh.disabled=false}
  };
  for(const entry of [left,right]){
   const other=entry===left?right:left;
   entry.select.onchange=load;
   entry.filter.oninput=()=>{
    const current=entry.select.value;fill(entry,current);
    if(entry.select.value===other.select.value&&entry.select.options.length>1)entry.select.selectedIndex=entry.select.selectedIndex?0:1;
    if(current!==entry.select.value){
     ++generation;save.disabled=true;
     result.textContent=t('Select a configuration and refresh.');
     refresh.disabled=false;
    }
   };
   entry.filter.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();load()}};
  }
  swap.onclick=()=>{
   const first=left.select.value,second=right.select.value;
   left.filter.value=right.filter.value='';fill(left,second);fill(right,first);load();
  };
  refresh.onclick=load;
  save.onclick=()=>download('Engine-Arena-comparison.txt',plain,'text/plain;charset=utf-8');
  await load();
 }
 open.onclick=safely(show);settings();
 return {settings,show};
})();
