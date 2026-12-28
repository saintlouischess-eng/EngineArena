'use strict';
/* Workspace production is supplied by workers, even while this view is closed. */
(()=>{
 const t=(key)=>ArenaI18n.t(key), id=x=>document.getElementById(x);
 const node=(tag,cls,text)=>{
  const x=document.createElement(tag);
  if(cls)x.className=cls;
  if(text!==undefined)x.textContent=text;
  return x;
 };
 const button=(key,icon,style)=>ArenaShell.button(t(key),icon,style);
 const number=x=>x==null?'—':x.toLocaleString(ArenaI18n.locale,{maximumFractionDigits:1});
 const logDate=s=>new Date(s+'T12:00:00').toLocaleDateString(ArenaI18n.locale,{month:'short',day:'numeric'});
 const clock=stamp=>new Date(stamp*1000).toLocaleTimeString(ArenaI18n.locale,{hour:'numeric',minute:'2-digit',second:'2-digit'});
 const formattedHour=stamp=>new Date(stamp*1000).toLocaleString(ArenaI18n.locale,{year:'numeric',month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
 const dialog=node('dialog','ea-production');dialog.id='productionPanel';
 dialog.setAttribute('aria-labelledby','prodHeading');
 const shortcut=button('Today','chart','subtle');shortcut.id='productionButton';
 shortcut.setAttribute('aria-haspopup','dialog');shortcut.setAttribute('aria-controls',dialog.id);
 const count=node('b','','…');shortcut.append(count);
 const caption=t('Combined production');shortcut.title=caption;
 const menu=button('Combined production','chart');menu.id='productionMenu';
 id('cpuAllocation').after(menu);
 document.querySelector('.header-actions').prepend(shortcut);
 const head=node('div','pr-head'),title=node('div'),heading=node('h2','',caption),stamp=node('div','pr-muted');
 heading.id='prodHeading';
 title.append(heading,stamp);
 const close=button('Close','', 'subtle');close.replaceChildren('×');close.setAttribute('aria-label',t('Close'));close.id='productionClose';
 const csv=button('Weekly CSV','standings','subtle'),html=button('Weekly HTML','files','subtle');
 csv.id='productionCsv';html.id='productionHtml';
 const controls=node('div','pr-controls');controls.append(csv,html,close);head.append(title,controls);
 const notice=node('p','pr-notice'),detail=node('div','pr-content');
 notice.setAttribute('role','status');notice.hidden=true;
 const main=node('div','pr-tiles'),facts=node('div','pr-facts');
 const graph=node('section','pr-box'),chartTitle=node('div','pr-heading'),chart=node('div','pr-chart');
 const tabs=node('div','pr-tabs'),week=button('7 days',''),month=button('30 days','');
 week.id='production7';month.id='production30';tabs.append(week,month);
 const chartNote=node('div','pr-muted'),chartName=node('div');
 chartName.append(node('h3','',t('Daily production')),chartNote);
 chartTitle.append(chartName,tabs);graph.append(chartTitle,chart);
 const hover=node('div','pr-hover');hover.setAttribute('aria-live','polite');graph.append(hover);
 const key=node('div','pr-key');graph.append(key);
 const contributors=node('section','pr-box'),tableWrap=node('div','pr-scroll');
 const workspaceHeading=node('div','pr-heading'),interval=node('div','pr-tabs');
 const dayShare=button('24 hours',''),weekShare=button('7 days','');
 dayShare.id='productionDayShare';weekShare.id='productionWeekShare';
 interval.append(dayShare,weekShare);workspaceHeading.append(node('h3','',t('Open workspaces')),interval);
 contributors.append(workspaceHeading,tableWrap);
 const forecast=node('section','pr-box pr-outlook'),est=node('div','pr-est');
 forecast.append(node('h3','',t('Projected at current pace')),est,node('p','pr-muted',t('Assumes continuous play at current limits. Paused and draining workspaces add no projected games.')));
 const meta=node('details','pr-meta');
 meta.append(node('summary','',t('How totals work')),node('p','',t('Counts official tournament results by local finish time. Replays replace earlier results. Closed workspaces leave the total until reopened.')));
 meta.append(node('p','',t('Weeks start on Sunday. Rolling counts use completed minutes. Records use completed calendar days and clock hours.')));
 meta.append(node('p','',t('Pace uses up to three active hours at current limits. Efficiency divides that pace by allocated CPU threads. CPU load is for the whole PC.')));
 const foot=node('div','pr-foot');
 detail.append(main,facts,forecast,graph,contributors,foot,meta);
 dialog.append(head,notice,detail);document.body.append(dialog);
 let current=null,days=7,busy=false,weekly=false;
 const colors=['#20bfa1','#608fe9','#ebaa43','#c07be0','#ed7964','#5db7d7','#abbd56','#ce839d'];
 const color=i=>colors[i%colors.length];
 const keyFor=(name,i)=>{
  const span=node('span','pr-name',name);span.style.setProperty('--pr-color',color(i));return span;
 };
 const fields=[['running','Running now'],['cpus','CPU threads'],['rate','Games / hour'],['today','Today'],['yesterday','Yesterday'],['last_hour','Last 60 min'],['last_day','Last 24 hours'],['last_week','Last 7 days'],['week','This week'],['month','This month'],['year','This year'],['total','All time'],['share','24h share'],['week_share','7d share'],['efficiency','Games / CPU-hour']];
 const outlook=[['day','Next 24 hours'],['week','Next 7 days'],['month','Next 30 days'],['year','Next 365 days'],['end_day','By midnight'],['end_week','By week end']];
 const phases={paused:'Paused',idle:'Idle',draining:'Draining',waiting:'Waiting',running:'Running'};
 function tile(label,value,sub){
  const item=node('div','pr-tile');
  item.append(node('span','pr-muted',t(label)),node('strong','',value));
  if(sub)item.append(node('small','pr-muted',sub));
  return item;
 }
 function draw(){
  if(!current)return;
  const {rows,totals:m,dates}=current, start=dates.length-days;
  const top=Math.max(1,...m.series.slice(start));
  week.setAttribute('aria-pressed',String(days===7));month.setAttribute('aria-pressed',String(days===30));
  chart.dataset.days=days;
  chartNote.textContent=logDate(dates[start])+' – '+logDate(dates.at(-1))+' · '+number(m.series.slice(start).reduce((a,b)=>a+b,0))+' '+t('Games')+' · '+t('Includes today so far');
  const active=document.activeElement?.dataset?.day;
  const parts=[];
  for(let i=start;i<dates.length;i++){
   const label=dates[i]+'  ·  '+number(m.series[i])+'  |  '+rows.map(r=>r.name+' '+number(r.series[i])).join('  ·  ');
   const bar=node('button','pr-column');bar.type='button';bar.dataset.day=dates[i];
   bar.setAttribute('aria-label',label);bar.title=label;
   const rack=node('span','pr-rack');
   rows.forEach((r,j)=>{
    if(!r.series[i])return;
    const segment=node('i');segment.style.height=(100*r.series[i]/top)+'%';segment.style.background=color(j);rack.append(segment);
   });
   const show=days===7||i===start||i===dates.length-1||(i-start)%5===0;
   bar.append(node('span','pr-value',days===7?number(m.series[i]):''),rack,node('span','pr-day',show?(days===7?logDate(dates[i]):dates[i].slice(-2)):''));
   bar.onfocus=bar.onmouseenter=bar.onclick=()=>{hover.textContent=label};
   if(i===dates.length-1){bar.classList.add('pr-today');hover.textContent=label}
   parts.push(bar);
  }
  chart.replaceChildren(...parts);
  key.replaceChildren(...rows.map((r,i)=>keyFor(r.name,i)));
  if(active)parts.find(b=>b.dataset.day===active)?.focus({preventScroll:true});
 }
 function cells(tr,tag,values){
  for(const item of values){
   const td=node(tag);
   if(item instanceof Node)td.append(item);else td.textContent=String(item);
   tr.append(td);
  }
  return tr;
 }
 function table(rows,m){
  const table=node('table','pr-table');
  const columns=['Workspace','Running now','Games / hour','Today','Last 24 hours','Last 7 days',weekly?'7d share':'24h share',weekly?'Next 7 days':'Next 24 hours'];
  dayShare.setAttribute('aria-pressed',String(!weekly));weekShare.setAttribute('aria-pressed',String(weekly));
  cells(table.createTHead().insertRow(),'th',columns.map(t));
  const body=table.createTBody();
  [...rows,m].forEach((r,i)=>{
   const total=r===m,share=weekly?r.week_share:r.share;
   const name=node('div','pr-cell');
   name.append(total?node('span','',t('Combined')):keyFor(r.name,i));
   if(!total)name.append(node('small','pr-muted',t(phases[r.state])+' · '+number(r.cpus)+' '+t(r.cpus===1?'CPU thread':'CPU threads')+' · '+clock(r.as_of)));
   const tr=cells(body.insertRow(),'td',[name,number(r.running),number(r.rate),number(r.today),number(r.last_day),number(r.last_week),
     share==null?'—':number(share*100)+'%',number(weekly?r.forecast?.week:r.forecast?.day)]);
   if(total)tr.className='pr-total';
  });
  return table;
 }
 function paint(){
  const d=current,m=d.totals;
  const warnings=[];
  if(d.duplicates)warnings.push(t('Duplicate copies counted once.'));
  if(m.rate==null)warnings.push(t('Measuring the new pace. Forecasts resume when every running workspace has enough results.'));
  
  notice.hidden=!warnings.length;notice.textContent=warnings.join(' ');
  stamp.textContent=t('Open workspaces')+' '+number(d.rows.length)+'  ·  '+d.dates.at(-1)+'  ·  '+clock(d.updated);
  main.replaceChildren(tile('Today',number(m.today),t('Yesterday')+'  '+number(m.yesterday)),
   tile('Last 24 hours',number(m.last_day),t('Last 60 min')+'  '+number(m.last_hour)),
   tile('Last 7 days',number(m.last_week),t('Daily average')+'  '+number(m.last_week/7)),
   tile('Games / hour',number(m.rate),t('Running now')+' '+number(m.running)+'  ·  '+number(m.cpus)+' '+t(m.cpus===1?'CPU thread':'CPU threads')));
  facts.replaceChildren(...[['This week',m.week],['This month',m.month],['This year',m.year],['All time',m.total],['CPU load',d.cpu==null?null:number(d.cpu)+'%'],['Games / CPU-hour',m.efficiency]].map(([k,v])=>tile(k,number(v))));
  est.replaceChildren(...outlook.map(([k,label])=>tile(label,number(m.forecast?.[k]))));
  draw();
  tableWrap.replaceChildren(table(d.rows,m));
  foot.replaceChildren(tile('Best day',number(d.best_day?.[0]),d.best_day?.[1]),tile('Best hour',number(d.best_hour?.[0]),d.best_hour?formattedHour(d.best_hour[1]):''));
 }
 function dayRows(d){
  return d.dates.slice(-7).map((date,i)=>[date,...[...d.rows,d.totals].map(r=>r.series.at(i-7))]);
 }
 function exportReport(asHtml){
  if(!current)return;
  const d=current, labels=[...d.rows.map(r=>r.name),t('Combined')];
  const grid=[[t('Daily production'),...labels],...dayRows(d),[],
   [t('Workspace'),...fields.map(([,label])=>t(label)),...outlook.map(([,label])=>t(label))],
   ...[...d.rows,d.totals].map((r,i)=>[labels[i],...fields.map(([k])=>r[k]==null?'':k.endsWith('share')?Number((100*r[k]).toFixed(2))+'%':Number(r[k].toFixed(2))),...outlook.map(([k])=>r.forecast?.[k]??'')])];
  const records=[[t('Best day'),d.best_day?.[1]||'—',d.best_day?.[0]??'—'],[t('Best hour'),d.best_hour?formattedHour(d.best_hour[1]):'—',d.best_hour?.[0]??'—'],[t('CPU load'),d.cpu==null?'—':number(d.cpu)+'%']];
  const title=caption+' · '+d.dates.at(-7)+' – '+d.dates.at(-1);
  const file='Engine-Arena-production-'+d.dates.at(-1);
  const note=t('Today')+' · '+new Date(d.updated*1000).toLocaleString(ArenaI18n.locale)+' · '+t('Assumes continuous play at current limits. Paused and draining workspaces add no projected games.');
  if(!asHtml){
   const safe=v=>'"'+(/^[\s]*[=+@-]/.test(String(v))?"'":'')+String(v).replaceAll('"','""')+'"';
   download(file+'.csv','\ufeff'+[[title],[note],...grid,[],...records].map(r=>r.map(safe).join(',')).join('\r\n')+'\r\n','text/csv');return;
  }
  const report=document.implementation.createHTMLDocument(title);
  const charset=report.createElement('meta');charset.setAttribute('charset','utf-8');report.head.prepend(charset);
  const style=node('style','', 'body{font:16px/1.55 system-ui;color:#142e3b;margin:3%}h1{font-size:24px}table{border-collapse:collapse;min-width:60%;font-variant-numeric:tabular-nums}th,td{padding:5px 14px;border-bottom:1px solid #ccdbe1;text-align:right}th{color:white;background:#164852}th:first-child,td:first-child{text-align:left}tr:nth-child(even){background:#edf6f5}p{max-width:80ch}');
  report.head.append(style);report.body.append(node('h1','',title),node('p','',note));
  const daysTable=node('table');cells(daysTable.createTHead().insertRow(),'th',grid[0]);
  for(const r of grid.slice(1,8))cells(daysTable.insertRow(),'td',r);
  report.body.append(daysTable,node('h2','',t('Open workspaces')));
  const summary=node('table');cells(summary.createTHead().insertRow(),'th',[t('Workspace'),...labels]);
  for(let j=1;j<grid[9].length;j++)cells(summary.insertRow(),'td',[grid[9][j],...grid.slice(10).map(r=>r[j])]);
  report.body.append(summary,...records.map(row=>node('p','',row.join(' · '))),...[...meta.querySelectorAll('p')].map(p=>p.cloneNode(true)));
  download(file+'.html','<!doctype html>'+report.documentElement.outerHTML,'text/html');
 }
 async function refresh(){
  if(busy)return;
  busy=true;
  try{
   const data=await api('production');
   if(data.status==='desktop'){shortcut.hidden=true;menu.hidden=true;return}
   if(data.status!=='ok')throw Error(data.status);
   current=data;count.textContent=number(data.totals.today);
   shortcut.title=caption+' · '+t('Today')+' '+count.textContent+' · '+t('Last 7 days')+' '+number(data.totals.last_week);
   shortcut.setAttribute('aria-label',shortcut.title);
   detail.hidden=false;csv.disabled=html.disabled=false;
   if(dialog.open)paint();
  }catch(e){
   current=null;detail.hidden=true;notice.hidden=false;
   notice.textContent=e.message==='loading'?t('Loading saved results…'):t('Production unavailable. Retrying…');
   stamp.textContent='';count.textContent='…';shortcut.title=caption;shortcut.setAttribute('aria-label',caption);
   csv.disabled=html.disabled=true;
  }finally{busy=false}
 }
 function open(){
  const actions=menu.closest('details');if(actions)actions.open=false;
  if(current)paint();else{detail.hidden=true;csv.disabled=html.disabled=true}
  dialog.showModal();refresh();
 }
 close.onclick=()=>dialog.close();
 dialog.addEventListener('click',e=>{if(e.target===dialog){const r=dialog.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close()}});
 shortcut.onclick=menu.onclick=open;
 week.onclick=()=>{days=7;draw()};month.onclick=()=>{days=30;draw()};
 dayShare.onclick=()=>{weekly=false;if(current)paint()};
 weekShare.onclick=()=>{weekly=true;if(current)paint()};
 csv.onclick=()=>exportReport(false);html.onclick=()=>exportReport(true);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
 setInterval(()=>{if(!document.hidden)refresh()},5000);
 refresh();
})();
