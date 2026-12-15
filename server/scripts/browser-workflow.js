const {chromium}=require('playwright-core');
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');

module.exports=async function browserWorkflow(base,email,password,created){
  const browser=await chromium.launch({executablePath:process.env.CHROME_BIN||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,chromiumSandbox:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:900},reducedMotion:'reduce'});
    page.setDefaultTimeout(9000);
    const errors=[];
    page.on('pageerror',error=>{errors.push(error.message);console.log('UI error',error.message);});
    await page.route('**/*',r=>r.request().url().startsWith(base+'/')?r.continue():r.abort());
    const widths=[375,768,1024,1440];
    const overflow=[];
    async function sizes(name){
      for(const width of widths){
        await page.setViewportSize({width,height:900});
        await page.waitForTimeout(220);
        const result=await page.evaluate(()=>{
          const wide=[...document.querySelectorAll('main,main>*,.auth-card,.auth-main,#gb-top,canvas')].filter(e=>e.offsetWidth>0&&e.getBoundingClientRect().right>innerWidth+2&&!e.closest('.eval-table-wrap')).map(e=>e.id||e.className);
          return {page:document.documentElement.scrollWidth,wide};
        });
        if(result.page>width+1||result.wide.length)overflow.push([name,width,result]);
        if(process.env.GB_SCREENSHOTS){
          fs.mkdirSync(process.env.GB_SCREENSHOTS,{recursive:true});
          await page.screenshot({path:path.join(process.env.GB_SCREENSHOTS,name+'-'+width+'.png')});
        }
      }
      console.log('Browser checked',name);
    }
    async function login(){
      await page.goto(base+'/login.html');
      await page.fill('#email',email);
      await page.fill('#password',password);
      await page.press('#password','Enter');
      await page.waitForURL('**/dashboard.html');
      await page.waitForSelector('#gb-menu');
    }
    for(const name of ['register','forgot-password','reset-password','login','404']){
      await page.goto(base+'/'+name+'.html');
      await sizes(name);
    }
    await login();
    await page.setViewportSize({width:375,height:900});
    await page.locator('#gb-menu').press('Enter');
    await page.waitForSelector('#gb-side');
    await page.keyboard.press('Escape');
    await page.waitForSelector('#gb-side',{state:'hidden'});
    await sizes('dashboard');
    await page.click('#gb-settings');
    await page.keyboard.press('Escape');
    const uploadStart=Date.now();
    const upload=page.waitForResponse(r=>r.url().endsWith('/api/datasets/upload')&&r.request().method()==='POST');
    await page.setInputFiles('#dataset-file-input',{name:'browser.csv',mimeType:'text/csv',buffer:Buffer.from('area,amount\nNorth,20\nSouth,5\n')});
    const data=await (await upload).json();
    assert.ok(data.success,data.message);
    console.log('Browser upload ms',Date.now()-uploadStart);
    created.browserUpload=data.dataset.storage_path;
    for(const [name,selector,result] of [
      ['preprocessing','.btn-view-report','#results-completed-state'],
      ['forecasting','.btn-reopen-job','#forecast-completed-container'],
      ['evaluation','[data-open="'+created.evaluation+'"]','#results'],
      ['xai','[data-open="'+created.xai+'"]','#results'],
      ['bi','[data-open="'+created.biNoDate+'"]','#results']]){
      await page.goto(base+'/agents/'+name+'.html');
      await page.locator(selector).first().click();
      await page.waitForSelector(result);
      if(name==='forecasting') assert.equal(await page.locator('#group-evidence summary').count(),2);
      if(name==='evaluation') assert.match(await page.textContent('#decision-details'),/North/);
      if(name==='xai') assert.match(await page.textContent('#references'),/South/);
      if(name==='bi') assert.ok((await page.locator('#kpi-cards strong').count())>0);
      await sizes(name);
    }
    await page.goto(base+'/agents/xai.html?forecastRunId='+created.forecast);
    await page.waitForSelector('#evaluation-select option[value="'+created.evaluation+'"]',{state:'attached'});
    await page.selectOption('#evaluation-select',created.evaluation);
    const start=page.waitForResponse(r=>r.url().endsWith('/api/agents/xai/run')&&r.request().method()==='POST');
    await page.click('#run-button');
    const run=await (await start).json();
    assert.ok(run.success,run.message);
    created.browserXai=run.jobId;
    await page.waitForSelector('#results',{timeout:60000});
    await page.locator('.gb-index a').last().press('Enter');
    await page.waitForFunction(()=>location.hash.startsWith('#gb-section-'));
    await page.goto(base+'/agents/bi.html');
    await page.click('[data-open="'+created.biNoDate+'"]');
    await page.waitForSelector('#results');
    const tab=label=>page.locator(label==='Apply'?'#explore-form':'#bi-tabs').getByRole('button',{name:label,exact:true}).click();
    await tab('Explore');
    await page.selectOption('#measure','measure');
    await page.selectOption('#dim','region');
    await page.selectOption('#filter-field','region');
    await page.fill('#matches','A');
    await page.fill('#assumptions','10,-10');
    const chartStart=Date.now();
    await tab('Apply');
    await page.waitForSelector('#query-result table');
    assert.match(await page.innerText('#query-result'),/8\.8/);
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true)))));
    console.log('Query to second frame ms',Date.now()-chartStart);
    await page.locator('#query-result').scrollIntoViewIfNeeded();
    await sizes('selection');
    for(const id of ['xlsx','pdf']){
      const exportStart=Date.now();
      const event=page.waitForEvent('download');
      await page.click('#save-'+id);
      const file=await event;
      const bytes=fs.readFileSync(await file.path());
      console.log(id,'download ms',Date.now()-exportStart);
      assert.equal(bytes.subarray(0,2).toString(),id==='xlsx'?'PK':'%P');
    }
    await tab('Ask');
    for(const q of ['Total measure','Now group by region']){
      await page.fill('#question-input',q);
      await page.press('#question-input','Enter');
      await page.waitForFunction(()=>document.getElementById('question-input').value==='');
    }
    assert.match(await page.innerText('#conversation'),/13\.0000/);
    await sizes('chat');
    await tab('Scenarios');
    await page.click('#scenario-button');
    await page.waitForSelector('#scenario-result pre');
    assert.match(await page.innerText('#scenario-result'),/14\.3/);
    await sizes('scenario');
    await tab('Decisions');
    await sizes('decisions');
    await page.click('#gb-logout');
    await page.waitForURL('**/login.html');
    await login();
    await page.goto(base+'/agents/bi.html');
    await page.waitForSelector('[data-open="'+created.biNoDate+'"]');
    console.log('Responsive exceptions',JSON.stringify(overflow));
    assert.deepEqual(errors,[]);
    assert.deepEqual(overflow,[]);
  }finally{await browser.close();}
};
