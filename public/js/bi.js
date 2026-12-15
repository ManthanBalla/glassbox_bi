document.addEventListener('DOMContentLoaded', () => {
  const base = '/api/agents/bi';
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = value => value == null || !Number.isFinite(Number(value)) ? 'Unavailable' : Number(value).toLocaleString(undefined,{maximumFractionDigits:3});
  const conversationId=crypto.randomUUID?.() || Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,'0')).join('');
  let currentJob = null, options = null, timer = null;
  const charts = {};
  const say = text => { $('message').textContent = text || ''; };
  const jsonBlock = value => `<pre>${esc(JSON.stringify(value, null, 2))}</pre>`;
  async function init() {
    try {
      const auth = await api.get('/api/auth/me');
      if (!auth.success) { location.href = '/login.html'; return; }
      $('current-user').textContent = auth.user.full_name || 'Analyst';
      const [health, datasets] = await Promise.all([api.get(`${base}/health`), api.get(`${base}/datasets`)]);
      $('service-state').textContent = health.success ? 'Service ready' : 'Service unavailable';
      if (!datasets.success) throw Error(datasets.message);
      $('dataset-select').innerHTML = '<option value="">Select dataset</option>' + datasets.datasets.map(d => `<option value="${d.id}">${esc(d.file_name)} · ${d.id}</option>`).join('');
      if (!datasets.datasets.length) say('Upload a dataset first. Forecasting is optional for BI analysis.');
      const active=sessionStorage.getItem('gbWorkspace');
      if(active && datasets.datasets.some(d=>String(d.id)===active)){
        $('dataset-select').value=active;
        await selectDataset();
      }
      await history();
      if(location.hash && active)Array.from(document.querySelectorAll('[data-open]')).find(b=>b.dataset.source===active)?.click();
    } catch (err) { say(err.message || 'BI Studio could not load.'); }
  }
  async function selectDataset() {
    const id = $('dataset-select').value;
    if (!id) { options = null; return; }
    try {
      const response = await api.get(`${base}/options/${encodeURIComponent(id)}`);
      if (!response.success) throw Error(response.message);
      options = response;
      $('processed-select').innerHTML = '<option value="">None</option>' + response.processed.map(x => `<option value="${esc(x.id)}">${esc(x.target_column || 'Processed')} · ${esc(x.id.slice(0,8))}</option>`).join('');
      $('forecast-select').innerHTML = '<option value="">No forecast</option>' + response.forecasts.map(x => `<option value="${esc(x.id)}" data-processed="${esc(x.processed_dataset_id)}">${esc(x.winner_model)} · ${esc(x.id.slice(0,8))}</option>`).join('');
      selectForecast();
    } catch (err) { say(err.message); }
  }
  function selectForecast() {
    const forecast = $('forecast-select').value;
    if (forecast && options) {
      const row = options.forecasts.find(x => x.id === forecast);
      if (row) $('processed-select').value = row.processed_dataset_id;
    }
    $('evaluation-select').innerHTML = '<option value="">No evaluation</option>' + (options?.evaluations || []).filter(x => x.forecast_job_id === forecast).map(x => `<option value="${esc(x.id)}">${esc(x.decision || 'Evaluated')} · ${esc(x.id.slice(0,8))}</option>`).join('');
    selectEvaluation();
  }
  function selectEvaluation() {
    const forecast = $('forecast-select').value, evaluation = $('evaluation-select').value;
    $('xai-select').innerHTML = '<option value="">No XAI run</option>' + (options?.xai || []).filter(x => x.forecast_job_id === forecast && (!evaluation || x.evaluation_job_id === evaluation)).map(x => `<option value="${esc(x.id)}">Explanation · ${esc(x.id.slice(0,8))}</option>`).join('');
  }
  async function run() {
    say(''); $('run-button').disabled = true;
    try {
      const payload = { datasetId: Number($('dataset-select').value), source: $('source-select').value,
        processedDatasetId: $('processed-select').value || null, forecastRunId: $('forecast-select').value || null,
        evaluationRunId: $('evaluation-select').value || null, xaiRunId: $('xai-select').value || null,
        mode: $('mode-select').value };
      const response = await api.post(`${base}/run`, payload);
      if (!response.success) throw Error(response.message);
      watch(response.jobId);
      await history();
    } catch (err) { say(err.message); $('run-button').disabled = false; }
  }
  function watch(id) {
    if (timer) clearInterval(timer);
    const check = async () => {
      try {
        const response = await api.get(`${base}/jobs/${encodeURIComponent(id)}`);
        if (!response.success) throw Error(response.message);
        $('job-status').textContent = `Analysis ${response.job.status}`;
        if (response.job.status === 'completed') { clearInterval(timer); timer = null; $('run-button').disabled = false; await open(id); await history(); }
        if (response.job.status === 'failed') { clearInterval(timer); timer = null; $('run-button').disabled = false; say(response.job.error_message || 'Analysis failed.'); await history(); }
      } catch (err) { clearInterval(timer); timer = null; $('run-button').disabled = false; say(err.message); }
    };
    timer = setInterval(check, 1500); check();
  }
  async function history() {
    const response = await api.get(`${base}/jobs`);
    if (!response.success) throw Error(response.message);
    $('history-list').innerHTML = response.jobs.length ? response.jobs.map(job => `<div class="eval-history-item"><div><strong>${esc(job.mode)}</strong> · ${esc(job.status)} · dataset ${job.dataset_id}<br><small>${esc(job.id.slice(0,8))} · ${esc(new Date(job.created_at).toLocaleString())}</small></div><div>${job.status === 'completed' ? `<button data-source="${esc(job.dataset_id)}" data-open="${esc(job.id)}">Open</button>` : job.status === 'failed' ? esc(job.error_message || 'Failed') : `<button data-watch="${esc(job.id)}">View status</button>`} ${['completed','failed'].includes(job.status) ? `<button data-delete="${esc(job.id)}">Delete</button>` : ''}</div></div>`).join('') : 'No BI analyses saved yet.';
  }
  async function open(id) {
    try {
      const response = await api.get(`${base}/jobs/${encodeURIComponent(id)}/report`);
      if (!response.success) throw Error(response.message);
      currentJob = id;
      render(response.report);
      $('download-link').href = `${base}/jobs/${encodeURIComponent(id)}/download`;
      $('results').hidden = false;
      await events();
      $('results').scrollIntoView({behavior:'smooth'});
    } catch (err) { say(err.message); }
  }
  const panels = [...document.querySelectorAll('#results > section')];
  const tabs = ['Overview','Explore','Data','Columns','Relationships','Ask','Scenarios','Decisions','Evidence'];
  $('bi-tabs').innerHTML = tabs.map(label => `<button>${label}</button>`).join('');
  function activate(index) {
    panels.forEach((panel,i) => {
      panel.hidden = i !== index;
      $('bi-tabs').children[i].setAttribute('aria-pressed',String(i === index));
    });
    Object.values(charts).forEach(c => c.resize());
  }
  [...$('bi-tabs').children].forEach((button,i) => button.onclick = () => activate(i));
  let savedReport, latest, revision = 0;
  const value = id => $(id).value;
  function choices(id, names, optional=false) {
    $(id).innerHTML = (optional ? '<option value="">None</option>' : '') +
      names.map(name => `<option value="${esc(name)}">${esc(name)}</option>`).join('');
  }
  function configure() {
    const {columns,dictionary} = savedReport;
    const numeric = dictionary.filter(c => c.semantic_type === 'numeric').map(c => c.name);
    const times = dictionary.filter(c => c.semantic_type === 'datetime').map(c => c.name);
    $('explore-form').reset();
    choices('measure',[...numeric,...columns.filter(c => !numeric.includes(c))]);
    choices('weight',numeric,true);
    for (const id of ['dim','dim2','filter-field','filter-two']) choices(id,columns,true);
    choices('time-field',times,true);
    if (times.length === 1) $('time-field').value = times[0];
    choices('grain',['day','week','month','quarter','year'],true);
    $('measure').onchange = () => {
      const c = dictionary.find(x => x.name === value('measure'));
      choices('aggregation',c.semantic_type === 'numeric' ?
        [...(c.role === 'nonadditive' ? [] : ['sum']),'mean','median','min','max','std','count','nunique'] : ['count','nunique']);
      $('weight').value = '';
    };
    $('measure').onchange();
    $('grain').onchange = () => { $('direction').value = value('grain') ? 'time' : 'desc'; };
    $('suggestions').replaceChildren();
    for (const question of ['How many rows?',...(numeric.length ? [`Average ${numeric[0]}`,`Show histogram of ${numeric[0]}`] : []),'Reset context']) {
      const b = document.createElement('button');
      b.textContent = question;
      b.onclick = () => { $('question-input').value = question; };
      $('suggestions').append(b);
    }
    invalidate();
  }
  function tabulate(rows, drill=false) {
    if (!rows?.length) return '';
    const fields = Object.keys(rows[0]).filter(k => !drill || k !== 'keys');
    return `<div class="eval-table-wrap"><table><thead><tr>${fields.map(k => `<th>${esc(k)}</th>`).join('')}</tr></thead><tbody>${rows.map((row,i) =>
      `<tr>${fields.map(k => `<td>${drill && k === 'group' ? `<button data-row="${i}">${esc(row[k])}</button>` : typeof row[k] === 'number' ? fmt(row[k]) : esc(row[k] ?? '-')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  }
  function plot(id, data) {
    const variant = id === 'query-chart' ? value('display-chart') : '';
    const spec = variant === 'Vertical bars' ? 'bar' : data?.chart;
    let rows = data?.rows;
    if (spec?.values) rows = spec.values.map((v,i) => ({value:v,group:spec.labels?.[i] ?? `${fmt(spec.bin_edges[i])} - ${fmt(spec.bin_edges[i+1])}`}));
    if (!rows?.length || typeof rows[0] !== 'object') return chart(id,null);
    const box = spec === 'box';
    const waterfall=spec==='waterfall';
    const line = variant === 'Area' || (!variant && (spec === 'line' || spec?.type === 'line'));
    const palette = ['#2563a1','#b65c13','#00827a','#8549ae','#ba3d66','#465966','#6a7722','#ad3864'];
    const horizontal = variant === 'Horizontal bars';
    const donut = variant === 'Donut';
    let labels = rows.map(r => r.group);
    const datasets = [{label:data.formula || spec?.title || spec?.purpose || (box ? 'Q1 to Q3' : 'Observed'),
      data:rows.map(r => box ? [r.q1,r.q3] : r.value),backgroundColor:'#11847c',borderColor:'#11847c'}];
    if(waterfall){
      let total=0;
      datasets[0].label='Cumulative change across displayed groups';
      datasets[0].data=rows.map(r=>[total,total+=r.value]);
      datasets[0].backgroundColor=rows.map(r=>r.value<0?'#bc3643':'#18785b');
    }
    const axis = text => ({title:{display:true,text}});
    const name = [data.plan?.grain,...(data.plan?.dimensions || [])].filter(Boolean).join(' / ') || 'Group';
    const metric = data.formula || (spec?.type === 'histogram' ? 'Observations' : 'Value');
    const scales = donut ? {} : horizontal ? {x:axis(metric),y:axis(name)} : {x:axis(name),y:axis(metric)};
    if (variant === 'Area') Object.assign(datasets[0],{fill:true,backgroundColor:'#2563a133'});
    if (donut) datasets[0].backgroundColor = palette;
    if (['Grouped bars','Stacked bars'].includes(variant)) {
      labels = [...new Set(rows.map(r => r.keys[0]))];
      const series = [...new Set(rows.map(r => r.keys[1]))];
      datasets.length = 0;
      series.forEach((label,i) => datasets.push({label,backgroundColor:palette[i%palette.length],
        data:labels.map(x => rows.find(r => r.keys[0] === x && r.keys[1] === label)?.value ?? null)}));
      if (variant === 'Stacked bars') scales.x.stacked = scales.y.stacked = true;
    }
    if (variant === 'Pareto' || spec === 'pareto' || (!variant && rows.length > 1 && rows[0].cumulative_percent != null && data.plan?.objective === 'Concentration')) {
      scales.percent = {position:'right',min:0,max:100,grid:{drawOnChartArea:false}};
      datasets.push({type:'line',label:'Cumulative share (%)',data:rows.map(r => r.cumulative_percent),yAxisID:'percent',borderColor:'#d97706'});
    }
    if (line && rows.some(r => r.rolling_mean_3 != null)) datasets.push({label:'3 observed periods',data:rows.map(r => r.rolling_mean_3),borderColor:'#d97706',pointRadius:0});
    if (box) scales.y = {...scales.y,min:Math.min(...rows.map(r => r.low)),max:Math.max(...rows.map(r => r.high))};
    const plugins = box ? [{id:'ranges',afterDatasetsDraw(c) {
      const ctx = c.ctx, y = v => c.scales.y.getPixelForValue(v);
      ctx.save(); ctx.strokeStyle = '#152d49'; ctx.lineWidth = 2;
      c.getDatasetMeta(0).data.forEach(({x,width},i) => {
        const r = rows[i], w = width/2;
        ctx.beginPath();
        for (const v of [r.low,r.median,r.high]) { ctx.moveTo(x-w,y(v)); ctx.lineTo(x+w,y(v)); }
        ctx.moveTo(x,y(r.low)); ctx.lineTo(x,y(r.q1)); ctx.moveTo(x,y(r.q3)); ctx.lineTo(x,y(r.high)); ctx.stroke();
      });
      ctx.restore();
    }}] : [];
    const title = spec?.title || `${metric} by ${name}${data.groups > rows.length ? ' (current page)' : ''}`;
    $(id).setAttribute('aria-label',title);
    chart(id,{type:donut?'doughnut':line?'line':'bar',data:{labels,datasets},plugins,
      options:{indexAxis:horizontal?'y':'x',animation:false,responsive:true,maintainAspectRatio:false,scales,
        plugins:{title:{display:true,text:title}}}});
  }
  $('display-chart').onchange = () => { if (latest && !latest.preview) plot('query-chart',latest); };
  function chartChoices(d) {
    const modes = ['Vertical bars','Horizontal bars'];
    if (d.chart === 'line') modes.push('Area');
    if (d.rows[0]?.cumulative_percent != null && d.rows.length > 1) {
      modes.push('Pareto');
      if (d.groups <= 8 && d.groups === d.rows.length) modes.push('Donut');
    }
    if (d.groups === d.rows.length && d.rows[0]?.keys?.length === 2 && new Set(d.rows.map(r=>r.keys[1])).size<=8) {
      modes.push('Grouped bars');
      if (d.total!=null) modes.push('Stacked bars');
    }
    choices('display-chart',modes,true);
    $('display-chart').options[0].textContent = 'Automatic';
    $('display-chart').disabled = !!d.preview;
  }
  function invalidate() {
    ++revision; latest = null;
    $('downloads').hidden = true;
    $('display-chart').disabled = true;
    $('scope').textContent = $('query-result').textContent = '';
    chart('query-chart',null);
  }
  async function calculate(plan) {
    invalidate();
    const request = revision;
    $('scope').textContent = 'Calculating...';
    try {
      const response = await api.post(`${base}/jobs/${encodeURIComponent(currentJob)}/explore`,{plan});
      if (request !== revision) return;
      if (!response.success) throw Error(response.message);
      const d = latest = response.result;
      const rows = d.preview || d.rows;
      const count = d.preview ? d.records : d.groups;
      $('scope').textContent = `${d.formula} | ${fmt(d.observed)} observed in ${fmt(d.records)} records ? ${d.period.join(' to ')} | ${JSON.stringify(plan.filters)} | ${plan.offset+1} - ${plan.offset+rows.length} of ${count}`;
      $('query-result').innerHTML = tabulate(rows,!d.preview && plan.dimensions.length>0 && !plan.grain) +
        (d.scenarios ? '<h3>Hypothetical arithmetic comparisons</h3>'+tabulate(d.scenarios) : '') +
        d.recommendations.map(a => `<article class="bi-card"><strong>${esc(a.action)}</strong><p>${esc(typeof a.evidence === 'string' ? a.evidence : a.evidence.count+' flagged periods')}</p>${esc(a.risk)}</article>`).join('') +
        (d.anomalies ? `<h3>${d.anomalies.count} unusual periods</h3>${tabulate(d.anomalies.periods)}` : '') +
        `<p>${esc(d.limitations.join(' '))}</p><details><summary>Calculation and source</summary>${jsonBlock(d)}</details>`;
      chartChoices(d);
      plot('query-chart',d.preview ? null : d);
      $('downloads').hidden = false;
      $('back-page').disabled = !plan.offset;
      $('next-page').disabled = plan.offset + rows.length >= count;
      $('save-chart').disabled = !charts['query-chart'];
      await events();
    } catch (err) { if (request === revision) $('scope').textContent = err.message; }
  }
  $('explore-form').oninput = invalidate;
  $('explore-form').onsubmit = e => {
    e.preventDefault();
    const field = value('filter-field'), items = value('matches').split(',').map(s => s.trim()).filter(Boolean);
    if (!!field !== !!items.length) { $('scope').textContent = 'Choose a filter column and at least one value.'; return; }
    const other=value('filter-two'), extra=value('other-values').split(',').map(s=>s.trim()).filter(Boolean);
    if(!!other!==!!extra.length || (other && other===field)){ $('scope').textContent='Choose distinct filters and matching values.';return; }
    const scenarios=value('assumptions').split(',').map(s=>s.trim()).filter(Boolean).map(Number);
    calculate({scenarios,measure:value('measure'),operation:value('aggregation'),dimensions:[value('dim'),value('dim2')].filter(Boolean),
      grain:value('grain'),date:value('time-field'),start:value('start'),end:value('end'),order:value('direction'),
      limit:Number(value('size')),offset:0,threshold:Number(value('threshold')),variation_percent:Number(value('variation')),objective:value('objective'),
      records:$('records').checked,weight:value('weight'),filters:{...(field ? {[field]:items} : {}),...(other ? {[other]:extra} : {})}});
  };
  $('query-result').onclick = e => {
    if (e.target.dataset.row == null || !latest) return;
    const p = latest.plan, keys = latest.rows[e.target.dataset.row].keys;
    const filters = {...p.filters,...Object.fromEntries(p.dimensions.map((d,i) => [d,[keys[i]]]))};
    $('records').checked = true;
    calculate({...p,filters,records:true,offset:0});
  };
  $('clear-query').onclick = configure;
  for (const [id,step] of [['back-page',-1],['next-page',1]]) $(id).onclick = () => calculate({...latest.plan,offset:latest.plan.offset+step*latest.plan.limit});
  function download(name,blob) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href),1000);
  }
  for(const format of ['xlsx','pdf']) $('save-'+format).onclick=async function(){
    if (!latest) return;
    const version=revision;
    this.disabled=true;
    try {
      const response=await api.post(`${base}/jobs/${currentJob}/export`,{format,plan:latest.plan});
      if(version!==revision)return;
      if(!response.success)throw Error(response.message);
      const bytes=Uint8Array.from(atob(response.result.content),c=>c.charCodeAt(0));
      download('GlassBox-selection.'+format,new Blob([bytes],{type:format==='pdf'?'application/pdf':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}));
      await events();
    }catch(err){$('scope').textContent=err.message;}finally{this.disabled=false;}
  };
  $('save-table').onclick = () => {
    const rows = latest.preview || latest.rows, keys = Object.keys(rows[0]);
    const cell = v => {
      const s = String(v ?? '');
      return '"' + (typeof v !== 'number' && /^\s*[=+@-]/.test(s) ? "'" : '') + s.replaceAll('"','""') + '"';
    };
    download('selection.csv',new Blob([[keys,...rows.map(r => keys.map(k => r[k]))].map(row => row.map(cell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
  };
  $('save-json').onclick = () => download('analysis.json',new Blob([JSON.stringify({dataset:savedReport,selection:latest,chartChoice:value('display-chart') || 'Automatic'},null,2)],{type:'application/json'}));
  $('save-chart').onclick = () => $('query-chart').toBlob(blob => download('selection.png',blob));
  $('print-view').onclick = () => window.print();
  function render(report) {
    savedReport = report;
    activate(({'#ask':5,'#decisions':7,'#explore':1})[location.hash]||0);
    configure();
    for (const id of ['conversation','answer-table','question-status','events-list']) $(id).replaceChildren();
    for (const id of ['answer-chart','column-chart','relationship-chart']) chart(id,null);
    $('executive-summary').textContent = [report.artifact,report.source,report.executive_summary?.observed].filter(Boolean).join(' | ');
    $('kpi-cards').innerHTML = report.kpis.map(k => `<div class="bi-card"><small>${esc(k.name)}</small><strong>${fmt(k.value)}</strong><div class="bi-note">${esc(k.formula)}</div></div>`).join('');
    $('insights').innerHTML = report.insights.length ? report.insights.map(i => `<div class="bi-card"><strong>${esc(i.title)}</strong><p>${esc(i.statement)}</p><small>${esc(i.limitation)}</small></div>`).join('') : '<p>No findings crossed the current evidence thresholds.</p>';
    const p = report.predictive;
    $('predictive').innerHTML = `<div class="bi-card"><strong>Predictive evidence: ${esc(p.status)}</strong><p>${esc(p.decision || p.limitation || 'No forecast selected.')}</p>${p.points?.length ? `<p>${p.points.length} saved future points are eligible for display.</p>` : ''}<ul>${(p.reasons || []).map(r => `<li>${esc(r)}</li>`).join('')}</ul></div>`;
    $('xai-summary').innerHTML = report.xai.status === 'selected' ? `<div class="bi-card"><strong>XAI evidence: ${esc(report.xai.model)}</strong><p>Explanation quality: ${esc(report.xai.quality?.status || 'unavailable')}</p><ul>${(report.xai.limitations || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : '';
    $('predictive').innerHTML += `<details><summary>Model, validation and restrictions</summary>${jsonBlock(p)}</details>`;
    if(p.groups?.length) $('predictive').innerHTML+=`<h3>Independent group forecasts</h3>${p.groups.map(g=>
      `<details><summary>${esc(Object.values(g.key).join(' / '))} &middot; ${esc(g.decision)} &middot; ${g.usable?'Available':'Restricted'}</summary>${jsonBlock(g)}</details>`).join('')}`;
    $('xai-summary').innerHTML += `<details><summary>Explanation evidence</summary>${jsonBlock(report.xai)}</details>`;
    if (p.points?.length && typeof Chart !== 'undefined') {
      chart('forecast-chart',{type:'line',data:{labels:p.points.map(row => row.date),datasets:[
        {label:'Saved forecast',data:p.points.map(row => row.forecast),borderColor:'#0d9488',tension:0.2},
        {label:'Lower 80%',data:p.points.map(row => row.lower_80),borderColor:'#94a3b8',borderDash:[5,5],pointRadius:0},
        {label:'Upper 80%',data:p.points.map(row => row.upper_80),borderColor:'#94a3b8',borderDash:[5,5],pointRadius:0}].filter((_,i) => !i || p.points.every(r => r.lower_80 != null && r.upper_80 != null))},
        options:{responsive:true,maintainAspectRatio:false,plugins:{title:{display:true,text:'Saved forecast - intervals shown when available'}}}});
    } else chart('forecast-chart',null);
    $('dictionary').innerHTML = report.dictionary.map(c => `<tr><td>${esc(c.name)}</td><td>${esc(c.semantic_type)}</td><td>${esc(c.role)} (tentative)</td><td>${c.missing}</td><td>${c.unique}</td></tr>`).join('');
    $('preview').innerHTML = `<table><thead><tr>${report.columns.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${report.preview.map(row => `<tr>${report.columns.map(c => `<td>${esc(row[c])}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
    const selectors = ['column-select','left-select','right-select','scenario-column'];
    for (const id of selectors) {
      const columns = id === 'scenario-column' ? report.dictionary.filter(c => c.semantic_type === 'numeric' && c.role !== 'nonadditive') : report.dictionary;
      $(id).innerHTML = columns.map(c => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join('');
    }
    $('scenario-button').disabled = !$('scenario-column').options.length;
    if (report.columns.length > 1) $('right-select').selectedIndex = 1;
    for (const id of ['column-result','relationship-result','kpi-result','scenario-result','decision-result','ahp-result','topsis-result','simulate-result','optimize-result']) $(id).innerHTML = '';
  }
  async function operation(name, payload, resultId) {
    if (!currentJob) return;
    const job = currentJob;
    $(resultId).textContent = 'Calculating…';
    try {
      const response = await api.post(`${base}/jobs/${encodeURIComponent(currentJob)}/${name}`, payload);
      if (!response.success) throw Error(response.message);
      if (job !== currentJob) return;
      const r = response.result;
      $(resultId).innerHTML = r.statistics || r.method ?
        tabulate(r.groups || r.periods || r.statistics?.top_categories || [Object.fromEntries(Object.entries(r.statistics || r).filter(([,v]) => typeof v !== 'object'))]) +
        `<p>${esc(r.limitation || r.limitations?.join(' '))}</p><details><summary>Details</summary>${jsonBlock(r)}</details>` : jsonBlock(r);
      if (name === 'column') drawColumn(response.result);
      if (name === 'relationship') drawRelationship(response.result);
      await events();
      return response.result;
    } catch (err) { if (job === currentJob) $(resultId).textContent = err.message; }
  }
  function chart(id, config) {
    const wrap = $(`${id}-wrap`);
    if (charts[id]) { charts[id].destroy(); delete charts[id]; }
    if (!config || typeof Chart === 'undefined') { wrap.hidden = true; return; }
    wrap.hidden = false;
    charts[id] = new Chart($(id), config);
  }
  function drawColumn(result) {
    const spec = result.chart;
    if (!spec) { chart('column-chart', null); return; }
    const labels = spec.labels || spec.bin_edges?.slice(0,-1).map((edge,index) => `${fmt(edge)}–${fmt(spec.bin_edges[index+1])}`) || [];
    chart('column-chart', {type:'bar',data:{labels,datasets:[{label:spec.title,data:spec.values,backgroundColor:'#0d9488'}]},
      options:{responsive:true,maintainAspectRatio:false,plugins:{title:{display:true,text:spec.title},tooltip:{enabled:true}}}});
  }
  function drawRelationship(result) {
    const spec = result.chart;
    if (spec?.type === 'line' && spec.labels?.length) {
      chart('relationship-chart',{type:'line',data:{labels:spec.labels,datasets:[{label:'Observed monthly mean',data:spec.values,borderColor:'#0d9488'}]},
        options:{responsive:true,maintainAspectRatio:false,plugins:{title:{display:true,text:spec.purpose}}}});
      return;
    }
    if (result.counts) {
      chart('relationship-chart',null);
      const peak = Math.max(...result.counts.flat());
      $('relationship-result').insertAdjacentHTML('afterbegin',`<h3>Paired counts</h3><p>Cramer's V ${fmt(result.cramers_v)} across ${fmt(result.n)} records</p>
        <div class="eval-table-wrap"><table><thead><tr><th>Group</th>${result.columns.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead>
        <tbody>${result.counts.map((row,i)=>`<tr><th>${esc(result.rows[i])}</th>${row.map(n=>`<td style="background:rgba(34,114,180,${.4*n/peak})">${fmt(n)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`);
      return;
    }
    if (result.groups) return plot('relationship-chart',{rows:result.groups.map(g => ({group:g.category,value:g.mean})),formula:'Observed mean'});
    if (!spec?.points?.length) { chart('relationship-chart', null); return; }
    chart('relationship-chart', {type:'scatter',data:{datasets:[{label:`${spec.x} vs ${spec.y}`,
      data:spec.points.map(row => ({x:Number(row[spec.x]),y:Number(row[spec.y])})),backgroundColor:'#0284c7'}]},
      options:{responsive:true,maintainAspectRatio:false,scales:{x:{title:{display:true,text:spec.x}},y:{title:{display:true,text:spec.y}}}}});
  }
  async function ask() {
    const text = $('question-input').value.trim();
    if (!text || $('question-button').disabled) return;
    $('question-button').disabled = true;
    chart('answer-chart',null);
    $('answer-table').replaceChildren();
    const response = await operation('question', {question:text,conversation_id:conversationId}, 'question-status');
    $('question-button').disabled = false;
    if (response) {
      $('question-status').replaceChildren();
      $('conversation').innerHTML += `<div class="bi-message question">${esc(text)}</div><div class="bi-message answer">${esc(response.answer)}<details><summary>Calculation and evidence</summary>${jsonBlock({plan:response.plan,evidence:response.evidence,limitations:response.limitations})}</details></div>`;
      const e = response.evidence || {};
      $('answer-table').innerHTML = tabulate(e.rows?.[0]?.group != null ? e.rows : []) +
        (e.annual ? '<h3>Annual totals</h3>'+tabulate(e.annual) : '') +
        (e.secondary ? '<h3>'+esc(e.secondary.plan.dimensions[0])+'</h3>'+tabulate(e.secondary.rows) : '');
      $('question-input').value = '';
      plot('answer-chart',e);
    }
  }
  async function events() {
    if (!currentJob) return;
    const job = currentJob;
    const response = await api.get(`${base}/jobs/${encodeURIComponent(currentJob)}/events`);
    if (job !== currentJob) return;
    if (!response.success) return;
    $('events-list').innerHTML = response.events.length ? response.events.map(e => `<details><summary>${esc(e.event_type)} · ${esc(new Date(e.created_at).toLocaleString())}</summary>${jsonBlock({request:typeof e.request_json==='string'?JSON.parse(e.request_json):e.request_json,result:typeof e.result_json==='string'?JSON.parse(e.result_json):e.result_json})}</details>`).join('') : '<p>No on-demand calculations yet.</p>';
  }
  $('dataset-select').addEventListener('change', selectDataset);
  $('forecast-select').addEventListener('change', selectForecast);
  $('evaluation-select').addEventListener('change', selectEvaluation);
  $('run-button').addEventListener('click', run);
  $('history-list').addEventListener('click', async event => { const id = event.target.dataset.open || event.target.dataset.watch; if (event.target.dataset.open) open(id); else if (id) watch(id);
    const removeId = event.target.dataset.delete;
    if (removeId && window.confirm('Delete this saved BI analysis and its report?')) {
      const response = await api.delete(`${base}/jobs/${encodeURIComponent(removeId)}`);
      if (!response.success) say(response.message); else { if (currentJob === removeId) { currentJob = null; $('results').hidden = true; } await history(); }
    }
  });
  $('column-button').addEventListener('click', () => operation('column',{column:$('column-select').value},'column-result'));
  $('relationship-button').addEventListener('click', () => operation('relationship',{left:$('left-select').value,right:$('right-select').value},'relationship-result'));
  $('question-button').addEventListener('click', ask);
  $('question-input').addEventListener('keydown', event => { if (event.key === 'Enter') ask(); });
  $('kpi-button').addEventListener('click', () => operation('kpi',{expression:$('kpi-expression').value},'kpi-result'));
  $('scenario-button').addEventListener('click', () => operation('scenario',{column:$('scenario-column').value,change_percent:Number($('scenario-percent').value)},'scenario-result'));
  $('decision-button').addEventListener('click', () => { try { operation('decision',{criteria:JSON.parse($('criteria-input').value),alternatives:JSON.parse($('alternatives-input').value)},'decision-result'); } catch (err) { $('decision-result').textContent = `Invalid JSON: ${err.message}`; } });
  $('ahp-button').addEventListener('click', () => { try { operation('ahp',JSON.parse($('ahp-input').value),'ahp-result'); } catch (err) { $('ahp-result').textContent = `Invalid JSON: ${err.message}`; } });
  $('topsis-button').addEventListener('click', () => { try { operation('topsis',{criteria:JSON.parse($('criteria-input').value),alternatives:JSON.parse($('alternatives-input').value)},'topsis-result'); } catch (err) { $('topsis-result').textContent = `Invalid JSON: ${err.message}`; } });
  $('simulate-button').addEventListener('click', () => { try { operation('simulate',JSON.parse($('simulate-input').value),'simulate-result'); } catch (err) { $('simulate-result').textContent = `Invalid JSON: ${err.message}`; } });
  $('optimize-button').addEventListener('click', () => { try { operation('optimize',JSON.parse($('optimize-input').value),'optimize-result'); } catch (err) { $('optimize-result').textContent = `Invalid JSON: ${err.message}`; } });
  window.addEventListener('hashchange',()=>{if(currentJob)activate(({'#ask':5,'#decisions':7,'#explore':1})[location.hash]||0);});
  init();
});
