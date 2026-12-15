'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ArenaFormat=require('../ui/format.js'),ArenaI18n=require('../ui/i18n.js');
const source=name=>fs.readFileSync(path.join(__dirname,'..','ui',name+'.js'),'utf-8');
const line=(name,prefix)=>source(name).split(/\r?\n/).find(row=>row.startsWith(prefix));

test('an off-tab or minimized Elo graph makes no history requests and resumes when visible',async()=>{
 const src=source('graphs');
 const code=src.slice(src.indexOf('async function refreshGraphs('),src.indexOf('function exportGraph('))+'\nrefreshGraphs';
 const plot={clientWidth:500,clientHeight:300,querySelector:()=>null},status={};
 const panel={_tournament:'test',hidden:false,querySelector:key=>key==='.graph-plot'?plot:status};
 const cfg={id:'chart',kind:'elo',slot:17};
 const requests=[],painted=[];
 let wanted=false;
 const ctx={document:{hidden:false,body:{classList:{contains:()=>false}}},
  graphBusy:false,state:{view:'overview',tid:'test'},panels:{chart:panel},
  displayPrefs:{graphs:[cfg],fontSize:14},graphTypes:{elo:['','','tournament']},
  ArenaDesk:{wantsPanel:id=>wanted&&id==='chart'},graphData:new Map(),
  api:async url=>{requests.push(url);return {}},
  chartSeries:()=>{painted.push(true);return {series:[],note:'Elo'}},graphSvg:()=>'',ArenaI18n};
 const refresh=vm.runInNewContext(code,ctx);
 await refresh();assert.equal(requests.length,0);
 wanted=true;ctx.document.hidden=true;
 await refresh();assert.equal(requests.length,0);
 ctx.document.hidden=false;
 await refresh();assert.deepEqual(requests,['tournaments/test/series?slot=17']);assert.equal(painted.length,1);
 assert.equal(status.textContent,'Elo');assert.match(plot.innerHTML,/graph-legend/);
 ctx.api=async url=>{requests.push(url);wanted=false;return {}};
 await refresh();assert.equal(requests.length,2);assert.equal(painted.length,1);
 wanted=true;ctx.api=async url=>{requests.push(url);return {}};
 await refresh();assert.equal(requests.length,3);assert.equal(painted.length,2);
});

test('UCI button activation is different from an absent option, even for null',()=>{
 const code=line('app','function optionsHtml(');
 const profile={advertised:{'Clear Hash':{type:'button',name:'Clear Hash'}},options:{}};
 const html=()=>vm.runInNewContext(code+'\noptionsHtml(profile)',{profile,ArenaI18n,ArenaFormat,esc:x=>String(x)});
 assert.doesNotMatch(html(),/type="checkbox"[^>]*checked/);
 profile.options['clear hash']=null;
 assert.match(html(),/type="checkbox"[^>]*checked/);
 delete profile.options['clear hash'];
 assert.doesNotMatch(html(),/type="checkbox"[^>]*checked/);
});

test('editing a custom pairing also refreshes capacity and draft listeners',()=>{
 const nodes={'#customA':{value:'1'},'#customB':{value:'2'},'#customCount':{value:'3'}};
 const events=[];nodes['#customPairs']={value:'',dispatchEvent:e=>events.push([e.type,e.bubbles])};
 const code=source('custom-matchups').split(" $('#customAdd').onclick=()=>{")[1].split('\n };')[0];
 const run=()=>vm.runInNewContext('(()=>{'+code+'\n})()',{$:id=>nodes[id],Event});
 run();run();assert.equal(nodes['#customPairs'].value,'1 2 3\n1 2 3');
 assert.deepEqual(events,[['input',true],['input',true]]);
});

test('pair switch and saved shuffle seed restore without forcing a different schedule',()=>{
 const code=source('opening-presets').split(" $('#tpaired').addEventListener('change',()=>{")[1].split('\n });')[0];
 const choose=(preset,paired)=>{
  const nodes={'#openingPreset':{value:preset},'#tpaired':{checked:paired}};
  vm.runInNewContext('(()=>{'+code+'\n})()',{$:id=>nodes[id]});
  assert.equal(nodes['#tpaired'].checked,paired);
  return nodes['#openingPreset'].value;
 };
 assert.equal(choose('pair',false),'game');assert.equal(choose('game',true),'pair');
 for(const mode of ['fixed','round','cycle','legacy'])assert.equal(choose(mode,false),mode);
 const calls=[];
 const restore=line('setup-workflow',"   for(const id of ['topeningSource'");
 vm.runInNewContext(restore,{document:{getElementById:id=>({dispatchEvent:()=>calls.push(id)})},Event});
 assert.ok(calls.includes('tScheduleOrder')&&calls.includes('tpaired'));
 assert.ok(!calls.includes('openingPreset'));
});
