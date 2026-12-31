"""Optional publisher metadata. Package identity and Arabic copy stay local."""
import hashlib
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CAT = json.loads(Path(__file__).with_name("catalog.json").read_text())
KEYS = {c["bundle"]: n for n,c in CAT.items() if c["section"] == "store"}
VISUAL = ("name","developerName","iconURL","tintColor","headerURL","screenshotURLs")
COMPAT = ("marketingVersion","minOSVersion","maxOSVersion")
jobs = {}


def key(a):
    return KEYS.get(a.get("bundleIdentifier"), a["name"])


def feed(c):
    if c["provider"] == "github":
        base = "https://raw.githubusercontent.com/" + c["repo"] + "/"
        url = c.get("feed", base+"main/source.json")
        if url and (url.startswith(base) or url == "https://sidestore.io/apps-v2.json/"):
            return url


class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "ihx-store-monitor"})
    with urllib.request.build_opener(Direct).open(request,timeout=6) as response:
        data = response.read(1048577)
        if len(data) <= 1048576:
            return json.loads(data)


def start():
    pool = ThreadPoolExecutor(6)
    for n,c in CAT.items():
        if c["section"] == "store" and feed(c):
            jobs[n] = pool.submit(fetch, feed(c))
    pool.shutdown(wait=False)


def image(url,c):
    if not isinstance(url,str) or len(url)>512 or ".." in url or re.search(r"[\s\\%#]",url):
        return None
    url = re.sub(r"^https://github.com/([^/]+/[^/]+)/blob/(.+)\?raw=true$",r"https://raw.githubusercontent.com/\1/\2",url)
    base = "https://raw.githubusercontent.com/"
    for old,new in (("orionblur/NeoFreeBird","NeoFreeBird/app"),("khcrysalis/Feather","claration/feather")):
        url = url.replace(base+old+"/",base+new+"/")
    roots = [base+c["repo"]+"/"]
    if feed(c) == "https://sidestore.io/apps-v2.json/":
        roots.append(feed(c))
    if url.startswith(tuple(roots)) and re.fullmatch(r"https://[\w./~@+-]+\.(png|jpe?g|webp)",url,re.I):
        return url


def clean(t):
    return isinstance(t,str) and 0<len(t)<=100 and t==t.strip() and not re.search(r"[<>\x00-\x1f\u202a-\u202e\u2066-\u2069]|://",t)


def osnum(s):
    if isinstance(s,str) and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){0,2}",s):
        return tuple(map(int,s.split(".")))+(0,)*(2-s.count("."))
    return ()


def tag(v):
    return v["downloadURL"].split("/")[-2].removeprefix("v")


def series(v,name):
    return tag(v) if name in CAT and feed(CAT[name]) and "downloadURL" in v else v["marketingVersion"]


def allowed(a,base):
    c = CAT[key(base)]
    if not feed(c):
        return a==base
    for k in ("name","developerName"):
        if not clean(a[k]):
            return False
    for k in ("iconURL","headerURL"):
        if k in a and a[k]!=base.get(k) and not image(a[k],c):
            return False
    pics = a.get("screenshotURLs",[])
    if not isinstance(pics,list) or len(pics)>24 or not all(image(x,c) for x in pics):
        return False
    if "tintColor" in a and not re.fullmatch(r"[0-9A-Fa-f]{6}",a["tintColor"]):
        return False
    return {k:v for k,v in a.items() if k not in VISUAL} == {k:v for k,v in base.items() if k not in VISUAL}


def valid(a,c):
    if not feed(c):
        return a["iconURL"]==c["icon"] and key(a)==a["name"]
    return allowed(a,dict(a,iconURL=c["icon"]))


def field(v,k,c):
    return v.get(k,v.get("version") if k=="marketingVersion" and feed(c) else None)


def unchanged(old,new,copy_only):
    before,after=old["versions"],new["versions"]
    if not feed(CAT[key(old)]):
        return copy_only(before,after)
    v,w=before[0],after[0]
    if osnum(w["minOSVersion"])<osnum(v["minOSVersion"]):
        return False
    if "maxOSVersion" in w and osnum(w["maxOSVersion"])<osnum(w["minOSVersion"]):
        return False
    if "marketingVersion" in w and w["marketingVersion"]!=v.get("marketingVersion") and w["marketingVersion"]!=tag(w):
        return False
    def strip(rows):
        return [{k:x for k,x in rows[0].items() if k not in COMPAT},*rows[1:]]
    return copy_only(strip(before),strip(after))


def overlay(a,c,doc):
    x, = [x for x in doc["apps"] if x.get("bundleIdentifier")==c["bundle"]]
    w = (x.get("versions") or [x])[0]
    fields=[x.get(k) for k in (*VISUAL,"screenshots","subtitle","localizedDescription")]
    fields.extend(w.get(k) for k in ("version","buildVersion","downloadURL","size","sha256","minOSVersion","maxOSVersion","localizedDescription"))
    digest=hashlib.sha256(json.dumps(fields,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    v=a["versions"][0]
    if w.get("downloadURL")!=v["downloadURL"] or str(w.get("version")) not in (v["version"],tag(v)):
        return a,dict(digest=digest,mode="different-release")
    if any(str(w[k])!=str(v[k]) for k in ("sha256","buildVersion") if w.get(k) is not None):
        return a,dict(digest=digest,mode="conflict")
    out={**a}
    for k in ("name","developerName"):
        if clean(x.get(k)):
            out[k]=x[k]
    for k in ("iconURL","headerURL"):
        url=image(x.get(k),c)
        if url:
            out[k]=url
    color=str(x.get("tintColor")).lstrip("#")
    if re.fullmatch("[0-9a-fA-F]{6}",color):
        out["tintColor"]=color.upper()
    pics=x.get("screenshotURLs",x.get("screenshots"))
    if isinstance(pics,list):
        images=[image(t.get("imageURL") if isinstance(t,dict) else t,c) for t in pics[:24]]
        if any(images):
            out["screenshotURLs"]=list(filter(None,images))
        elif not pics:
            out.pop("screenshotURLs",None)
    if w.get("size",v["size"])!=v["size"]:
        return out,dict(digest=digest,mode="visual-only")
    b=dict(v)
    if key(a)!="SideStore":
        if w["version"]==v["version"]:
            b.pop("marketingVersion",None)
        else:
            b["marketingVersion"]=tag(v)
    if osnum(w.get("minOSVersion"))>osnum(v["minOSVersion"]):
        b["minOSVersion"]=w["minOSVersion"]
    if osnum(w.get("maxOSVersion"))>=osnum(b["minOSVersion"]):
        b["maxOSVersion"]=w["maxOSVersion"]
    elif "maxOSVersion" not in w:
        b.pop("maxOSVersion",None)
    out["versions"]=[b,*a["versions"][1:]]
    return out,dict(digest=digest,mode="matched")


def merge(apps,existing,prev):
    reports=dict(prev.get("feeds",{}))
    for i,a in enumerate(apps):
        n=key(a)
        old=existing.get(n)
        if not old or n not in KEYS.values() or not feed(CAT[n]):
            continue
        a=dict(a,**{k:old[k] for k in VISUAL if k in old})
        apps[i]=a
        if n not in jobs:
            continue
        try:
            candidate,row=overlay(a,CAT[n],jobs[n].result(timeout=1))
            if allowed(candidate,dict(a,versions=candidate["versions"])) and (
                    candidate["versions"][0]["sha256"] != old["versions"][0]["sha256"]
                    or osnum(candidate["versions"][0]["minOSVersion"]) >= osnum(old["versions"][0]["minOSVersion"])):
                apps[i]=candidate
                if len(json.dumps(apps,ensure_ascii=False,indent=4).encode())>85000:
                    apps[i]=a
                    row["mode"]="capacity"
                reports[n]=row
        except Exception as exc:
            print("Optional feed unavailable",n,type(exc).__name__)
    return {"feeds":reports} if "feeds" in prev or reports else {}
