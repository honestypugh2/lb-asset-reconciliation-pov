
const data=JSON.parse(document.getElementById('run-data').textContent);
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const fmt=v=>typeof v==='number'?v.toLocaleString('en-US'):String(v);
function table(el,headers,rows,caption){
 const t=document.createElement('table'),cap=t.createCaption();cap.textContent=caption;
 const tr=t.createTHead().insertRow();headers.forEach(h=>{const th=document.createElement('th');th.scope='col';th.textContent=h;tr.append(th)});
 const body=t.createTBody();rows.forEach(row=>{const r=body.insertRow();row.forEach(v=>r.insertCell().textContent=fmt(v))});el.replaceChildren(t);
}
let timer=null, index=-1;
function stop(){if(timer!==null)clearInterval(timer);timer=null;const b=$('#play');if(b){b.textContent='Play workflow';b.setAttribute('aria-pressed','false')}}
function show(id){stop();const target=document.getElementById(id)||$('main section');$$('main section').forEach(s=>s.hidden=s!==target);$$('nav a').forEach(a=>a.setAttribute('aria-current',a.hash==='#'+target.id?'page':'false'))}
window.addEventListener('hashchange',()=>show(location.hash.slice(1)));show(location.hash.slice(1));
$('#theme').addEventListener('click',()=>{const light=document.documentElement.dataset.theme!=='light';document.documentElement.dataset.theme=light?'light':'dark';$('#theme').textContent=light?'Dark theme':'Light theme';$('#theme').setAttribute('aria-pressed',String(light))});
$('#print').addEventListener('click',()=>window.print());
$$('[data-counts]').forEach(el=>{const field=el.dataset.counts;table(el,['Outcome','Records'],Object.entries(data[field]),field==='status_flags'?'Latest status outcomes':'Assignment outcomes')});
table($('#report-counts'),['Report','Rows (overlapping populations)'],Object.entries(data.reports),'Report inventory');
table($('#sources'),['Snapshot','Source','Input rows'],data.sources.map(s=>[s.snapshot,s.source,s.rows]),'Supplied export inventory');
$('#status-note').textContent=data.status_note;
if($('#pairs'))table($('#pairs'),['Status check','Substatus check','Records'],data.status_pairs,'Independent field outcomes');
if($('#transitions')){
 if(data.transitions)table($('#transitions'),['Previous flag','New flag','Devices'],data.transitions,'Baseline-to-latest status transitions');
 else $('#transitions').textContent='No baseline supplied; no cross-run change claim is made.';
}
const hy=$('#hybrid-results');
if(data.hybrid){
 table(hy,['Historical advisory action','Devices'],Object.entries(data.hybrid.actions),'Completed historical hybrid');
 $('#hybrid-note').textContent=`${fmt(data.hybrid.rows)} decisions; ${fmt(data.hybrid.overrides)} safeguard overrides are already included in reviewer referrals. Population and source evidence match. Original source run: ${data.hybrid.source_run_id}; prompt: ${data.hybrid.prompt_version}. No new inference or approved-policy revalidation.`;
 $('#telemetry-note').textContent=data.hybrid.metadata_ingestion_verified?'Custom metadata ingestion verified against saved proof for this retained experiment. Native Foundry trace-tree visibility was not verified.':'No verified telemetry-ingestion evidence supplied. Native Foundry trace-tree visibility is not established.';
}else{hy.textContent='No verified hybrid run supplied. Do not interpret absence as zero suggestions.';$('#hybrid-note').textContent='No model-run results are claimed.';$('#telemetry-note').textContent='No telemetry verification is claimed.'}
function select(node){const canvas=node.closest('svg');canvas.querySelectorAll('.diagram-node').forEach(n=>n.classList.toggle('active',n===node));$('#component-title').textContent=node.getAttribute('aria-label').split('\n')[0];$('#component-detail').textContent=node.dataset.detail;index=[...canvas.querySelectorAll('.diagram-node')].indexOf(node);$('#step-state').textContent=`Component ${index+1} of ${canvas.querySelectorAll('.diagram-node').length}`;}
$$('.diagram-node').forEach(node=>{node.addEventListener('click',()=>select(node));node.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select(node)}})});
if($('#workflow')){
 const picker=$('#workflow');
 function change(){stop();$$('[data-diagram]').forEach(p=>p.hidden=p.dataset.diagram!==picker.value);index=-1;select($(`[data-diagram="${picker.value}"] .diagram-node`))}
 function next(){const nodes=$(`[data-diagram="${picker.value}"]`).querySelectorAll('.diagram-node');index=(index+1)%nodes.length;select(nodes[index]);}
 picker.addEventListener('change',change);$('#next').addEventListener('click',()=>{stop();next()});$('#reset').addEventListener('click',change);
 $('#play').addEventListener('click',()=>{if(timer!==null){stop();return}$('#play').textContent='Pause workflow';$('#play').setAttribute('aria-pressed','true');next();timer=setInterval(next,1800)});change();
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});
}
if($('#flags-select'))$('#flags-select').addEventListener('change',e=>table($('#flag-table'),['Outcome','Records'],Object.entries(data[e.target.value]),'Selected report outcomes'));
if($('#flag-table'))table($('#flag-table'),['Outcome','Records'],Object.entries(data.assignment_flags),'Selected report outcomes');
$$('[data-example]').forEach(b=>b.addEventListener('click',()=>{$$('[data-example]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));$('#example-text').textContent=b.dataset.example}));
