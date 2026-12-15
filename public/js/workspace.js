/* Shared workspace, scoped to the current browser tab and authenticated account. */
document.addEventListener('DOMContentLoaded',async()=>{
  const $=id=>document.getElementById(id);
  const key=location.pathname.split('/').pop().replace('.html','');
  if (['evaluation','xai'].includes(key) && $('results')) {
    const index=document.createElement('nav');
    index.className='gb-index';
    index.setAttribute('aria-label','Report sections');
    for(const heading of document.querySelectorAll('#results > section:not([hidden]) h2')){
      heading.id ||= 'gb-section-'+index.childElementCount;
      heading.tabIndex=-1;
      const link=document.createElement('a');
      link.href='#'+heading.id;
      link.textContent=heading.textContent;
      index.append(link);
    }
    $('results').prepend(index);
  }
  const pages=[
    ['dashboard','Workspace','M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z'],
    ['preprocessing','Data preparation','M4 5h16v14H4zM4 10h16M4 15h16M10 5v14'],
    ['forecasting','Forecasting','M3 19l6-7 4 3 8-11M15 4h6v6'],
    ['evaluation','Evaluation','M12 3l8 3v6q0 6-8 10-8-4-8-10V6zM8 12l3 3 5-6'],
    ['xai','Explainability','M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15 15l6 6'],
    ['bi','Business intelligence','M3 21h18M6 17V9m6 8V3m6 14v-6']
  ];
  const main=document.querySelector('main');
  main.id='gb-main';
  document.body.classList.add('gb-app','gb-'+key);
  const sidebar=document.createElement('aside');
  sidebar.id='gb-side';
  sidebar.innerHTML='<a class="gb-logo" href="/dashboard.html"><b>◩</b> GlassBox <span>BI</span></a><small>WORKSPACE</small><nav aria-label="Studio navigation"></nav><small>ANALYSIS</small><a href="/agents/bi.html#ask">Ask your data</a><a href="/agents/bi.html#decisions">Decision centre</a><a href="/agents/bi.html#explore">Reports &amp; exports</a><div class="gb-bottom"><button id="gb-settings">Workspace settings</button><button id="gb-logout">Sign out</button></div>';
  pages.forEach(([id,label,path])=>{
    const a=document.createElement('a');
    a.href=id==='dashboard'?'/dashboard.html':'/agents/'+id+'.html';
    a.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24"><path d="'+path+'"/></svg>'+label;
    if(id===key)a.setAttribute('aria-current','page');
    sidebar.querySelector('nav').append(a);
  });
  const top=document.createElement('div');
  top.id='gb-top';
  top.innerHTML='<a href="#gb-main" class="gb-skip">Skip to content</a><button id="gb-menu" aria-label="Toggle workspace navigation" aria-controls="gb-side">☰</button><strong></strong><label>Workspace dataset<select id="gb-data" aria-label="Workspace dataset"><option value="">Choose an upload</option></select></label><span id="gb-user"></span>';
  top.querySelector('strong').textContent=pages.find(([id])=>id===key)?.[1]||'Workspace';
  const prefs=document.createElement('dialog');
  prefs.id='gb-prefs';
  prefs.innerHTML='<form method="dialog"><h2>Workspace settings</h2><label><input type="checkbox" id="gb-compact"> Compact tables</label><label><input type="checkbox" id="gb-motion"> Reduce motion</label><button class="btn btn-primary">Done</button></form>';
  const panel=document.createElement('details');
  panel.id='gb-trail';
  panel.innerHTML='<summary>Dataset activity</summary><div id="gb-runs"></div><p>Run status reflects saved jobs. Open a report to check compatibility and decision restrictions.</p>';
  main.prepend(panel);
  document.body.prepend(top,sidebar,prefs);
  if(key==='dashboard'){
    const intro=document.createElement('div');
    intro.className='gb-intro';
    intro.innerHTML='<div><small>DATA LIBRARY</small><h1>Your workspace</h1><p>Upload a table, review its quality or start a historical analysis.</p></div><a class="btn btn-primary" href="/agents/bi.html">Open BI Studio ↗</a>';
    main.prepend(intro);
    const upload=$('upload-dropzone');
    if(upload){upload.tabIndex=0;upload.setAttribute('role','button');upload.setAttribute('aria-label','Choose a data file');upload.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();$('dataset-file-input').click();}};}
  }
  const narrow=matchMedia('(max-width: 960px)');
  function toggle(show){
    document.body.classList.toggle('gb-visible',show);
    sidebar.inert=!show;
    $('gb-menu').setAttribute('aria-expanded',String(show));
  }
  narrow.onchange=()=>toggle(!narrow.matches);
  toggle(!narrow.matches);
  $('gb-menu').onclick=()=>{toggle(sidebar.inert);if(narrow.matches&&!sidebar.inert)sidebar.querySelector('a').focus();};
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&narrow.matches&&!sidebar.inert&&!prefs.open){toggle(false);$('gb-menu').focus();}});
  main.addEventListener('click',()=>{if(narrow.matches)toggle(false);});
  $('gb-settings').onclick=()=>prefs.showModal();
  $('gb-logout').onclick=async()=>{
    const result=await api.post('/api/auth/logout');
    if(result.success){sessionStorage.removeItem('gbWorkspace');location.replace('/login.html');}
  };
  for(const id of ['gb-compact','gb-motion']){
    const input=$(id);
    input.checked=localStorage.getItem(id)==='true';
    input.onchange=()=>{document.body.classList.toggle(id,input.checked);localStorage.setItem(id,String(input.checked));};
    input.onchange();
  }
  const jobs=document.createElement('div');
  jobs.id='gb-active';
  jobs.setAttribute('aria-label','Running analyses');
  main.prepend(jobs);
  let previous='';
  async function refreshTasks(){
    if(document.hidden)return;
    try{
      const {tasks=[]}=await api.get('/api/executions');
      const token=tasks.map(t=>t.id).join(',');
      if(previous!==token){
        jobs.replaceChildren();
        for(const task of tasks){
          const row=document.createElement('div'),label=document.createElement('span'),cancel=document.createElement('button');
          row.append(label,cancel);jobs.append(row);
          cancel.textContent='Cancel';
          cancel.onclick=async()=>{
            cancel.disabled=true;
            try{await api.post('/api/executions/'+task.id+'/cancel');await refreshTasks();}
            finally{cancel.disabled=false;}
          };
        }
        previous=token;
      }
      tasks.forEach((task,i)=>jobs.children[i].firstChild.textContent=task.agent+' / '+task.stage+' / '+task.elapsed+'s');
    }catch{ /* Ordinary job status polling remains available. */ }
  }
  setInterval(refreshTasks,2500);
  const select=$('gb-data');
  let pending=0;
  async function activity(){
    const id=select.value;
    const run=++pending;
    $('gb-runs').replaceChildren();
    if(!id){panel.querySelector('summary').textContent='Choose a workspace dataset to inspect recent activity';return;}
    panel.querySelector('summary').textContent='Loading dataset activity…';
    try {
      const info=await api.get('/api/agents/bi/options/'+encodeURIComponent(id));
      if(run!==pending)return;
      if(!info.success)throw Error();
      panel.querySelector('summary').textContent=select.selectedOptions[0].textContent+'   ·   Recent activity';
      const records=[info.processed,info.forecasts,info.evaluations,info.xai,info.bi||[]];
      records.forEach((list,i)=>{
        const link=document.createElement('a');
        const [id,label]=pages[i+1];
        link.href='/agents/'+id+'.html';
        link.textContent=label+' · '+(list.length?(list[0].decision||list[0].status||'Saved')+' / '+list[0].id.slice(0,8):'No saved run');
        $('gb-runs').append(link);
      });
    } catch { panel.querySelector('summary').textContent='Activity unavailable. Refresh to retry.'; }
  }
  select.onchange=()=>{
    sessionStorage.setItem('gbWorkspace',select.value);
    if(key==='bi'&&$('dataset-select')&&select.value){
      $('dataset-select').value=select.value;
      $('dataset-select').dispatchEvent(new Event('change'));
    }
    if(key==='preprocessing')$('ds_radio_'+select.value)?.click();
    activity();
  };
  async function load(){
    const response=await api.get('/api/datasets');
    if(!response.success)return;
    select.replaceChildren(new Option('Choose an upload',''));
    for(const row of response.datasets)select.add(new Option(row.file_name,row.id));
    select.value=sessionStorage.getItem('gbWorkspace')||'';
    await activity();
  }
  try {
    const me=await api.get('/api/auth/me');
    if(!me.success)return;
    $('gb-user').textContent=me.user.full_name||'Analyst';
    if(sessionStorage.getItem('gbOwner')!==String(me.user.id)){
      sessionStorage.removeItem('gbWorkspace');
      sessionStorage.setItem('gbOwner',String(me.user.id));
    }
    await load();
    document.addEventListener('gb:library',load);
  } catch { $('gb-user').textContent='Offline'; }
});
