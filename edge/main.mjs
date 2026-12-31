import {DurableObject} from "cloudflare:workers";
import {tick,serve,edit,followUp} from "./worker.mjs";

export class Monitor extends DurableObject {
  async run(scheduled) { await tick(this.ctx.storage,this.env,Date.now(),scheduled);
    try { await followUp(this.ctx.storage,this.env); } catch { console.warn("Notes delivery deferred"); }
    try { await edit(this.ctx.storage,this.env); } catch { console.warn("Editorial retry deferred"); } }
  async fetch(req) { return serve(req,this.ctx.storage); }
}

export default {
  async scheduled(event,env) {
    return env.MONITOR.getByName("production").run(event.scheduledTime);
  },
  async fetch(req,env) {
    const path=new URL(req.url).pathname;
    if(req.method!=="GET" || !["/status","/source.json","/notes"].includes(path))
      return new Response(null,{status:404});
    return env.MONITOR.getByName("production").fetch(req);
  }
};
