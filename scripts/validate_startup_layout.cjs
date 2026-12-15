'use strict';
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
const {chromium}=require('playwright');
const file=path.resolve(process.argv[2]),phase=Number(process.argv[3]);
assert(path.dirname(file).startsWith(path.resolve('test-output')+path.sep+'layout-check-'));
const {port,token}=JSON.parse(fs.readFileSync(file,'utf8'));
const named='My desk <♟> & "games"';
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage({viewport:phase===1?{width:5120,height:1400}:{width:1280,height:860}});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.setDefaultTimeout(8000);
  const dialog=async()=>{
   await page.locator('button').filter({hasText:/^Display & layout$/}).first().click();
   await page.locator('#layoutName').waitFor();
   await page.locator('.dialog-index button').filter({hasText:'Saved layouts'}).first().click();
   assert(await page.locator('.layout-library').evaluate(el=>el.scrollWidth<=el.clientWidth+2));
  };
  const clickTab=async tab=>{
   await page.locator('[data-desk-tab="'+tab+'"]').click();
   await page.waitForFunction(v=>ArenaDesk.tab()===v,tab);
   await page.waitForTimeout(400);
   await page.evaluate(()=>preferenceSave);
  };
  const close=()=>page.locator('.modal-head [data-close]').click();
  const notice=async text=>page.waitForFunction(s=>document.querySelector('#layoutNotice')?.textContent===s,text);
  try{
   await page.goto('http://127.0.0.1:'+port+'/?token='+encodeURIComponent(token));
   await page.waitForFunction(()=>window.ArenaDesk&&displayPrefs.layouts?.Older&&state.snapshot);
   const status=await page.evaluate(()=>({tab:ArenaDesk.tab(),stats:searchStatSettings(),cols:displayPrefs.panels.live.cardColumns}));
   if(phase===0){
    assert.equal(status.tab,'games');await clickTab('standings');await dialog();
    await page.fill('#layoutName',named);await page.check('#pinOnSave');await page.check('#startupMaximized');
    await page.click('#saveLayout');await notice('Layout saved.');
    assert.equal(await page.inputValue('#startupLayout'),named);
    await page.locator('.layout-library').screenshot({path:'test-output/layout-panel.png'});
    await close();
    await page.evaluate(async()=>{displayPrefs.panels.live.cardColumns=6;displayPrefs.searchStats={scale:95,columns:1};await persistDisplay()});
    await clickTab('moves');
   }else if(phase===1){
    assert.deepEqual(status,{tab:'standings',stats:{scale:120,columns:3},cols:3});
    await dialog();await page.selectOption('#layoutChoice','Older');await page.click('#loadLayout');
    await page.waitForFunction(()=>ArenaDesk.tab()==='studio');
    await dialog();await page.selectOption('#layoutChoice',named);await page.click('#loadLayout');
    await page.waitForFunction(()=>ArenaDesk.tab()==='standings');
    await dialog();await page.selectOption('#startupLayout','');await notice('Startup choice saved.');
    await close();await clickTab('games');
   }else{
    assert.equal(status.tab,'games');await dialog();
    assert.equal(await page.inputValue('#startupLayout'),'');
    await page.selectOption('#startupLayout',named);await notice('Startup choice saved.');
    await page.selectOption('#layoutChoice',named);
    page.once('dialog',d=>d.accept());await page.click('#deleteLayout');await notice('Layout deleted.');
    assert.equal(await page.inputValue('#startupLayout'),'');
   }
   assert.deepEqual(errors,[]);console.log('UI launch',phase+1,'passed');
  }catch(e){
   console.error('phase',phase,errors.slice(0,3),String(e.message).replaceAll(token,'[redacted]').slice(0,420));
   process.exitCode=1;
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(String(e.message).replaceAll(token,'[redacted]').slice(0,340));process.exitCode=1});
