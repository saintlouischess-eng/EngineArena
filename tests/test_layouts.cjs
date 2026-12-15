'use strict';
const assert=require('node:assert/strict'),L=require('../ui/layouts.js');
for(const tab of ['standings','games','live','search','moves','studio']){
 const prefs={panels:{live:{cardColumns:2},search:{bounds:{left:8,top:150},floating:tab==='studio'}},
  textSizes:{standings:18},searchStats:{scale:105,columns:4},fitLiveBoards:false,
  graphs:[{id:'graph-1',type:'evaluation'}],split:58,moveFont:20,
  layouts:{},hardware:{interval:30},autoPgn:true,language:'en',startupLayout:'Wide'};
 const item=L.snapshot(prefs,tab);prefs.layouts.Wide=item;
 for(const k of ['layouts','startupLayout','autoPgn','hardware','language'])assert(!Object.hasOwn(item,k));
 prefs.panels.live.cardColumns=7;prefs.searchStats.columns=1;prefs.graphs.length=0;
 prefs.deskTab='games';prefs.hardware.interval=10;prefs.compactNav=true;
 const a=L.start(prefs);
 assert.equal(a.deskTab,tab);assert.equal(a.workspaceMode,tab==='studio'?'studio':'desk');
 assert.equal(a.panels.live.cardColumns,2);assert.equal(a.graphs.length,1);assert.equal(a.searchStats.columns,4);
 assert.equal(a.hardware.interval,10);assert.equal(a.compactNav,undefined);
 a.panels.search.bounds.left=99;assert.equal(item.panels.search.bounds.left,8);
 assert.equal(L.start({...prefs,startupLayout:''}).panels.live.cardColumns,7);
}
const older={deskTab:'live',panels:{},layouts:{Legacy:{panels:{focus:{height:680}},hardware:{enabled:true},startupLayout:'bad'},broken:null}};
assert.equal(L.restore(older,'Legacy').deskTab,'studio');assert.equal(L.restore(older,'Legacy').hardware,undefined);
for(const n of ['missing','broken','constructor',null])assert.equal(L.start({...older,startupLayout:n}).deskTab,'live');
const weird=JSON.parse('{"layouts":{"__proto__":{"panels":{},"deskTab":"moves"}},"startupLayout":"__proto__"}');
assert.equal(L.start(weird).deskTab,'moves');assert.equal({}.deskTab,undefined);
assert.equal(L.start({layouts:{Broken:{panels:{},graphs:[null]}},startupLayout:'Broken'}).startupLayout,'');
console.log('All six tabs, legacy, isolation, missing layouts and unusual names passed.');
