"""Offline layout and interaction checks using synthetic responses and installed Chrome."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from analysis import load, overview
from analytics_engine import explore
from questions import answer

public = Path(__file__).resolve().parents[2] / "public"
chrome = os.environ.get("CHROME_BIN", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
template = (public/"agents/bi.html").read_text(encoding="utf8")
template = re.sub(r'<link rel="stylesheet" href="/([^"]+)">', lambda m: "<style>"+(public/m[1]).read_text(encoding="utf8")+"</style>",template)
template = re.sub(r'<script src="[^"]+"></script>', '', template)
script = """
const blobs=[];
const create=URL.createObjectURL.bind(URL);
URL.createObjectURL=b=>{ blobs.push(b); return create(b); };
HTMLAnchorElement.prototype.click=function(){};
const api = {
 get:async url => ({success:true,user:{full_name:'Analyst'},datasets:[],jobs:[{status:'completed',id:'demo',dataset_id:1}],report:fixture.report,events:[]}),
 post:async (url,p) => ({success:true,result:url.endsWith('question') ? fixture.question : {...fixture.selection,plan:p.plan}})
};
window.addEventListener('load',async () => {
 const el = id => document.getElementById(id);
 const tick = () => new Promise(resolve => setTimeout(resolve,25));
 const result = {width:innerWidth,overflow:[],errors:[]};
 try {
   await tick();
   document.querySelector('[data-open]').click();
   await tick();
   if (el('results').hidden || !el('kpi-cards').children.length) throw Error(el('message').textContent || 'report');
   for (const b of el('bi-tabs').children) {
     b.click();
     if (b.textContent === 'Explore') {
       el('dim').value='region';
       el('explore-form').requestSubmit();
       await tick();
       if (!Chart.getChart(el('query-chart'))?.width) throw Error('Chart missing');
       if (!el('query-result').querySelector('[data-row]') || el('downloads').hidden) throw Error(el('scope').textContent || 'explore');
     }
       if (b.textContent === 'Explore') {
         el('display-chart').value='Horizontal bars';
         el('display-chart').dispatchEvent(new Event('change'));
         if (Chart.getChart(el('query-chart')).options.indexAxis!=='y') throw Error('chart switch');
         el('save-table').click();
         el('save-json').click();
         if (!(await blobs[0].text()).includes('"East","40"') || JSON.parse(await blobs[1].text()).selection.total!==60) throw Error('export');
         el('query-result').querySelector('[data-row]').click();
         await tick();
         if (el('scope').textContent.indexOf('East')<0) throw Error('drill');
         el('clear-query').click();
         if (!el('downloads').hidden) throw Error('reset');
       }
     if (b.textContent === 'Ask') {
       el('question-input').value='Total revenue';
       el('question-button').click();
       await tick();
       if (!el('conversation').textContent.includes('60.0000')) throw Error('answer');
     }
     if (document.documentElement.scrollWidth>innerWidth+1) result.overflow.push([b.textContent,document.documentElement.scrollWidth]);
   }
 } catch(e) {result.errors.push(String(e));}
 parent.postMessage(result,"*");
});
"""
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    csv = root/"data.csv"
    csv.write_text("region,revenue\nEast,10\nWest,20\nEast,30\n")
    frame = load(csv)
    fixture = dict(report=overview(frame,csv,"uploads",{"dataset_id":1}),
                   question=answer(frame,"Total revenue"),
                   selection=explore(frame,dict(measure="revenue",dimensions=["region"])))
    chart = public.parent/"node_modules/chart.js/dist/chart.umd.min.js"
    template = template.replace("</head>",f'<script src="{chart.as_uri()}"></script></head>')
    html = root/"test.html"
    html.write_text(template.replace("</body>", "<script>const fixture="+json.dumps(fixture)+";\n"+script+
                    (public/"js/bi.js").read_text(encoding="utf8")+"</script></body>"),encoding="utf8")
    failed = False
    for width in [375,768,1024,1440]:
        runner = root/"runner.html"
        runner.write_text(f"""<!DOCTYPE html><body><script>onmessage=e=>document.body.textContent=JSON.stringify(e.data)</script>
            <iframe width="{width}" height="860" src="test.html"></iframe></body>""")
        proc = subprocess.run([chrome,"--headless","--disable-background-networking","--disable-gpu",
            "--no-first-run","--no-default-browser-check","--disable-extensions",f"--user-data-dir={root / 'profile'}",
            f"--window-size=1600,960","--virtual-time-budget=3500","--dump-dom",runner.as_uri()],
            capture_output=True,timeout=35)
        match = re.search(rb'<body[^>]*>(\{"width".*?\})</body>',proc.stdout)
        if not match:
            raise RuntimeError(proc.stderr[-500:] or proc.stdout[-320:])
        result = json.loads(match[1])
        print(result,flush=True)
        failed |= bool(result["errors"] or result["overflow"] or result["width"]!=width)
    raise SystemExit(int(failed))
