"""Minimal built-in page, used only when the frontend/ folder is missing from the deployment."""

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Talent Market Scout</title>
<style>
:root{color-scheme:light dark;--bg:#fff;--fg:#1a1a1a;--mut:#666;--bd:#d8d8d8;--ac:#2f5bea}
@media(prefers-color-scheme:dark){:root{--bg:#111;--fg:#eee;--mut:#999;--bd:#333;--ac:#7c9bff}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}
main{max-width:760px;margin:0 auto;padding:24px 16px 64px}
textarea,input{width:100%;box-sizing:border-box;padding:10px;border:1px solid var(--bd);border-radius:8px;background:transparent;color:inherit;font:inherit}
button{margin-top:10px;padding:10px 18px;border:0;border-radius:8px;background:var(--ac);color:#fff;font:inherit;cursor:pointer}
button:disabled{opacity:.5}
#log{color:var(--mut);font-size:14px;margin:12px 0}
pre{white-space:pre-wrap;word-wrap:break-word;border:1px solid var(--bd);border-radius:8px;padding:14px}
label{display:block;margin:10px 0 4px}
.err{color:#d33}
</style></head><body><main>
<h1>Talent Market Scout</h1>
<p style="color:var(--mut)">Describe the role and location, for example: Data analyst in Bangalore, India.</p>
<textarea id="q" rows="3" placeholder="Data analyst in Bangalore, India"></textarea>
<button id="go">Run scout</button>
<div id="log"></div><div id="ui"></div><pre id="out" hidden></pre>
<script>
const $=id=>document.getElementById(id);let tid=null,busy=false;
const log=(t,e)=>{$("log").textContent=t;$("log").className=e?"err":""};
async function stream(url,body){
  busy=true;$("go").disabled=true;$("ui").innerHTML="";
  try{
    const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    if(!r.ok){let m=r.status;try{m=(await r.json()).detail||m}catch(_){}throw new Error(m)}
    const rd=r.body.getReader(),dec=new TextDecoder();let buf="";
    for(;;){const {done,value}=await rd.read();if(done)break;buf+=dec.decode(value,{stream:true});
      let i;while((i=buf.indexOf("\n\n"))>=0){const raw=buf.slice(0,i);buf=buf.slice(i+2);
        const ev=(raw.match(/^event: (.*)$/m)||[])[1],dat=(raw.match(/^data: (.*)$/m)||[])[1];
        if(!dat)continue;handle(ev,JSON.parse(dat))}}
  }catch(e){log("Error: "+e.message,1)}
  busy=false;$("go").disabled=false;
}
function handle(ev,d){
  if(ev==="run")tid=d.thread_id;
  else if(ev==="step"||ev==="heartbeat")log(d.label);
  else if(ev==="error")log(d.message+" ("+d.error_type+")",1);
  else if(ev==="state")show(d);
}
function show(s){
  if(s.status==="complete"){log("Done.");$("out").hidden=false;$("out").textContent=s.brief_markdown;return}
  if(s.status!=="paused")return;
  const p=s.pause,ui=$("ui");
  if(p.kind==="clarification"){
    ui.innerHTML="<h3>A few questions</h3>";
    p.questions.forEach((q,i)=>{ui.insertAdjacentHTML("beforeend",`<label>${esc(q)}</label><input data-i="${i}">`)});
    const b=document.createElement("button");b.textContent="Continue";
    b.onclick=()=>stream(`/api/runs/${tid}/resume`,{answers:[...ui.querySelectorAll("input")].map(x=>x.value||"any")});
    ui.append(b);
  }else{
    ui.innerHTML="<h3>Search plan</h3><pre>"+esc(JSON.stringify(p.plan,null,2))+"</pre>";
    const b=document.createElement("button");b.textContent="Approve plan";
    b.onclick=()=>stream(`/api/runs/${tid}/resume`,{edits:(({country,...rest})=>rest)(p.plan)});ui.append(b);
  }
}
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
$("go").onclick=()=>{const t=$("q").value.trim();if(t.length<5||busy)return;$("out").hidden=true;log("Starting...");stream("/api/runs",{request:t})};
</script></main></body></html>"""
