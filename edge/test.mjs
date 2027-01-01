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
test("All sources, conditional requests, dispatch coalescing, recovery and cache",async t=>{
  const old=global.fetch;t.after(()=>global.fetch=old);
  const map=new Map(),env={GH_TOKEN:"mock-only"};
  const db={transaction:async f=>f(db),get:async k=>structuredClone(map.get(k)),put:async(k,v)=>map.set(k,structuredClone(v)),delete:async k=>map.delete(k)};
  const urls=new Map();
  for(const x of source.apps){
    const [name,c]=Object.entries(catalog).find(([,c])=>c.section==="store"&&c.bundle===x.bundleIdentifier),v=x.versions[0];
    const a={name:v.downloadURL.split("/").pop(),digest:"sha256:"+v.sha256,id:1,size:v.size,browser_download_url:v.downloadURL,state:"uploaded"};
    const d={assets:[a]};
    urls.set(endpoint(name,c,"1.0"),c.channel==="preview"?[d]:d);
  }
  let posted=0,hit=0,busy=false,fail=false;
  const live=(await import("../docs/status.json",{with:{type:"json"}})).default;
  live.issues={};
  t.after(()=>{live.markers.LCSign=status.markers.LCSign;live.issues=status.issues});
  global.fetch=async(url,o)=>{
    assert.equal(o.redirect,"manual");
    assert.equal(Boolean(o.headers.Authorization),url.startsWith("https://api.github.com/"));
    if(url.endsWith("/dispatches")){assert.deepEqual(JSON.parse(o.body),{ref:"main"});posted++;return new Response(null,{status:204});}
    if(url===catalog.LocalDevVPN.pin.downloadURL)return new Response(null,{headers:{"content-length":String(catalog.LocalDevVPN.pin.size)}});
    if(url.includes("/actions/workflows/build.yml/")){
      if(o.headers["If-None-Match"]){hit++;return new Response(null,{status:304});}
      return Response.json({workflow_runs:[{id:999,event:"push",conclusion:"success",head_branch:"main"}]},{headers:{etag:"new"}});
    }
    if(url.includes("/runs?"))return fail?new Response("",{status:500}):Response.json({workflow_runs:busy?[{status:"queued"}]:[]});
    if(url.startsWith("https://raw.") && !url.includes("/RXTikTok/") || url.includes("sidestore.io/"))return new Response("",{status:404});
    if(url.endsWith("/main/source.json"))return Response.json({apps:[{version:"1.0"}]});
    if(o.headers["If-None-Match"]){hit++;return new Response(null,{status:304});}
    if(o.method==="HEAD") return new Response(null,{headers:{etag:"abc","last-modified":"Thu, 31 Dec 2026 05:15:00 GMT","content-length":"400"}});
    assert.ok(urls.has(url),url);
    return Response.json(urls.get(url),{headers:{etag:"v1"}});
  };
  await tick(db,env,now);
  let state=await db.get("monitor");
  assert.deepEqual(state.failed,[]);
  assert.equal(state.records.LocalDevVPN.review,true);
  assert.equal(state.records.LocalDevVPN.sha,catalog.LocalDevVPN.pin.sha256);
  assert.deepEqual(state.pending,["LCSign"]);
  assert.equal(posted,1);
  live.markers.LCSign=state.records.LCSign.key;
  await tick(db,env,now+60000);
  assert.equal(hit,source.apps.length);
  assert.deepEqual((await db.get("monitor")).pending,[]);
  assert.equal(posted,1);
  state=await db.get("monitor");
  for(const n of ["Jinsb","Samae"]) state.records[n].sha="a".repeat(64);
  state.sent=now+235000; // A metadata dispatch must not delay a new binary.
  busy=true;
  await cycle(state,env,now+240000);assert.equal(posted,1);
  busy=false;
  await cycle(state,env,now+300000);assert.equal(posted,2);
  await cycle(state,env,now+360000);assert.equal(posted,2);
  const savedIssues=live.issues;
  live.issues={Samae:"permission change"};
  const retry=await db.get("monitor");
  retry.records.Samae.sha="c".repeat(64);
  retry.key=retry.records.Samae.key;
  retry.attempts=4;
  retry.next=now+9999999;
  await cycle(retry,env,now+480000);
  assert.equal(posted,3);
  live.issues=savedIssues;
  const bad=await db.get("monitor");
  bad.records.Jinsb.sha="b".repeat(64);
  await db.put("monitor",bad);
  fail=true;
  await assert.rejects(tick(db,env,now+420000));
  const response=async p=>(await serve(new Request("https://example.org/"+p),db)).json();
  assert.deepEqual(await response("source.json"),source);
  const publicState=await response("status");
  assert.equal(publicState.error,true);
  assert.equal(publicState.history[1].successful,source.apps.length);
  assert.deepEqual(publicState.history.map(x=>x.result),["failed","ok","ok"]);
  assert.equal(publicState.history[1].scheduled-publicState.history[2].scheduled,60000);
  assert.equal(publicState.records,undefined);
  assert.ok(!JSON.stringify(publicState).includes("mock-only"));
});

import {compose} from "./arabic.mjs";
import {ready,edit,followUp} from "./worker.mjs";
test("only accurate Arabic copy is released and only for the matching file",async t=>{
  const ai=(...xs)=>({run:async()=>({response:xs.shift()})});
  const text="• عولج خلل في عرض أسماء التطبيقات.";
  assert.equal(await compose(ai(text,"PASS"),"app","1","Fixed labels"),text);
  await assert.rejects(compose(ai(text,"REJECT"),"app","1","Fixed labels"),/audit/);
  await assert.rejects(compose(ai("• رابط https://example.net"),"app","1","hi"),/format/);
  assert.equal(await compose(ai(),"app","1",""),null);
  const a=source.apps.find(x=>x.name==="Samae"),v=a.versions[0],n=a.name;
  const old=global.fetch;
  const cache=new Map();
  const db={get:async k=>structuredClone(cache.get(k)),put:async(k,v)=>cache.set(k,structuredClone(v))};
  const url=v.downloadURL, sha="f".repeat(64);
  const item={browser_download_url:url,digest:"sha256:"+sha,name:url.split("/").at(-1),state:"uploaded",size:22};
  await db.put("monitor",{records:{[n]:{sha,url}},failed:[],pending:[]});
  let send=0;
  global.fetch=async (path,opts)=>{
    if(path.includes("/runs?"))return Response.json({workflow_runs:[]});
    if(path.endsWith("/dispatches")){send++;return new Response(null,{status:204})}
    return Response.json({tag_name:url.split("/").at(-2),body:"Fixed labels",assets:[item]});
  };
  const env={AI:ai(text,"PASS"),GH_TOKEN:"test"};
  const doc=(await import("../docs/source.json",{with:{type:"json"}})).default;
  const current=doc.apps.find(x=>x.name===n).versions[0], original={...current};
  t.after(()=>{global.fetch=old;Object.assign(current,original)});
  await edit(db,env,now);
  const jobs=await db.get("writing");
  assert.equal(ready(jobs)[n].notes,text);
  assert.deepEqual(ready({test:{...jobs[n],result:"audit"}}),{});
  current.localizedDescription="ملاحظات هذا الإصدار قيد المراجعة.";
  await followUp(db,env,now);
  assert.equal(send,0);
  current.sha256=sha;
  await followUp(db,env,now);
  await followUp(db,env,now+60000);
  assert.equal(send,1);
  await db.put("writing",{});
  await edit(db,{...env,AI:{run:async()=>{throw Error("quota limit")}}},now);
  assert.equal((await db.get("writing"))[n].result,"limit");
  assert.deepEqual(ready(await db.get("writing")),{});
});

test("respring is not a device reboot",async()=>{
  const draft=notes=>({run:async(_,o)=>({response:o.messages[0].content.startsWith("راجع")?"PASS":notes})});
  await assert.rejects(compose(draft("• أُصلح خلل يعيد تشغيل الجهاز."),"app","1","Fixed respring"),/terminology/);
  assert.match(await compose(draft("• أُصلح خلل يعيد تشغيل واجهة النظام."),"app","1","Fixed respring"),/واجهة النظام/);
});

test("truncated output cannot be used as a release note",async()=>{
  await assert.rejects(compose({run:async()=>({response:"• أضيف خيار جديد،"})},"x","1","New feature"),/length/);
  assert.deepEqual(ready({x:{notes:"• أضيف خيار جديد،",url:"test",revision:2,result:"verified"}}),{});
});

test("a tested phone does not imply a requirement or a guarantee",async()=>{
  for(const response of ["• قبل التحديث تأكد من أن الجهاز يدعم iOS 27.0.1.","• يضمن التحديث عمل الميزة."]){
    await assert.rejects(compose({run:async()=>({response})},"app","1","Tested on iPhone 11 / iOS 27.0.1."),/audit/);
  }
  assert.deepEqual(ready({x:{notes:"• تحسينات موثّقة.",sample:true,url:"test",revision:2,result:"verified"}}),{});
});

import {feedDigest} from "./worker.mjs";
test("a rename on an unchanged release invalidates the feed fingerprint",async()=>{
  const c=catalog["Cyanide Terminus"];
  const x={bundleIdentifier:c.bundle,name:"Old",versions:[{version:"1.0"}]};
  const digest=()=>feedDigest({apps:[x]},c);
  const before=await digest();
  x.name="New";
  assert.notEqual(await digest(),before);
  x.bundleIdentifier="different";
  await assert.rejects(digest(),/identity/);
});

import {pending} from "./worker.mjs";
test("retry transient publisher errors for unchanged files without overriding release review",()=>{
  const v=source.apps.find(a=>a.bundleIdentifier===catalog.Jinsb.bundle).versions[0];
  const records={Jinsb:{sha:v.sha256,size:v.size,url:v.downloadURL}};
  assert.deepEqual(pending(records,source,{issues:{Jinsb:"check failed"}}),["Jinsb"]);
  assert.deepEqual(pending(records,source,{issues:{Jinsb:"older release"}}),[]);
  assert.deepEqual(pending(records,source,{issues:{}}),[]);
});
