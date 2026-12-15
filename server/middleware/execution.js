// Work is local to this gateway process. Only the owning user can inspect or cancel it.
const {AsyncLocalStorage}=require('node:async_hooks');
const {createHash,randomUUID}=require('node:crypto');
const fs=require('node:fs');
const path=require('node:path');
const {authenticateToken}=require('./auth');
const context=new AsyncLocalStorage();
const pending=new Map();
const root=path.resolve(__dirname,'../..');

function close(task) {
  clearTimeout(task.timer);
  pending.delete(task.id);
}
function stop(task,reason) {
  if(task.directory){
    fs.mkdirSync(task.directory,{recursive:true});
    fs.writeFileSync(path.join(task.directory,'.cancelled'),reason);
  }
  task.controller.abort(new Error(reason));
  close(task);
}
function stage(task){
  if(task.directory){
    try {
      const progress=JSON.parse(fs.readFileSync(path.join(task.directory,'progress.json'),'utf8'));
      if(progress.stage)return [progress.stage,progress.model].filter(Boolean).join(' / ');
    }catch { /* A progress file is optional. */ }
  }
  return task.stage;
}
function manage(req,res,next){
  const user=req.user.id;
  const key=createHash('sha256').update(JSON.stringify([user,req.path,req.body])).digest('hex');
  const own=[...pending.values()].filter(t=>t.user===user);
  if(own.some(t=>t.key===key))return res.status(409).json({success:false,message:'An identical request is already running.'});
  if(own.length>=4||pending.size>=32)return res.status(429).json({success:false,message:'Execution limit reached. Retry after an active task finishes.'});
  const task={id:randomUUID(),user,key,start:Date.now(),stage:'Validating',name:req.path.split('/')[3],
    controller:new AbortController()};
  task.timer=setTimeout(()=>stop(task,'Execution timed out. Reduce the workload and retry.'),610000);
  task.timer.unref();
  pending.set(task.id,task);
  res.once('finish',()=>{if(res.statusCode!==202)close(task);});
  context.run(task,next);
}
async function agentFetch(url,init){
  const task=context.getStore();
  if(!task)return fetch(url,init);
  task.stage=new URL(url).pathname.slice(1);
  const destination=JSON.parse(init.body||'{}').output_dir;
  if(destination && path.resolve(destination).startsWith(root+path.sep))task.directory=path.resolve(destination);
  const signal=AbortSignal.any([task.controller.signal,init.signal||AbortSignal.timeout(600000)]);
  try{
    const response=await fetch(url,{...init,signal});
    signal.throwIfAborted();
    return response;
  }finally{ close(task); }
}
function install(app){
  app.post(/^\/api\/agents\/(?:preprocessing|forecasting|evaluation|xai|bi)\/(?:run|profile|precheck|jobs\/[\w-]+\/(?:question|explore|export|column|relationship|simulate|optimize))$/,authenticateToken,manage);
  app.get('/api/executions',authenticateToken,(req,res)=>{
    const tasks=[...pending.values()].filter(t=>t.user===req.user.id)
      .map(t=>({id:t.id,agent:t.name,stage:stage(t),elapsed:Math.floor((Date.now()-t.start)/1000)}));
    res.json({success:true,tasks});
  });
  app.post('/api/executions/:id/cancel',authenticateToken,(req,res)=>{
    const t=pending.get(req.params.id);
    if(!t||t.user!==req.user.id)return res.status(404).json({success:false,message:'Active request unavailable.'});
    stop(t,'Cancelled by user. Retry with a new run.');
    res.json({success:true});
  });
}
module.exports={install,agentFetch,manage};

