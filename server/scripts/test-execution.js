const {test}=require('node:test');
const assert=require('node:assert/strict');
const express=require('express');
const {generateAuthToken}=require('../middleware/auth');
const {install,agentFetch}=require('../middleware/execution');
test('duplicate submissions, ownership, cancellation and retry',async t=>{
 const app=express();
 app.use(express.json());
 install(app);
 const provider=express().post('/work',(_,res)=>setTimeout(()=>res.send('ok'),900));
 const backend=provider.listen(0,'127.0.0.1');
 app.post('/api/agents/bi/run',async(req,res)=>{
   try{
     const result=await agentFetch('http://127.0.0.1:'+backend.address().port+'/work',{method:'POST',body:'{}'});
     res.send(await result.text());
   }catch(err){res.status(409).send(err.message);}
 });
 const server=app.listen(0,'127.0.0.1');
 t.after(()=>{server.close();backend.close();});
 await new Promise(resolve=>server.once('listening',resolve));
 const url='http://127.0.0.1:'+server.address().port;
 const api=(path,id,method='GET')=>fetch(url+path,{headers:{Authorization:'Bearer '+generateAuthToken({id})},method});
 const run=()=>api('/api/agents/bi/run',1,'POST');
 const first=run();
 let tasks=[];
 for(let i=0;i<12&&!tasks.length;i++){
   await new Promise(resolve=>setTimeout(resolve,15));
   tasks=(await (await api('/api/executions',1)).json()).tasks;
 }
 assert.equal(tasks.length,1);
 assert.equal((await run()).status,409);
 assert.equal((await (await api('/api/executions',2)).json()).tasks.length,0);
 const cancel='/api/executions/'+tasks[0].id+'/cancel';
 assert.equal((await api(cancel,2,'POST')).status,404);
 assert.equal((await api(cancel,1,'POST')).status,200);
 assert.match(await (await first).text(),/Cancelled/);
 assert.equal((await run()).status,200);
});
