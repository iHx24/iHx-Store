import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import {asset,endpoint,cycle,tick,serve} from "./worker.mjs";
const read=p=>JSON.parse(fs.readFileSync(p));
const catalog=read("catalog.json"),source=read("docs/source.json"),status=read("docs/status.json");
const now=Date.parse("2026-12-31T05:20Z");
test("Riyadh missed, queued, failed, completed and rollover",()=>{
  const ctx={};vm.runInNewContext(fs.readFileSync("docs/health221.js","utf8"),ctx);
  const run={event:"schedule",created_at:"2026-12-31T05:15:00Z",status:"queued"};
  assert.match(ctx.slotInfo(now,[]).label,/لم يُسجَّل/);
  assert.match(ctx.slotInfo(now,[run]).label,/الانتظار/);
  run.status="completed";run.conclusion="failure";
  assert.match(ctx.slotInfo(now,[run]).label,/لم ينجح/);
  run.conclusion="success";
  assert.equal(ctx.slotInfo(now,[run]).next,Date.parse("2026-12-31T17:15Z"));
  assert.ok(ctx.slotInfo(Date.parse("2027-01-01T05:20Z"),[run]).label);
});
test("do not switch channels or accept multiple assets",()=>{
  assert.throws(()=>asset(catalog.Jinsb,{prerelease:true}));
  assert.throws(()=>asset(catalog.Jinsb,{assets:[{name:"jinsb.ipa"},{name:"jinsb.ipa"}]}));
  assert.throws(()=>endpoint("RXTikTok",catalog.RXTikTok,"../latest"));
  assert.equal(endpoint("LCSign"),source.apps.find(a=>a.name==="LCSign").versions[0].downloadURL);
  assert.match(endpoint("SideStore",catalog.SideStore),/latest$/);
});
test("13 sources, conditional requests, dispatch coalescing, recovery and cache",async t=>{
  const old=global.fetch;t.after(()=>global.fetch=old);
  const map=new Map(),env={GH_TOKEN:"mock-only"};
  const db={transaction:async f=>f(db),get:async k=>structuredClone(map.get(k)),put:async(k,v)=>map.set(k,structuredClone(v)),delete:async k=>map.delete(k)};
  const urls=new Map();
  for(const x of source.apps){
    const c=catalog[x.name],v=x.versions[0];
    const a={name:v.downloadURL.split("/").pop(),digest:"sha256:"+v.sha256,id:1,size:v.size,browser_download_url:v.downloadURL,state:"uploaded"};
    const d={assets:[a]};
    urls.set(endpoint(x.name,c,"1.0"),c.channel==="preview"?[d]:d);
  }
  let posted=0,hit=0,busy=false,fail=false;
  const live=(await import("../docs/status.json",{with:{type:"json"}})).default;
  t.after(()=>{live.markers.LCSign=status.markers.LCSign});
  global.fetch=async(url,o)=>{
    assert.equal(o.redirect,"manual");
    assert.equal(Boolean(o.headers.Authorization),url.startsWith("https://api.github.com/"));
    if(url.endsWith("/dispatches")){assert.deepEqual(JSON.parse(o.body),{ref:"main"});posted++;return new Response(null,{status:204});}
    if(url.includes("/runs?"))return fail?new Response("",{status:500}):Response.json({workflow_runs:busy?[{status:"queued"}]:[]});
    if(url.endsWith("/main/source.json"))return Response.json({apps:[{version:"1.0"}]});
    if(o.headers["If-None-Match"]){hit++;return new Response(null,{status:304});}
    if(o.method==="HEAD") return new Response(null,{headers:{etag:"abc","last-modified":"Thu, 31 Dec 2026 05:15:00 GMT","content-length":"400"}});
    assert.ok(urls.has(url),url);
    return Response.json(urls.get(url),{headers:{etag:"v1"}});
  };
  await tick(db,env,now);
  let state=await db.get("monitor");
  assert.deepEqual(state.failed,[]);
  assert.deepEqual(state.pending,["LCSign"]);
  assert.equal(posted,1);
  live.markers.LCSign=state.records.LCSign.key;
  await tick(db,env,now+60000);
  assert.equal(hit,13);
  assert.deepEqual((await db.get("monitor")).pending,[]);
  assert.equal(posted,1);
  state=await db.get("monitor");
  for(const n of ["Jinsb","Samae"]) state.records[n].sha="a".repeat(64);
  busy=true;
  await cycle(state,env,now+240000);assert.equal(posted,1);
  busy=false;
  await cycle(state,env,now+300000);assert.equal(posted,2);
  await cycle(state,env,now+360000);assert.equal(posted,2);
  const bad=await db.get("monitor");
  bad.records.Jinsb.sha="b".repeat(64);
  await db.put("monitor",bad);
  fail=true;
  await assert.rejects(tick(db,env,now+420000));
  const response=async p=>(await serve(new Request("https://example.org/"+p),db)).json();
  assert.deepEqual(await response("source.json"),source);
  const publicState=await response("status");
  assert.equal(publicState.error,true);
  assert.equal(publicState.history[1].successful,13);
  assert.deepEqual(publicState.history.map(x=>x.result),["failed","ok","ok"]);
  assert.equal(publicState.history[1].scheduled-publicState.history[2].scheduled,60000);
  assert.equal(publicState.records,undefined);
  assert.ok(!JSON.stringify(publicState).includes("mock-only"));
});
