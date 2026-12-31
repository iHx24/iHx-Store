import {DurableObject} from "cloudflare:workers";
import {tick,serve} from "./worker.mjs";

export class Monitor extends DurableObject {
  async run(scheduled) { return tick(this.ctx.storage,this.env,Date.now(),scheduled); }
  async fetch(req) { return serve(req,this.ctx.storage); }
}

export default {
  async scheduled(event,env) {
    return env.MONITOR.getByName("production").run(event.scheduledTime);
  },
  async fetch(req,env) {
    const path=new URL(req.url).pathname;
    if(req.method!=="GET" || !["/status","/source.json"].includes(path))
      return new Response(null,{status:404});
    return env.MONITOR.getByName("production").fetch(req);
  }
};
