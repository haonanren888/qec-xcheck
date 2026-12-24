"""Self-contained audit report. All variable text is assigned via textContent."""
from __future__ import annotations

import json


def render(report):
    payload = json.dumps(report, sort_keys=True, ensure_ascii=True).replace("<", r"\u003c")
    return PAGE.replace("@@REPORT@@", payload)


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Recovery audit · qec-xcheck</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#172c35;background:#f3f5f4;font:15px/1.48 system-ui,sans-serif}
main,header>div{max-width:1120px;margin:auto;padding:0 24px}header{background:#112e36;color:white}
header>div,.bar,.controls,.legend{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px}
header>div{padding-block:17px}.brand{font-weight:720;font-size:19px;letter-spacing:-.65px}.brand i{color:#7fe4c1;font-style:normal;margin-right:9px}
header small{color:#b9d5d3;letter-spacing:1px}main{padding-block:30px}h1,h2,p{margin:0}h1{font-size:clamp(22px,3vw,33px);letter-spacing:-1px;line-height:1.2;margin:10px 0}
h2{font-size:17px;letter-spacing:-.35px}small,.k{font-size:11px;font-weight:700;letter-spacing:1.1px;text-transform:uppercase;color:#516970}
button,select{font:inherit;border:1px solid #cdd7d7;background:#fff;color:#173940;border-radius:7px;min-height:38px;padding:7px 12px;cursor:pointer}
button:hover,button:focus-visible,select:focus-visible{border-color:#157b73;outline:2px solid #9ad7d0;outline-offset:1px}
button:disabled{opacity:.5;cursor:default}.primary{background:#165852;color:white;border-color:#165852}
.controls{gap:8px;justify-content:flex-start}.pill{display:inline-block;font:bold 12px ui-monospace,monospace;letter-spacing:1px;padding:5px 9px;border-radius:5px;background:#f9e6b1;color:#735208}
.FAIL .pill,.flag{background:#ffdfd7;color:#982f16}.PASS .pill{background:#cdf3e3;color:#066347}
.dim,p{color:#526970}.metrics{display:flex;flex-wrap:wrap;gap:20px 42px;margin:22px 0}.metrics b{font-size:22px;margin-right:6px}
.panel{background:white;border:1px solid #dbe2e2;border-radius:13px;padding:20px;min-width:0}
.layout{display:grid;grid-template-columns:250px minmax(0,1fr);gap:16px}.scroll{max-height:396px;overflow:auto;padding:3px 4px}
.item{width:100%;display:flex;gap:6px;align-items:center;justify-content:space-between;margin:5px 0;font:15px ui-monospace,monospace;border:1px solid transparent;border-bottom-color:#edf1f0}
.item span:first-child{overflow-wrap:anywhere;text-align:left}.item[aria-pressed="true"]{background:#e1f2f0;border-color:#45928b;color:#11453e}
.badge{border-radius:4px;padding:3px 6px;font:600 11px system-ui}.frame{overflow:auto;margin:19px 0 14px;padding:4px 3px}
.grid{display:grid;gap:6px;width:max-content;min-width:100%;align-items:stretch}
.cell{font:600 16px ui-monospace,monospace;text-align:center;min-height:40px;padding:9px 3px;border-radius:7px;background:#f0f4f4;border:1px solid transparent}
.cell.on{background:#d9eeea;color:#0c534c}.cell.err{background:#ffdfd7;color:#942411;border:1px dashed #d36143}
.cell.pick{outline:2px solid #18726a;outline-offset:1px}.cell.step{font:600 12px system-ui;background:white;border-color:#d1dada}
.rowname{align-self:center;color:#425c63;font-size:13px}.mono,code,pre{font:14px/1.5 ui-monospace,monospace;overflow-wrap:anywhere;white-space:pre-wrap}
.inspector{background:#f3f7f6;padding:13px 16px;border-radius:8px;margin-bottom:17px}.inspector div{margin-top:4px}
.legend{justify-content:flex-start;gap:7px;font-size:12px;color:#526970}.legend i{width:11px;height:11px;background:#d9eeea;border-radius:3px}
.legend i:last-of-type{background:#ffdfd7;border:1px dashed #bb4c35;margin-left:12px}
.result{margin-top:17px;border-left:3px solid #1d796f;padding:7px 13px}.result.bad{border-color:#ca563a}
footer{padding:20px 0;font-size:13px;color:#506971}summary{cursor:pointer;font-weight:600}details{margin:15px 0}pre{padding:16px;background:white;border-radius:9px}
[hidden]{display:none!important}@media(max-width:720px){.layout{grid-template-columns:minmax(0,1fr)}.scroll{max-height:132px}.panel{padding:14px}main,header>div{padding-inline:15px}.metrics{gap:7px 13px}.metrics b{font-size:18px}main{padding-top:20px}.metrics div{font-size:13px}}
</style></head>
<body><header><div><span class="brand"><i>▦</i>qec-xcheck</span><small id="version">Offline audit</small></div></header>
<main><div class="bar"><div><span class="pill" id="status"></span><h1 id="title">Recovery audit</h1></div>
<div class="controls"><button id="input">Save input</button><button id="report" class="primary">Save report ↓</button></div></div>
<p id="scope"></p><div id="metrics" class="metrics"></div>
<div id="lab" class="layout" hidden>
<section class="panel"><h2>Observed records</h2><p style="margin:6px 0 12px;font-size:13px">Select a bit string to replay.</p>
<div class="scroll" id="records"></div></section>
<section class="panel"><div class="bar"><h2>Measurement timeline</h2>
<div class="controls"><button id="back" aria-label="Previous step">←</button><span id="counter" class="mono"></span><button id="next" aria-label="Next step">→</button></div></div>
<div class="frame"><div class="grid" id="grid"></div></div><div class="legend"><i></i>Bit 1<i></i>Flipped readout</div>
<div id="detail" class="inspector" style="margin-top:15px" aria-live="polite"></div>
<h2>Required recoveries</h2><div id="answer" aria-live="polite"></div></section></div>
<footer><b>Scope</b> · Zero initial error. At most one X before the first check or one flipped readout. No gate faults, evolution or decoder assumption. Site and step indices start at 0. Bit 0 is on the left.
<details><summary>Replay &amp; evidence</summary><p>Save both files to the same folder. Run with the exact engine version shown above.</p>
<pre id="cmd">qec-xcheck audit-plan plan.json --verify report.json</pre><div id="digest" class="mono"></div><pre id="plan"></pre></details>
<small>Local file · No telemetry</small></footer>
<noscript>Enable local JavaScript to inspect the embedded report. Use the CLI for verification.</noscript></main>
<script type="application/json" id="payload">@@REPORT@@</script>
<script>
"use strict";
const $=id=>document.getElementById(id), r=JSON.parse($("payload").textContent), p=r.input, all=r.histories;
function add(el,tag,text,cls=""){const x=document.createElement(tag);x.textContent=text;x.className=cls;el.append(x);return x}
function save(obj,name){const url=URL.createObjectURL(new Blob([JSON.stringify(obj,null,2)+"\n"],{type:"application/json"}));
const a=document.createElement("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1500)}
document.body.className=r.status;$("status").textContent=r.status;$("version").textContent="Offline audit  /  "+r.engine;
$("title").textContent=r.reason;$("input").onclick=()=>save(p,"plan.json");$("input").disabled=!p;$("report").onclick=()=>save(r,"report.json");
$("digest").textContent=p?"Input SHA-256  "+r.input_sha256:"No valid input to replay. Supply a complete plan.";
$("plan").textContent=p?JSON.stringify(p,null,2):"";$("cmd").hidden=!p;
$("scope").textContent=r.status==="UNKNOWN"?"No verdict. Supply complete evidence and run the audit again.":"Check whether one recovery can serve every history behind the same record.";
if(all.length){
const groups=new Map(),bad=new Set(r.conflicts.map(([i])=>all[i].observed)),wrong=new Set(all.filter(h=>h.valid===false).map(h=>h.observed));
const flagged=new Set([...bad,...wrong]);
if(p.recovery)$("scope").textContent="Each supplied recovery is checked against every history producing the selected record.";
for(const h of all){if(!groups.has(h.observed))groups.set(h.observed,[]);groups.get(h.observed).push(h)}
for(const [v,k] of [[p.checks[0].length,"sites"],[p.schedule.length,"steps"],[all.length,"histories"],[groups.size,"records"],[flagged.size,p.recovery?"flagged records":"conflicts"]]){
const d=add($("metrics"),"div","");add(d,"b",v);add(d,"span",v===1?k.replace(/ies$/,"y").replace(/s$/,""):k,"dim")}
$("lab").hidden=false;
let key,t=0;const nodes=new Map(),n=p.schedule.length;
function view(step){
t=step;const rows=groups.get(key),grid=$("grid"),ans=$("answer"),box=$("detail");grid.replaceChildren();ans.replaceChildren();box.replaceChildren();
$("counter").textContent=(t+1)+" / "+n;$("back").disabled=t===0;$("next").disabled=t===n-1;
grid.style.gridTemplateColumns="86px repeat("+n+",minmax(50px,1fr))";
add(grid,"span","Check","rowname");
function cell(v,i,kind,btn){const x=add(grid,btn?"button":"div",v,"cell "+kind+(t===i?" pick":""));if(btn){x.onclick=()=>view(i);x.setAttribute("aria-label","Step "+i+", check "+p.schedule[i]);x.setAttribute("aria-pressed",i===t)}return x}
p.schedule.forEach((c,i)=>cell("Z"+c,i,"step",true));
add(grid,"span","Reported","rowname");[...key].forEach((v,i)=>cell(v,i,v==="1"?"on":""));
for(const h of rows){add(grid,"span",h.event,"rowname");[...h.ideal].forEach((v,i)=>cell(v,i,i===h.read?"err":v==="1"?"on":""))}
const chosen=grid.querySelector("button.pick");const frame=grid.parentNode;
frame.scrollLeft=Math.max(0,chosen.getBoundingClientRect().left-frame.getBoundingClientRect().left+frame.scrollLeft-frame.clientWidth/2);
add(box,"b","Step "+t+" · Z"+p.schedule[t]+" · parity "+p.checks[p.schedule[t]]);
for(const h of rows)add(box,"div",h.event+"   "+h.ideal[t]+" → "+key[t]+(t===h.read?"  flipped":"  unchanged"),"mono");
for(const h of rows){let d=add(ans,"div","","result"+((bad.has(key)||h.valid===false)?" bad":""));add(d,"b",h.event);add(d,"div","Data "+h.data+"   →   X "+h.recovery,"mono");if(p.recovery)add(d,"div","Supplied X "+h.proposed+(h.valid?"  · valid":"  · invalid"),"mono")}
add(ans,"p",bad.has(key)?"No common correction exists for this record." :wrong.has(key)?"The supplied mask leaves an unacceptable residual.":"All listed histories admit the same recovery.").style.marginTop="14px";
if(p.x_generators.length)add(ans,"p","Corrections are representatives modulo the declared X generators.");
}
for(const k of [...groups.keys()].sort((a,b)=>Number(flagged.has(b))-Number(flagged.has(a))||a.localeCompare(b))){
let btn=add($("records"),"button","","item");nodes.set(k,btn);add(btn,"span",k);add(btn,"span",bad.has(k)?"Conflict":wrong.has(k)?"Invalid":groups.get(k).length+"×","badge"+(flagged.has(k)?" flag":""));
btn.onclick=()=>{key=k;for(let [s,x] of nodes)x.setAttribute("aria-pressed",s===k);view(groups.get(k).find(h=>h.read!==null)?.read??0)}}
$("back").onclick=()=>view(Math.max(0,t-1));$("next").onclick=()=>view(Math.min(n-1,t+1));nodes.values().next().value.click();
}
</script></body></html>"""
