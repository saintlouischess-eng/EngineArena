const test=require('node:test');
const assert=require('node:assert/strict');
const f=require('../ui/format.js');
test('official result bar reports shares, including empty and very large fields',()=>{
 assert.equal(f.resultPercent(0,0),'—');
 assert.equal(f.resultPercent(0,8),'0.0%');
 assert.equal(f.resultPercent(8,8),'100.0%');
 assert.equal(f.resultPercent(1,3),'33.3%');
 assert.equal(f.resultPercent(1,1000000),'<0.1%');
 assert.equal(f.resultPercent(999999,1000000),'>99.9%');
 assert.equal(f.resultPercent(1999,2000),'>99.9%');
 assert.equal(f.resultPercent(1,2000),'0.1%');
 assert.deepEqual([56786,57322,41106].map(n=>f.resultPercent(n,155214)),['36.6%','36.9%','26.5%']);
 for(const count of [null,-1,4.5,9])assert.equal(f.resultPercent(count,8),'—');
});
test('unbounded and unavailable estimates are distinct',()=>{
 assert.equal(f.number('+infinity'),'+∞');assert.equal(f.number('-infinity'),'−∞');
 assert.equal(f.number(null),'—');assert.equal(f.number(-.0001),'0.0');
 assert.equal(f.percent(null),'—');assert.equal(f.percent(1e-12),'<0.1%');
 assert.equal(f.percent(99.99999),'>99.9%');assert.equal(f.percent(100),'100.0%');
 assert.equal(f.bytes(524288),'512.00 KiB');assert.equal(f.bytes(2**30),'1.00 GiB');
 assert.equal(f.bytes(null),'—');
});
test('incomplete and degenerate paired estimates explain missing uncertainty',()=>{
 assert.match(f.uncertainty({pairs:0,games:1}),/completed opening pair/);
 assert.match(f.uncertainty({pairs:20,games:40,ci:null}),/Conservative/);
 assert.match(f.uncertainty({pairs:20,games:40,ci:null},'conservative'),/20 completed opening pairs/);
});
test('estimated LOS bounds never display false certainty while exact scores stay exact',()=>{
 assert.equal(f.los(0),'<0.1%');assert.equal(f.los(100),'>99.9%');
 assert.equal(f.los(99.96),'>99.9%');assert.equal(f.los(.001),'<0.1%');
 assert.equal(f.los(50),'50.0%');assert.equal(f.los(null),'—');
 assert.equal(f.percent(0),'0.0%');assert.equal(f.percent(100),'100.0%');
});
test('legacy search-thread aliases match resource precedence',()=>{
 for(const key of ['Threads','Number of Threads','MaxThreads','Max CPUs'])assert.equal(f.resourceOption({[key]:4},'threads'),key);
 assert.equal(f.resourceOption({'CPU Usage':100},'threads'),undefined);
 assert.equal(f.resourceOption({'Max CPUs':4,Threads:2},'threads'),'Threads');
});

test('rating interval presentation preserves asymmetric and unbounded evidence',()=>{
 assert.equal(f.interval([2980.25,3020.25],3000.25,'bounds',2),'2,980.25 – 3,020.25');
 assert.equal(f.interval([2980.25,3020.25],3000.25,'error',0),'±20');
 assert.equal(f.interval([2982.125,3024.375],3000,'error',2),'−17.88 / +24.38');
 assert.equal(f.interval([2982.125,3024.375],3000,'error',1),'−17.9 / +24.4');
 assert.equal(f.interval([3000,3000],3000,'error',0),'±0');
 assert.equal(f.interval(['-infinity',3012],3000,'error',0),'−∞ – 3,012');
 assert.equal(f.interval([2900,'+infinity'],'+infinity','error',1),'2,900.0 – +∞');
 assert.equal(f.interval(null,3000,'error',1),'—');
 assert.equal(f.interval([null,3010],3000,'error',1),'—');
 assert.deepEqual(f.ratingDisplay({ratingDigits:0,ciDigits:2,ciMode:'error'}),{ratingDigits:0,ciDigits:2,ciMode:'error'});
 assert.deepEqual(f.ratingDisplay({ratingDigits:9,ciDigits:-1,ciMode:'bad'}),{ratingDigits:1,ciDigits:1,ciMode:'bounds'});
 assert.deepEqual(f.ratingDisplay(),{ratingDigits:1,ciDigits:1,ciMode:'bounds'});
});
