'use strict';
// One committed attempt is visible at a time. Browse it without changing
// the live board, tournament clock, adjudication or published results.
window.ArenaReplay=(()=>{
 const {icon,button}=ArenaShell;
 const t=(k,...args)=>ArenaI18n.t(k,...args);
 const n=(v,max=0)=>Number.isFinite(v)?ArenaI18n.number(v,{maximumFractionDigits:max}):'—';
 const el=(tag,c='',text)=>{
  const e=document.createElement(tag);if(c)e.className=c;if(text!==undefined)e.textContent=text;return e
 };
 const link=(id,label,key,fn,style='')=>{
  const b=button(label,key,style);b.id=id;b.onclick=safely(fn);return b
 };
 const score=s=>{
  if(Number.isFinite(s?.mate))return '#'+String(s.mate).replace('-','−');
  if(!Number.isFinite(s?.cp))return '—';
  return (s.score_bound==='lowerbound'?'≥':s.score_bound==='upperbound'?'≤':'')+
      (s.cp>0?'+':'')+ArenaI18n.number(s.cp/100,{minimumFractionDigits:2,maximumFractionDigits:2})
 };
 const time=value=>Number.isFinite(value)?(value<1?n(value*1000,3)+' ms':n(value,3)+' s'):'—';
 let generation=0,dispose=()=>{};
 function chart(parent,moves,labels,select,seek){
  const metric=select.value;
  const values=moves.map((m,i)=>{
   const info=m.info||{},side=labels[i].side;
   const raw=metric==='elapsed'?m.elapsed:metric==='remaining'?m.clocks?.[side]?.remaining:info[metric];
   return Number.isFinite(raw)?raw:null
  });
  parent.replaceChildren();
  let high=-Infinity,low=Infinity;
  for(const v of values)if(v!==null){low=Math.min(low,v);high=Math.max(high,v)}
  if(low===Infinity){parent.append(el('p','caption',t('No reported data for this metric.')));return ()=>{}}
  if(metric==='cp'){high=Math.max(0,high);low=Math.min(0,low)}
  const ns='http://www.w3.org/2000/svg';
  function svg(type,attr,parent){
   const e=document.createElementNS(ns,type);
   for(const [k,v] of Object.entries(attr))e.setAttribute(k,v);
   if(parent)parent.append(e);
   return e
  }
  const plot=svg('svg',{viewBox:'0 0 640 112',preserveAspectRatio:'none',role:'img','aria-label':select.selectedOptions[0].textContent},parent);
  const x=i=>7+626*(values.length>1?i/(values.length-1):.5);
  const y=v=>high===low?56:104-96*(v-low)/(high-low);
  const format=v=>metric==='elapsed'||metric==='remaining'?time(v):n(v,2);
  const large=el('small','ea-axis-max',format(high)),small=el('small','ea-axis-min',format(low));
  parent.append(large);if(high!==low)parent.append(small);
  for(let i=0;i<=4;i++)svg('line',{x1:7,x2:633,y1:8+i*24,y2:8+i*24,class:'ea-chart-line'},plot);
  if(high>0&&low<0)svg('line',{x1:7,x2:633,y1:y(0),y2:y(0),class:'ea-graph-zero'},plot);
  for(const side of ['white','black']){
   let d='',drawing=false,last=null,count=0;
   const points=[];
   for(let i=0;i<values.length;i++){
    if(labels[i].side!==side)continue;
    if(values[i]===null){
     if(count===1)points.push(last);
     drawing=false;count=0;continue
    }
    last=[x(i),y(values[i])];d+=(drawing?'L':'M')+last[0].toFixed(2)+' '+last[1].toFixed(2);
    drawing=true;count++;
   }
   if(count===1)points.push(last);
   svg('path',{d,class:'ea-replay-line ea-trace-'+side,fill:'none'},plot);
   for(const pt of points)svg('circle',{cx:pt[0],cy:pt[1],r:2.4,class:'ea-trace-'+side},plot)
  }
  const needle=svg('line',{x1:0,x2:0,y1:3,y2:109,class:'ea-graph-needle'},plot);
  const point=svg('circle',{cx:0,cy:0,r:4,class:'ea-replay-dot'},plot);
  function nearest(e){
   const box=plot.getBoundingClientRect(),px=(e.clientX-box.left)/Math.max(box.width,1)*640;
   return Math.max(0,Math.min(values.length-1,Math.round((px-7)*(values.length-1)/626)))
  }
  plot.onclick=e=>seek(nearest(e)+1);
  plot.onpointermove=e=>{
   const i=nearest(e);parent.title=labels[i].label+' '+moves[i].san+' · '+(values[i]===null?'—':format(values[i]))
  };
  return ply=>{
   const current=ply-1;
   needle.setAttribute('visibility',ply?'visible':'hidden');
   if(ply)for(const attr of ['x1','x2'])needle.setAttribute(attr,x(current));
   const dot=ply&&values[current]!==null;
   point.setAttribute('visibility',dot?'visible':'hidden');
   if(dot){point.setAttribute('cx',x(current));point.setAttribute('cy',y(values[current]))}
  }
 }
 async function show(id,aid=null){
  const request=++generation;
  const previous=$('#modal').open?$('#modalContent').firstElementChild:null;
  const name='games/'+encodeURIComponent(id)+'/replay';
  const g=await api(name+(aid?'?attempt='+encodeURIComponent(aid):''));
  if(generation!==request||previous&&(!previous.isConnected||!$('#modal').open)||
       !previous&&$('#modal').open)return;
  dispose();
  const attempt=g.attempts.find(a=>a.id===g.selected),moves=g.moves;
  const title=t('Game')+' '+n(g.number+1)+(g.paired?'  ·  '+t('Opening pair')+' '+n(g.pair_no+1):'');
  modal(title,'<div id="eaReplay"></div>');
  const dialog=$('#modal'),host=$('#eaReplay');
  const r=el('div','ea-replay-main'),left=el('div','ea-replay-left'),right=el('div','ea-replay-right');
  const clocks=el('div','ea-r-clocks focus-clocks'),board=el('div','ea-r-board'),tools=el('div','ea-scrub-controls');
  clocks.id='replayClocks';board.id='replayBoard';
  const profiles={white:{name:g.white_name},black:{name:g.black_name},game:id};
  clocks.innerHTML=clockFace(profiles,'white')+clockFace(profiles,'black');
  for(const clock of clocks.children)clock.removeAttribute('data-clock-game');
  const fields=g.root.split(' '),shift=fields[1]==='b'?1:0;
  const labels=moves.map((m,i)=>{
   const white=(i+shift)%2===0,full=Number(fields[5]||1)+Math.floor((i+shift)/2);
   return {side:white?'white':'black',label:full+(white?'.':'…'),prefix:white?full+'. ':i===0?full+'… ':''}
  });
  let ply=moves.length,flip=!!state.flip,playing=0,active=null,needle=()=>{},frame=0;
  const play=button(t('Play'),'play','ea-r-play');
  play.id='eaReplayPlay';
  const slider=el('input','ea-r-slider');
  slider.type='range';slider.min=0;slider.max=moves.length;slider.step=1;slider.disabled=!moves.length;slider.setAttribute('aria-label',t('Game moves'));
  const plyText=el('strong','ea-r-counter');plyText.id='replayPly';
  const back=link('replayBack','‹',null,()=>seek(ply-1));
  const next=link('replayForward','›',null,()=>seek(ply+1));
  const first=link('replayFirst','|‹',null,()=>seek(0));
  const last=link('replayLast','›|',null,()=>seek(moves.length));
  for(const [b,text] of [[first,t('Beginning')],[back,t('Previous move')],[next,t('Next move')],[last,t('Final position')]]){
   b.classList.add('ea-r-step');b.setAttribute('aria-label',text);b.title=text
  }
  const speed=el('select','ea-r-speed');speed.setAttribute('aria-label',t('Replay speed'));
  for(const k of [.5,1,2,4])speed.add(new Option(n(k,1)+'×',String(k)));speed.value='1';
  const flipButton=link('eaReplayFlip',t('Flip'),'boards',()=>{flip=!flip;paint()});
  tools.append(first,back,play,next,last,plyText,speed,flipButton);
  left.append(clocks,board,slider,tools);
  const head=el('div','ea-r-heading'),picker=el('select'),result=el('div','ea-r-result');
  const label=el('label','',t('Attempt'));
  picker.id='attemptPicker';label.htmlFor=picker.id;
  for(const [i,a] of g.attempts.entries()){
   const official=g.official===a.id&&!g.invalid;
   const caption=[a.seq,ArenaI18n.message(a.mode),ArenaI18n.message((a.reason||'running').replaceAll('_',' ')),
                  official?t('Official'):t('Not official')].join(' · ');
   picker.add(new Option(caption,String(i),false,a.id===g.selected))
  }
  if(!attempt)picker.add(new Option(t('Not started'),''));
  picker.disabled=g.attempts.length<2;
  const outcome=attempt?.result||'*';
  result.textContent=outcome==='1/2-1/2'?'½–½':outcome;
  head.append(result,label,picker);
  const message=el('p','ea-r-termination');message.id='attemptResult';
  message.textContent=[attempt?.detail,g.warning].filter(Boolean).join(' · ');message.hidden=!message.textContent;
  const readout=el('div','ea-r-readout');
  const metrics=[t('Move'),t('Evaluation (pawns)'),t('Depth'),t('Time spent on move'),t('Nodes per second')].map(label=>{
   const stat=el('div'),value=el('strong','', '—');stat.append(el('small','',label),value);readout.append(stat);return value
  });
  readout.title=t('White perspective');
  const list=el('div','ea-r-moves');list.id='moveList';list.setAttribute('aria-label',t('Game moves'));
  // One delegated listener. Sliding the cursor never rebuilds every move.
  let start=-1,stop=-1;
  function rebuild(){
   const half=132;
   const index=Math.max(0,ply-1);
   if(index>=start&&index<stop)return;
   start=Math.max(0,index-half);stop=Math.min(moves.length,start+2*half);
   start=Math.max(0,stop-2*half);
   const content=document.createDocumentFragment();
   const more=(value,at)=>{
    const b=el('button','ea-r-more',value);b.type='button';b.dataset.jump=at;content.append(b)
   };
   if(start>0)more('‹ '+n(start),start);
   for(let i=start;i<stop;i++){
    const row=moves[i],b=el('button','',labels[i].prefix+row.san);
    b.type='button';b.dataset.ply=i+1;b.title=labels[i].label+' '+row.san+' · '+row.uci;
    if(i<g.book||row.info?.source==='book')b.classList.add('ea-r-book');
    b.setAttribute('aria-pressed','false');
    b.tabIndex=-1;content.append(b)
   }
   if(stop<moves.length)more(n(moves.length-stop)+' ›',stop+1);
   if(!moves.length)content.append(el('span','caption',t('No moves recorded.')));
   list.replaceChildren(content);active=null
  }
  list.onclick=e=>{
   const b=e.target.closest('button');if(b)seek(Number(b.dataset.ply||b.dataset.jump))
  };
  const row=el('div','ea-r-metric-row'),select=el('select');
  select.id='graphMetric';select.setAttribute('aria-label',t('Graph metric'));
  for(const [key,text] of [['cp',t('Evaluation (cp, White perspective)')],['depth',t('Depth (plies)')],['nodes',t('Nodes')],
   ['nps',t('Nodes / second')],['time',t('Reported search time (ms)')],['hashfull',t('Hash occupancy (per mille)')],
   ['tbhits',t('Tablebase hits')],['elapsed',t('Move elapsed time (s)')],['remaining',t('Time remaining')]])select.add(new Option(text,key));
  row.append(select,el('span','ea-trace-white',t('White')),el('span','ea-trace-black',t('Black')));
  const plot=el('div','ea-r-graph');plot.id='moveGraph';
  const lineButton=link('eaReportedLine',t('Engine line'),'analysis',openLine);
  row.append(lineButton);
  const linePanel=el('section','ea-pv');linePanel.hidden=true;
  right.append(head,message,readout,list,row,plot,linePanel);
  r.append(left,right);host.append(r);
  const opening=el('div','ea-r-opening');
  const titleLine=el('div','ea-r-opening-label');
  titleLine.append(icon('boards'),el('strong','',[g.opening.eco,g.opening.name||t('Opening')].filter(Boolean).join(' · ')));
  if(g.book)titleLine.append(link('eaEndBook',t('End of opening book')+' · '+n(g.book),null,()=>seek(g.book),'subtle'));
  const fen=el('code','ea-r-fen');
  const copy=link('eaReplayCopy',t('Copy FEN'),null,async()=>{
   try{await navigator.clipboard.writeText(fen.textContent);notify(t('Copied to clipboard.'))}
   catch{const range=document.createRange();range.selectNodeContents(fen);const sel=window.getSelection();sel.removeAllRanges();sel.addRange(range);notify(t('Automatic clipboard access is unavailable. The text is selected; press Ctrl+C to copy.'))}
  },'subtle');
  titleLine.append(copy);opening.append(titleLine,fen);
  const logs=el('details','ea-r-logs'),pre=el('pre','log');pre.id='attemptLogs';
  pre.textContent=(attempt?.logs||[]).slice().reverse().map(x=>x.line).join('\n');
  logs.append(el('summary','',t('UCI diagnostics (recent 300 lines)')));
  if(attempt?.diagnostic_lines_omitted)logs.append(el('p','caption',t('{0} routine protocol lines omitted by choice',n(attempt.diagnostic_lines_omitted))));
  logs.append(pre);host.append(opening,logs);
  const footer=$('#modal .modal-foot'),hint=el('span','caption ea-replay-help',t('Use ← and → to step through the game. Home and End jump to the first and last positions.'));
  const save=link('eaExportAttempt',t('Export attempt PGN'),'export',async()=>{
   const url='/api/'+name+'?export=pgn&attempt='+encodeURIComponent(attempt.id);
   const saved=await savePgn(url,'game-'+(g.number+1)+'-attempt-'+attempt.seq+'.pgn');
   if(saved.path)notify(t('Saved ')+saved.path)
  });
  save.disabled=!attempt?.ended;footer.prepend(hint,save);
  const alive=()=>host.isConnected&&dialog.open&&request===generation;
  function resumeButton(){
   play.replaceChildren(icon(playing?'pause':'play'),el('span','',playing?t('Pause'):t('Play')));
   play.disabled=!moves.length;play.setAttribute('aria-pressed',String(!!playing))
  }
  function pause(){if(playing){clearTimeout(playing);playing=0}resumeButton()}
  let line=null,linePly=0,lineGeneration=0;
  function exitLine(){
   line=null;++lineGeneration;
   linePanel.replaceChildren();linePanel.hidden=true;
   for(const v of [list,row,plot])v.hidden=false;
   lineButton.disabled=false;
   host.classList.remove('ea-has-line')
  }
  function showStep(index){
   if(!line)return;
   linePly=Math.max(0,Math.min(line.steps.length,index));
   const item=line.steps[linePly-1];
   linePanel.querySelector('.ea-pv-board').innerHTML=boardHtml(item?.fen||line.root,item?.uci||'',flip);
   const buttons=linePanel.querySelectorAll('[data-line-step]');
   for(const [i,b] of buttons.entries()){
    b.classList.toggle('primary',i===linePly);
    b.setAttribute('aria-pressed',String(i===linePly));
    b.tabIndex=i===linePly?0:-1;
   }
   if(buttons[linePly]){
    const selected=buttons[linePly],parent=selected.parentElement;
    const box=selected.getBoundingClientRect(),view=parent.getBoundingClientRect();
    if(box.top<view.top||box.bottom>view.bottom)parent.scrollTop+=box.top-view.top-view.height*.4;
    if(parent.contains(document.activeElement))selected.focus({preventScroll:true})
   }
   linePanel.querySelector('.ea-pv-counter').textContent=n(linePly)+' / '+n(line.steps.length);
   linePanel.querySelector('#eaPVBack').disabled=!linePly;
   linePanel.querySelector('#eaPVNext').disabled=linePly===line.steps.length;
  }
  async function openLine(){
   const move=moves[ply-1];
   if(!attempt||!move?.ply||!move.info?.pv)return;
   pause();const seq=++lineGeneration;
   lineButton.disabled=true;
   try{
    const data=await api(name+'?attempt='+encodeURIComponent(attempt.id)+'&variation='+move.ply);
    if(!alive()||seq!==lineGeneration)return;
    if(!data.steps.length){notify(t('No legal line could be reconstructed from this engine message.'),true);return}
    line=data;linePanel.hidden=false;host.classList.add('ea-has-line');
    for(const v of [list,row,plot])v.hidden=true;
    const title=el('div','ea-pv-heading');
    title.append(icon('analysis'),el('strong','',t('Reported line')+' · '+labels[ply-1].label+' '+move.san));
    const leave=link('eaLeaveLine',t('Back to game'),null,()=>{exitLine();lineButton.focus({preventScroll:true})});
    title.append(leave);
    const hint=el('p','',t('Analysis from before the selected move. The game board stays on the played position.'));
    if(!data.matches)hint.textContent+=' '+t('The engine played a different first move.');
    if(data.incomplete)hint.textContent+=' '+t('Only the legal prefix is shown.');
    const frame=el('div','ea-pv-frame'),mini=el('div','ea-pv-board'),sequence=el('div','ea-pv-sequence');
    const navigation=el('div','ea-pv-tools');
    const rewind=link('eaPVBack','‹',null,()=>showStep(linePly-1));
    const forward=link('eaPVNext','›',null,()=>showStep(linePly+1));
    rewind.setAttribute('aria-label',t('Previous move'));forward.setAttribute('aria-label',t('Next move'));
    navigation.append(rewind,el('span','ea-pv-counter'),forward);
    const chips=el('div','ea-pv-chips');
    for(const [i,v] of [null,...data.steps].entries()){
     const b=button(i===0?t('Start'):v.label+' '+v.san);b.dataset.lineStep=String(i);
     b.onclick=()=>showStep(i);chips.append(b)
    }
    sequence.append(chips,navigation);frame.append(mini,sequence);
    linePanel.replaceChildren(title,hint,frame);showStep(1);leave.focus({preventScroll:true})
   }finally{if(seq===lineGeneration)lineButton.disabled=false}
  }
  function seek(to){pause();exitLine();ply=Math.max(0,Math.min(moves.length,to));paint()}
  function step(){
   if(!alive()||ply>=moves.length||document.hidden){pause();return}
   playing=setTimeout(()=>{
    if(!alive()||document.hidden){pause();return}
    ply++;paint();step()
   },Math.round(1000/Number(speed.value)));
   resumeButton()
  }
  play.onclick=()=>{if(playing){pause();return}exitLine();if(ply===moves.length){ply=0;paint()}step()};
  slider.oninput=()=>seek(Number(slider.value));
  function paint(){
   const chosen=moves[ply-1],label=labels[ply-1];
   host.classList.toggle('ea-at-end',ply===moves.length);
   const position=chosen?.fen||g.root;
   board.innerHTML=boardHtml(position,chosen?.uci||'',flip);
   fen.textContent=position;slider.value=String(ply);plyText.textContent=n(ply)+' / '+n(moves.length);
   slider.setAttribute('aria-valuetext',chosen?label.label+' '+chosen.san:t('Starting position'));
   back.disabled=first.disabled=!ply;next.disabled=last.disabled=ply===moves.length;
   const failed=ply===moves.length&&attempt?.clock_audit&&!attempt.clock_audit.legacy;
   const stamp=failed?attempt.clocks:chosen?.clocks;
   const data={};
   for(const side of ['white','black'])if(stamp?.[side])data[side]={control:g.controls[side],...stamp[side]};
   for(const e of clocks.children){
    const side=e.dataset.clockSide;paintClock(e,{clocks:data},side);
    if(!data[side])e.querySelector('.clock-caption').textContent=ply<=g.book?t('Opening'):t('Unavailable');
    e.title=(side==='white'?g.white_name:g.black_name)+' · '+e.title
   }
   const info=chosen?.info;
   lineButton.hidden=!info?.pv||!chosen?.ply;
   if(line)showStep(linePly);
   metrics[0].textContent=chosen?label.label+' '+chosen.san:t('Start');
   metrics[1].textContent=score(info);metrics[2].textContent=n(info?.depth);
   metrics[3].textContent=time(chosen?.elapsed);metrics[4].textContent=n(info?.nps);
   rebuild();
   if(active){active.classList.remove('primary');active.setAttribute('aria-pressed','false');active.tabIndex=-1}
   active=list.querySelector('button[data-ply="'+ply+'"]');
   if(active){
    active.classList.add('primary');active.setAttribute('aria-pressed','true');active.tabIndex=0;
    cancelAnimationFrame(frame);
    frame=requestAnimationFrame(()=>{
     if(!active||!alive())return;
     const box=active.getBoundingClientRect(),clip=list.getBoundingClientRect();
     if(box.top<clip.top+4||box.bottom>clip.bottom-4)list.scrollTop+=box.top-clip.top-clip.height*.46;
    })
   }else list.scrollTop=0;
   needle(ply)
  }
  function graph(){needle=chart(plot,moves,labels,select,seek);needle(ply)}
  function keys(e){
   if(!alive()||e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input,textarea,select,[contenteditable=true]'))return;
   if(line){
    if(e.key==='Escape'){e.preventDefault();exitLine();lineButton.focus({preventScroll:true});return}
    const to={Home:0,End:line.steps.length,ArrowLeft:linePly-1,ArrowRight:linePly+1}[e.key];
    if(to!=null){e.preventDefault();showStep(to)}
    return
   }
   const pos={Home:0,End:moves.length,ArrowLeft:ply-1,ArrowRight:ply+1}[e.key];
   if(pos!=null){
    e.preventDefault();const focused=list.contains(document.activeElement);
    seek(pos);if(focused)(active||slider).focus({preventScroll:true});
   }
  }
  const hidden=()=>{if(document.hidden)pause()};
  const observer=new MutationObserver(()=>{if(!host.isConnected)release()});
  function release(){
   observer.disconnect();cancelAnimationFrame(frame);if(playing)clearTimeout(playing);
   dialog.removeEventListener('keydown',keys);dialog.removeEventListener('close',release);
   document.removeEventListener('visibilitychange',hidden);
   if(dispose===release)dispose=()=>{};
  }
  dispose=release;dialog.addEventListener('keydown',keys);dialog.addEventListener('close',release);
  document.addEventListener('visibilitychange',hidden);
  observer.observe($('#modalContent'),{childList:true});
  picker.onchange=safely(async()=>{
   pause();
   const row=g.attempts[Number(picker.value)];
   if(row)await show(id,row.id);
  });
  select.onchange=graph;
  ArenaFinder.replay(g);resumeButton();paint();graph();
 }
 return {show};
})();
