'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ArenaFormat=require('../ui/format.js'),ArenaI18n=require('../ui/i18n.js');
const source=name=>fs.readFileSync(path.join(__dirname,'..','ui',name+'.js'),'utf-8');
const line=(name,prefix)=>source(name).split(/\r?\n/).find(row=>row.startsWith(prefix));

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
