'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {timeControl:tc}=require('../ui/format.js');
test('time controls retain the actual budget and repeated stage',()=>{
 assert.equal(tc({kind:'fischer',seconds:180,increment:2}),'3m + 2s');
 assert.equal(tc({kind:'fischer',seconds:1,increment:.001}),'1s + 0.001s');
 assert.equal(tc({kind:'fischer',seconds:60.125,increment:0}),'1:00.125 + 0s');
 assert.equal(tc({kind:'staged',stages:[{moves:40,seconds:491}],repeat:true}),'40 / 8:11 · repeat');
 assert.equal(tc({kind:'staged',stages:[{moves:40,seconds:900,increment:.5},{moves:0,seconds:300}]}),'40 / 15m + 0.5s → 5m');
 assert.match(tc({kind:'bronstein',seconds:30,delay:2}),/Bronstein/);
 assert.notEqual(tc({kind:'delay',seconds:30,delay:2}),tc({kind:'bronstein',seconds:30,delay:2}));
 assert.match(tc({kind:'movetime',seconds:.05}),/0.05s/);
 assert.equal(tc({kind:'depth',depth:8}),'Depth 8');
});
