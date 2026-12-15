'use strict';
// Named layouts contain display settings only. Never restore tournament selection,
// hardware, rating options, export destinations or the layout library itself.
const ArenaLayouts=(()=>{
 const keys=('workspaceMode deskTab compactNav dashboardAllColumns panels split graphs boardCount fitLiveBoards '+
  'searchStats searchHistoryFocus searchSide moveDetails moveFont textSizes fontSize '+
  'theme themeSystem accent pieceSet boardMaterials light dark evaluation showDrawRule pvArrow pvArrowDelay '+
  'focus3d board3dControls camera3d scene3d pieces3d knights3d crownMarks3d').split(' ');
 const object=v=>!!v&&typeof v==='object'&&!Array.isArray(v);
 const valid=item=>object(item)&&object(item.panels)&&Object.values(item.panels).every(object)&&
  (item.graphs===undefined||(Array.isArray(item.graphs)&&item.graphs.every(object)));
 const tabs=['standings','games','live','search','moves','studio'];
 function snapshot(prefs,tab){
  const result={layoutVersion:2};
  for(const k of keys)if(Object.hasOwn(prefs,k))result[k]=structuredClone(prefs[k]);
  result.panels??={};
  result.deskTab=tabs.includes(tab)?tab:'standings';
  result.workspaceMode=result.deskTab==='studio'?'studio':'desk';
  return result;
 }
 function restore(prefs,name){
  const layouts=prefs.layouts;
  if(!name||typeof name!=='string'||!object(layouts)||!Object.hasOwn(layouts,name)||!valid(layouts[name]))return prefs;
  const item=layouts[name],next={...prefs};
  for(const key of keys){
   if(Object.hasOwn(item,key))next[key]=structuredClone(item[key]);
   else if(item.layoutVersion===2)delete next[key];
  }
  // Pre-2.0.1 snapshots were manual panel arrangements without a tab.
  next.deskTab=tabs.includes(item.deskTab)?item.deskTab:'studio';
  next.workspaceMode=next.deskTab==='studio'?'studio':'desk';
  return next;
 }
 function start(prefs){
  const layouts=object(prefs.layouts)?prefs.layouts:{};
  const state={...prefs,layouts,panels:object(prefs.panels)?prefs.panels:{}};
  const name=state.startupLayout;
  if(name&&(!Object.hasOwn(layouts,name)||!valid(layouts[name])))state.startupLayout='';
  return restore(state,state.startupLayout);
 }
 return {snapshot,restore,start,valid};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=ArenaLayouts;
