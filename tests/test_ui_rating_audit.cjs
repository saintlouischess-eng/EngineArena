const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require.resolve('../ui/rating-center.js'),'utf8');
const format=require('../ui/format.js');
function fixture(){
 const elements=new Map(),$=id=>{if(!elements.has(id))elements.set(id,{textContent:'',value:'',innerHTML:'',hidden:false,disabled:false,querySelector:()=>({}),after(){}});return elements.get(id)};
 const row={id:'test',name:'Engine',rating:3123.456,full_rating:3130.456,ci:[3103.333,3144.555],games:20,samples:10,configuration:{}};
 const desk={generation:0,offset:50,hardware:'',conditions:'',versions:'all',data:{items:[row]},category:'blitz',opponent_range:200};
 const context=vm.createContext({RatingDesk:desk,state:{view:'ratingCenter'},$,clearTimeout(){},rcT:x=>x,esc:x=>x,safely:f=>f,
  ArenaI18n:{locale:'en',t:x=>x,h:(s,...values)=>s.reduce((v,p,i)=>v+p+(values[i]??''),'')},rcLabels:{blitz:'Blitz'},
  stableHtml:(id,html)=>{$(id).innerHTML=html},tcText:()=>'',rcQuery:q=>new URLSearchParams(q),rcSchedule(){},renderRatingRows(){},
  ratingNumber:(n,scope)=>{assert.equal(scope,'center');return format.number(n,2)},
  ratingInterval:(ci,n,scope)=>{assert.equal(scope,'center');return format.interval(ci,n,{ciDigits:2,ciMode:'error'})},
  rcProfileDetails:()=>'',rcComputeDetails:()=>'',rcPicker:async()=>{},modal:(title,html)=>{$('#modal').innerHTML=html},
  api:async()=>({offset:0,total:2,category:'blitz',conditions:[],items:[row],pool:{automatic:true},elapsed_ms:1}),
 });
 return {context,desk,$,row};
}
test('rating refresh adopts the recovered page and correct navigation bounds',async()=>{
 const {context,desk,$}=fixture();
 vm.runInContext(source.slice(source.indexOf('async function refreshRatings(){'),source.indexOf('function renderRatingRows(')),context);
 await context.refreshRatings();
 assert.equal(desk.offset,0);assert.equal($('#rcPage').textContent,'1–2 / 2');
 assert.equal($('#rcPrev').disabled,true);assert.equal($('#rcNext').disabled,true);
});
test('switching pools clears pool-specific hardware and exact-condition filters',async()=>{
 const {context,desk,$}=fixture();let refresh=0;context.refreshRatings=async()=>{refresh++};
 desk.conditions='old-pool-condition';desk.hardware='old-hardware';$('#rcPool').value='new-pool';
 vm.runInContext(source.slice(source.indexOf("$('#rcPool').onchange="),source.indexOf("$('#rcCategory').onchange=")),context);
 await $('#rcPool').onchange();
 assert.equal(desk.pool,'new-pool');assert.equal(desk.conditions,'');assert.equal(desk.hardware,'');assert.equal(refresh,1);
});
test('engine details and rating history respect precision and asymmetric CI preferences',async()=>{
 const {context,$,row}=fixture();context.api=async()=>({offset:0,total:1,items:[{name:'Stage',games:20,rating:row}]});
 vm.runInContext(source.slice(source.indexOf('async function rcEntry(id){'),source.indexOf('// Entry points from tournament')),context);
 await context.rcEntry('test');
 assert.ok($('#modal').innerHTML.includes(format.number(row.rating,2)));assert.ok($('#modal').innerHTML.includes(format.number(row.full_rating,2)));
 assert.ok($('#rcHistory').innerHTML.includes(format.number(row.rating,2)));
 assert.ok($('#rcHistory').innerHTML.includes(format.interval(row.ci,row.rating,{ciDigits:2,ciMode:'error'})));
});
