// Observation only. Only the existing GitHub workflow can approve and publish.
import catalog from "../catalog.json" with { type: "json" };
import approved from "../docs/source.json" with {type:"json"};
const publisherURL=approved.apps.find(a=>a.name==="LCSign").versions[0].downloadURL;
const api = "https://api.github.com/repos/";
const repo = "iHx24/iHx-Store";
const raw = "https://raw.githubusercontent.com/";
const root = raw + repo + "/main/docs/";
const apps = Object.entries(catalog).filter(([,c]) => c.section === "store");
const origin = "https://ihx24.github.io";
const limit = 1024 * 1024;

export function endpoint(name,c,tag) {
  if (name === "LCSign") return publisherURL;
  if (!/^[\w.-]+\/[\w.-]+$/.test(c.repo)) throw Error("repository");
  if (name === "RXTikTok") {
    if (!tag) return raw + c.repo + "/main/source.json";
    if (!/^[0-9.]+$/.test(tag)) throw Error("tag");
    return api + c.repo + "/releases/tags/" + tag;
  }
  return api + c.repo + "/releases" + (c.channel === "preview" ? "?per_page=5" : "/latest");
}

async function query(url,env,opts={},etag) {
  const headers = {"User-Agent":"ihx-store-monitor"};
  if (url.startsWith(api)) headers.Authorization = "Bearer " + env.GH_TOKEN;
  if (opts.method==="POST") headers["Content-Type"]="application/json";
  if (etag) headers["If-None-Match"] = etag;
  const r = await fetch(url,{...opts,headers,redirect:"manual",signal:AbortSignal.timeout(6500)});
  if (r.status === 304 && etag) return r;
  if (!r.ok) {
    const e = Error("HTTP " + r.status);
    const delay = Number(r.headers.get("Retry-After"));
    if ([429,403].includes(r.status)) e.retry = Math.max(Date.now() + (delay || 60)*1000,
      r.headers.get("X-RateLimit-Remaining")==="0" ? Number(r.headers.get("X-RateLimit-Reset"))*1000 : 0);
    throw e;
  }
  if (opts.method !== "HEAD" && Number(r.headers.get("Content-Length")) > limit) throw Error("size");
  return r;
}

export function asset(c,data) {
  const release = c.channel === "preview" ? data.find(x=>!x.draft) : data;
  if (!release || release.draft || (release.prerelease && c.channel !== "preview")) throw Error("channel");
  const matching = release.assets.filter(x=>new RegExp("^(?:"+c.pattern+")$").test(x.name));
  const a = matching[0];
  if (matching.length !== 1 || a.state !== "uploaded" || !/^sha256:[a-f0-9]{64}$/.test(a.digest)
      || !a.browser_download_url.startsWith("https://github.com/"+c.repo+"/releases/download/")) throw Error("asset");
  return {key:[a.id,a.digest,a.size,a.updated_at,a.browser_download_url].join("|"),
    url:a.browser_download_url,sha:a.digest.slice(7),size:a.size};
}

async function probe(name,c,old,env) {
  let url = endpoint(name,c);
  if (name === "RXTikTok") {
    const doc = await (await query(url,env)).json();
    url = endpoint(name,c,doc.apps[0].version);
  }
  const head = name === "LCSign";
  if (head) {
    const hash=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(url));
    if (!url.startsWith("https://res.lcsignx.com/p/LCSign.ipa?sign=") ||
        Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,"0")).join("")!=="726f334872005d5a91c3f5e8eae5705fbb765d5d64d3c7e6109cd8201cfe0e48") throw Error("publisher");
  }
  const r = await query(url,env,head?{method:"HEAD"}:{},old?.endpoint===url && old.key ? old.etag : null);
  if (r.status===304) return old;
  const etag = r.headers.get("etag");
  if (head) {
    const modified = Date.parse(r.headers.get("last-modified"));
    const size = Number(r.headers.get("content-length"));
    if (!etag || !modified || !size) throw Error(!etag?"no-etag":!modified?"no-date":"no-size");
    const stamp = new Date(modified).toISOString().replace(".000Z","Z");
    const bytes = new TextEncoder().encode([etag,stamp,size].join("|"));
    const key = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),n=>n.toString(16).padStart(2,"0")).join("");
    return {key,etag,endpoint:url};
  }
  return {...asset(c,await r.json()),etag,endpoint:url};
}

export function pending(records,source,status) {
  const out = [];
  for (const [name,c] of apps) {
    const item = records[name];
    if (!item) continue;
    const v = source.apps.find(x=>x.bundleIdentifier===c.bundle && x.name===name)?.versions[0];
    if (!v) throw Error("unknown catalog");
    if (name==="LCSign" ? status.markers.LCSign!==item.key :
      v.sha256!==item.sha || v.size!==item.size || v.downloadURL!==item.url) out.push(name);
  }
  return out;
}

function reason(e) {
  return /^(HTTP [0-9]{3}|channel|no-etag|no-date|no-size|asset|size|publisher|repository|tag|source|unknown catalog)$/.test(e.message)
    ? e.message : ["AbortError","TimeoutError","TypeError","SyntaxError","RangeError"].includes(e.name)?e.name:"other";
}

export async function cycle(state,env,now) {
  const records = state.records ||= {};
  const failed = [];
  state.failures={};
  delete state.problem;
  if (state.retry > now) return;
  // Bound fan-out. Never forward an upstream URL or file to the write workflow.
  const due = apps;
  for (let i=0;i<due.length;i+=4) {
    await Promise.all(due.slice(i,i+4).map(async ([name,c])=>{
      try { records[name]=await probe(name,c,records[name],env); }
      catch(e) { failed.push(name); state.failures[name]=reason(e); if (e.retry) state.retry=Math.max(state.retry||0,e.retry); }
    }));
    if (state.retry>now) {state.failed=failed;return;}
  }
  state.failed=failed;
  state.checked=now;
  const [s,d] = await Promise.all(["source","status"].map(async file=>
    (await query(root+file+".json",env)).json()));
  if (s.identifier!=="io.github.ihx24.ihxstore" || s.apps.length!==apps.length ||
      !apps.every(([n,c])=>s.apps.some(a=>a.name===n && a.bundleIdentifier===c.bundle &&
        /^[a-f0-9]{64}$/.test(a.versions[0].sha256)))) throw Error("source");
  state.source=s;
  state.pending=pending(records,s,d);
  const key=state.pending.map(n=>records[n].key).join(",");
  if (!key) {state.attempts=0;state.key="";return;}
  if (key!==state.key) {state.attempts=0;state.key=key;state.next=0;}
  if (state.next>now || (state.sent && now-state.sent<180000)) return;
  const path=api+repo+"/actions/workflows/sync.yml/";
  const runs=await (await query(path+"runs?branch=main&per_page=5",env)).json();
  if (runs.workflow_runs.some(x=>x.status!=="completed")) return;
  const paused=state.pending.every(n=>["permission change","bundle mismatch","reused version","older release","version review"].includes(d.issues[n]));
  if (paused && state.attempts) return;
  if (state.attempts>=4) return; // next full scheduled reconciliation still runs
  await query(path+"dispatches",env,{method:"POST",body:JSON.stringify({ref:"main"})});
  state.sent=now;
  state.next=now+[3,10,30,90][state.attempts++]*60000;
}

export async function tick(storage,env,now=Date.now(),scheduled=now) {
  if (!env.GH_TOKEN) return;
  const acquired=await storage.transaction(async tx=>{
    if ((await tx.get("lease")||0)>now) return false;
    await tx.put("lease",now+90000);
    return true;
  });
  if(!acquired) return;
  const state=await storage.get("monitor") || {};
  let result="deferred";
  try {
    if (state.retry>now) return;
    await cycle(state,env,now);
    result=state.retry>now?"rate-limit":state.failed.length?"partial":"ok";
    state.error=result!=="ok";
    if (!state.error) delete state.retry;
  } catch(e) {
    result="failed";
    state.problem=reason(e);
    state.error=true;
    state.retry=e.retry || now+55000;
    throw Error("monitor cycle failed");
  } finally {
    state.history=[{scheduled,started:now,finished:Date.now(),result,successful:state.checked===now?apps.length-state.failed.length:0},...(state.history||[])].slice(0,30);
    const source=state.source;
    delete state.source;
    await storage.transaction(async tx=>{
      if(await tx.get("lease")!==now+90000) return;
      if(source) {
        const data=JSON.stringify(source);
        if(new TextEncoder().encode(data).length<=90000 && data!==await tx.get("source")) await tx.put("source",data);

      }
      await tx.put("monitor",state);
      await tx.delete("lease");
    });
  }
}

export async function serve(req,storage) {
  const path=new URL(req.url).pathname;
  const headers={"Access-Control-Allow-Origin":origin,"Cache-Control":"no-store",
    "Content-Type":"application/json; charset=utf-8","X-Content-Type-Options":"nosniff"};
  if(path==="/status") {
    const {checked,failed,failures,problem,pending,sent,error,retry,history}=await storage.get("monitor")||{};
    return Response.json({checked,failed,failures,problem,pending,sent,error,retry,history},{headers});
  }
  if(path!=="/source.json") return new Response(null,{status:404});
  const data=await storage.get("source");
  return data ? new Response(data,{headers}) : new Response(null,{status:503,headers});
}
