// Observation only. Only the existing GitHub workflow can approve and publish.
import catalog from "../catalog.json" with { type: "json" };
import approved from "../docs/source.json" with {type:"json"};
const publisherURL=approved.apps.find(a=>a.name==="LCSign").versions[0].downloadURL;
const api = "https://api.github.com/repos/";
const repo = "iHx24/iHx-Store";
const raw = "https://raw.githubusercontent.com/";
import report from "../docs/status.json" with {type:"json"};
const apps = Object.entries(catalog).filter(([,c]) => c.section === "store");
const origin = "https://ihx24.github.io";
const limit = 1024 * 1024;

export function endpoint(name,c,tag) {
  if (c?.provider==="pinned") return api+c.repo+"/actions/workflows/build.yml/runs?branch=main&event=push&status=success&per_page=1";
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
  if(c.provider==="pinned"){
    const p=c.pin;
    const head=await query(p.downloadURL,env,{method:"HEAD"});
    const length=head.headers.get("Content-Length");
    if(length && !head.headers.has("Content-Encoding") && Number(length)!==p.size)throw Error("size");
    const r=await query(url,env,{},old?.endpoint===url?old.etag:null);
    if(r.status===304)return old;
    const run=(await r.json()).workflow_runs[0];
    if(!run || run.event!=="push" || run.conclusion!=="success" || run.head_branch!=="main")throw Error("channel");
    return {key:p.sha256,url:p.downloadURL,sha:p.sha256,size:p.size,endpoint:url,etag:r.headers.get("etag"),
      upstreamRun:run.id,review:run.id!==c.run};
  }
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
    const v = source.apps.find(x=>x.bundleIdentifier===c.bundle)?.versions[0];
    if (!v) throw Error("unknown catalog");
    // A failed publisher check needs reconciliation even for an unchanged binary.
    if (status.issues?.[name]==="check failed") {out.push(name);continue;}
    if (name==="LCSign" ? status.markers.LCSign!==item.key :
      v.sha256!==item.sha || v.size!==item.size || v.downloadURL!==item.url) out.push(name);
  }
  return out;
}

function reason(e) {
  return /^(HTTP [0-9]{3}|channel|no-etag|no-date|no-size|asset|size|publisher|repository|tag|source|unknown catalog)$/.test(e.message)
    ? e.message : ["AbortError","TimeoutError","TypeError","SyntaxError","RangeError"].includes(e.name)?e.name:"other";
}

const appKey=a=>apps.find(([,c])=>c.bundle===a.bundleIdentifier)?.[0];

// Same ordered fields as dual.overlay. Ignore unrelated apps and old versions.
export async function feedDigest(doc,c){
  const list=doc.apps.filter(x=>x.bundleIdentifier===c.bundle);
  if(list.length!==1)throw Error("identity");
  const x=list[0],w=x.versions?.[0]??x;
  const data=JSON.stringify([x.name,x.developerName,x.iconURL,x.tintColor,x.headerURL,
    x.screenshotURLs,x.screenshots,x.subtitle,x.localizedDescription,w.version,w.buildVersion,
    w.downloadURL,w.size,w.sha256,w.minOSVersion,w.maxOSVersion,w.localizedDescription]);
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(data))),
    b=>b.toString(16).padStart(2,"0")).join("");
}

async function observeFeeds(state,env){
  const cache=state.feedCache||={};
  const changed={},errors={},seen=[];
  const feeds=apps.filter(([,c])=>c.provider==="github"&&c.feed!==null);
  for(let i=0;i<feeds.length;i+=4){
    await Promise.all(feeds.slice(i,i+4).map(async ([n,c])=>{
      const base=raw+c.repo+"/";
      const url=c.feed??base+"main/source.json";
      try {
        if(!url.startsWith(base)&&url!=="https://sidestore.io/apps-v2.json/") throw Error("feed");
        const old=cache[n]?.url===url?cache[n]:null;
        const r=await query(url,{}, {},old?.etag);
        if(r.status!==304){
          const body=await r.arrayBuffer();
          if(body.byteLength>limit)throw Error("size");
          const digest=await feedDigest(JSON.parse(new TextDecoder().decode(body)),c);
          cache[n]={url,digest,etag:r.headers.get("etag")};
        }
        seen.push(n);
        if(cache[n].digest!==report.feeds?.[n]?.digest)changed[n]=cache[n].digest;
      } catch(e){
        if(c.feed||cache[n])errors[n]=reason(e);
      }
    }));
  }
  state.feeds={checked:seen.sort(),errors,changed:Object.keys(changed).sort()};
  return changed;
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
  // Workers Builds publishes both files atomically with the production branch.
  const s=approved, d=report;
  if (s.identifier!=="io.github.ihx24.ihxstore" || s.apps.length!==apps.length ||
      !apps.every(([n,c])=>s.apps.some(a=>a.bundleIdentifier===c.bundle &&
        /^[a-f0-9]{64}$/.test(a.versions[0].sha256)))) throw Error("source");

  const changed=await observeFeeds(state,env);
  state.pending=[...new Set([...pending(records,s,d),...Object.keys(changed).sort()])];
  // A previously paused release must get a fresh attempt after the policy change.
  const key=state.pending.map(n=>changed[n] ? n+":"+changed[n]+":"+records[n]?.key : ["check failed","permission change"].includes(d.issues[n]) ? "retry:"+records[n].key : records[n].key).join(",");
  if (!key) {state.attempts=0;state.key="";return;}
  if (key!==state.key) {state.attempts=0;state.key=key;state.next=0;}
  // Back off repeated work, never make a newly observed binary wait for a metadata retry.
  const binaries=pending(records,s,{markers:d.markers}).map(n=>n+":"+records[n].key);
  const fresh=binaries.some(id=>!state.dispatchedBinaries?.includes(id));
  if (!fresh && (state.next>now || (state.sent && now-state.sent<180000))) return;
  const path=api+repo+"/actions/workflows/sync.yml/";
  const runs=await (await query(path+"runs?branch=main&per_page=5",env)).json();
  if (runs.workflow_runs.some(x=>x.status!=="completed")) return;
  const paused=!Object.keys(changed).length && state.pending.every(n=>["bundle mismatch","reused version","older release","version review"].includes(d.issues[n]));
  if (paused && state.attempts) return;
  if (state.attempts>=4) return; // next full scheduled reconciliation still runs
  await query(path+"dispatches",env,{method:"POST",body:JSON.stringify({ref:"main"})});
  state.dispatchedBinaries=binaries;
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
    state.history=[{scheduled,started:now,finished:Date.now(),result,feeds:state.checked===now?state.feeds?.checked.length:0,successful:state.checked===now?apps.length-state.failed.length:0},...(state.history||[])].slice(0,30);
    await storage.transaction(async tx=>{
      if(await tx.get("lease")!==now+90000) return;
      await tx.put("monitor",state);
      await tx.delete("lease");
    });
  }
}

export async function serve(req,storage) {
  const path=new URL(req.url).pathname;
  const headers={"Access-Control-Allow-Origin":origin,"Cache-Control":"no-store",
    "Content-Type":"application/json; charset=utf-8","X-Content-Type-Options":"nosniff"};
  if(path==="/notes") {
    const jobs=await storage.get("writing")||{};
    return Response.json(ready(jobs),{headers});
  }
  if(path==="/status") {
    const {checked,failed,failures,problem,pending,sent,error,retry,history,feeds}=await storage.get("monitor")||{};
    const drafts=await storage.get("writing")||{};
    const editor=Object.fromEntries(Object.entries(drafts).map(([n,j])=>[n,[j.result,j.attempts,j.notes?.length||0]]));
    const records=(await storage.get("monitor"))?.records||{};
    const mirrors=Object.fromEntries(apps.filter(([,c])=>c.provider==="pinned").map(([n,c])=>[n,
      {publishedRun:c.run,latestRun:records[n]?.upstreamRun,review:records[n]?.review}]));
    return Response.json({mirrors,editor,checked,failed,failures,problem,pending,sent,error,retry,history,feeds},{headers});
  }
  if(path!=="/source.json") return new Response(null,{status:404});
  return Response.json(approved,{headers});
}

import {compose,placeholder} from "./arabic.mjs";

// One bounded task per tick, after the release check has finished. No public AI endpoint.
export async function edit(storage,env,now=Date.now()){
  if(!env.AI||!env.GH_TOKEN)return;
  const state=await storage.get("monitor");
  if(!state?.records)return;
  const jobs=await storage.get("writing")||{};
  const candidates=[];
  for(const a of approved.apps){
    const n=appKey(a), v=a.versions[0], c=catalog[n], record=state.records[n];
    if(!record||c.provider!=="github"||state.failed?.includes(n))continue;
    const fresh=record.sha!==v.sha256;
    if(!fresh&&v.localizedDescription!==placeholder)continue;
    const id=record.sha;
    const current=!jobs[n]?.sample&&jobs[n]?.revision===2&&jobs[n].id===id&&jobs[n].url===record.url?jobs[n]:{id,attempts:0,revision:2};
    if(current.notes&&!/[.!؟]$/u.test(current.notes)){delete current.notes;current.result="length";current.next=0;}
    if(current.notes||current.attempts>=3||current.next>now)continue;
    candidates.push({n,c,record,job:current});
  }
  const task=candidates.sort((a,b)=>a.job.attempts-b.job.attempts)[0];
  if(!task)return;
  const {n,c,record,job}=task;
  jobs[n]=job;
  job.url=record.url;
  job.next=now+[60000,180000,3600000][job.attempts++];
  job.result="editing";
  await storage.put("writing",jobs);
  try{
    const tag=decodeURIComponent(record.url.split("/").at(-2));
    if(!/^[A-Za-z0-9_.+-]+$/.test(tag))throw Error("tag");
    const rel=await (await query(api+c.repo+"/releases/tags/"+encodeURIComponent(tag),env)).json();
    const file=asset(c,c.channel==="preview"?[rel]:rel);
    if(file.sha!==job.id||file.url!==record.url||rel.tag_name!==tag)throw Error("asset");
    job.notes=await compose(env.AI,n,tag,rel.body,job.attempts);
    job.result=job.notes?"verified":"no-details";
    if(!job.notes)job.attempts=3;
  }catch(e){
    job.result=["format","terminology","audit","empty","length","tag","asset"].includes(e.message)?e.message:
      /limit|quota|neuron/i.test(e.message)?"limit":/model|inference|AI_|AiError/i.test(e.message)?"inference":reason(e);
  }
  await storage.put("writing",jobs);
}

export function ready(jobs){
  const drafts={};
  for(const [n,j] of Object.entries(jobs)){
    if(j.sample||j.revision!==2||(j.notes&&!/[.!؟]$/u.test(j.notes)))continue;
    const url=j.url;
    if(!url||!["verified","no-details"].includes(j.result))continue;
    drafts[n]={sha:j.id,url,notes:j.notes||"لم ينشر المطوّر تفاصيل التغييرات لهذا الإصدار."};
  }
  return drafts;
}

// Only retry metadata for the actual deployed version. New releases take priority.
export async function followUp(storage,env,now=Date.now()){
  const needs=approved.apps.filter(a=>a.versions[0].localizedDescription===placeholder);
  if(!needs.length||!env.GH_TOKEN)return;
  const state=await storage.get("monitor");
  if(!state||state.pending?.length||state.error)return;
  const drafts=ready(await storage.get("writing")||{});
  const ids=needs.filter(a=>drafts[appKey(a)]?.sha===a.versions[0].sha256&&
    drafts[appKey(a)].url===a.versions[0].downloadURL).map(a=>a.versions[0].sha256).join(",");
  if(!ids)return;
  const last=await storage.get("delivery");
  const attempts=last?.ids===ids?last.attempts:0;
  if(attempts>=3||last?.next>now)return;
  const path=api+repo+"/actions/workflows/sync.yml/";
  const runs=await (await query(path+"runs?branch=main&per_page=5",env)).json();
  if(runs.workflow_runs.some(x=>x.status!=="completed"))return;
  await query(path+"dispatches",env,{method:"POST",body:JSON.stringify({ref:"main"})});
  await storage.put("delivery",{ids,attempts:attempts+1,next:now+[3,10,30][attempts]*60000});
}
