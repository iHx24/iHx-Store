"""iHx-Store 2.0 • Read published metadata. Never run downloaded packages."""

import concurrent.futures as futures
import datetime as dt
import hashlib
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = "https://raw.githubusercontent.com/iHx24/iHx-Store/main/docs/"
RAW = "https://raw.githubusercontent.com/"
SITE = "https://ihx24.github.io/iHx-Store/"
API = "https://api.github.com/repos/"
OUT = Path("docs")
VERSION = "2.0.0"
LC_LINK_HASH = "726f334872005d5a91c3f5e8eae5705fbb765d5d64d3c7e6109cd8201cfe0e48"
ID = "io.github.ihx24.ihxstore"


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def unique(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs), "duplicate keys")
    return d


def read(path):
    return json.loads(path.read_text(), object_pairs_hook=unique)


CAT = read(Path(__file__).with_name("catalog.json"))


def store():
    return {k: v for k, v in CAT.items() if v["section"] == "store"}


def config():
    ids = set()
    for name, c in CAT.items():
        require(
            c["provider"]
            in {
                "store": ["github", "publisher"],
                "sources": ["feed", "personal", "build"],
                "monitor": ["label"],
            }[c["section"]],
            "section",
        )
        if "repo" in c:
            require(re.fullmatch(r"[\w.-]+/[\w.-]+", c["repo"]), "publisher")
        if c["section"] == "store":
            require(c["bundle"] not in ids, "duplicate id")
            ids.add(c["bundle"])
            require(c["channel"] in ["stable", "preview"], "channel")
            require(c["icon"].startswith(RAW), "icon")
        else:
            for key in ("link", "page", "reference"):
                if key in c:
                    require(
                        c[key].startswith("https://")
                        and not urlsplit(c[key]).query
                        and not urlsplit(c[key]).username,
                        "private address",
                    )


def label(s):
    require(
        isinstance(s, str) and re.fullmatch("[a-zA-Z0-9._+ -]{1,64}", s),
        "invalid label",
    )
    return s


def lc_url(url):
    require(
        hashlib.sha256(url.encode()).hexdigest() == LC_LINK_HASH
        and url.startswith("https://res.lcsignx.com/p/LCSign.ipa?sign="),
        "publisher link changed",
    )
    return url


def request(url, dest=None, head=False):
    # No cookies or credentials. Never print redirect targets.
    host = urlsplit(url).hostname
    require(
        host
        in (
            "github.com",
            "raw.githubusercontent.com",
            "api.github.com",
            "res.lcsignx.com",
            "www.sign.lc",
            "t.me",
        )
        and url.startswith("https://"),
        "unknown host",
    )
    if host == "res.lcsignx.com":
        lc_url(url)
    cmd = [
        "curl",
        "-q",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "--max-redirs",
        "0" if host == "res.lcsignx.com" else "4",
        "-fsSL",
        "--retry",
        "1",
        "--connect-timeout",
        "12",
        "--max-time",
        "240" if dest else "28",
        "--max-filesize",
        "850000000" if dest or head else "18000000",
    ]
    if dest:
        cmd += ["-o", str(dest), "-w", "%{url_effective}"]
    if head:
        cmd += ["-I"]
    raw = subprocess.check_output(cmd + [url], stderr=subprocess.DEVNULL)
    if dest:
        final = urlsplit(raw.decode()).hostname
        require(
            final == host
            or (
                host == "github.com"
                and final
                in (
                    "release-assets.githubusercontent.com",
                    "objects.githubusercontent.com",
                )
            ),
            "unexpected host",
        )
    elif head:
        return {
            k.lower(): v.strip()
            for line in raw.decode("latin1").splitlines()
            if ":" in line
            for k, v in [line.split(":", 1)]
        }
    else:
        return raw


def release(c):
    repo = c["repo"]
    if repo == "RXTikTok/rxtiktok.github.io":
        tag = json.loads(request(RAW + repo + "/main/source.json"))["apps"][0][
            "version"
        ]
        require(re.fullmatch("[0-9.]+", tag), "invalid tag")
        return json.loads(request(API + repo + "/releases/tags/" + tag))
    if c["channel"] == "preview":
        return next(
            i
            for i in json.loads(request(API + repo + "/releases?per_page=5"))
            if not i["draft"]
        )
    return json.loads(request(API + repo + "/releases/latest"))


def asset(c, d):
    require(
        not d["draft"] and (not d["prerelease"] or c["channel"] == "preview"),
        "not stable",
    )
    tag = label(d["tag_name"])
    items = [x for x in d["assets"] if re.fullmatch(c["pattern"], x["name"])]
    require(len(items) == 1, "ambiguous asset")
    item = items[0]
    url = (
        "https://github.com/"
        + c["repo"]
        + "/releases/download/"
        + tag
        + "/"
        + item["name"]
    )
    require(
        item["browser_download_url"] == url and item["state"] == "uploaded",
        "asset mismatch",
    )
    require(
        re.fullmatch("sha256:[0-9a-f]{64}", item.get("digest") or ""), "missing digest"
    )
    return item, tag


def inspect_ipa(path, bid, item):
    require(path.stat().st_size == item["size"], "size mismatch")
    digest = sha(path)
    require("sha256:" + digest == item["digest"], "digest mismatch")
    with zipfile.ZipFile(path) as z:
        files = z.namelist()
        require(
            len(files) == len(set(files))
            and not any(".." in f.split("/") or f.startswith("/") for f in files),
            "unsafe archive",
        )
        (info,) = [
            f for f in files if re.fullmatch(r"Payload/[^/]+\.app/Info.plist", f)
        ]
        perms = set()
        debug = None
        privacy = {}
        for f in [info] + [
            j
            for j in files
            if re.fullmatch(r"Payload/[^/]+\.app/PlugIns/[^/]+\.appex/Info.plist", j)
        ]:
            require(z.getinfo(f).file_size < 2000000, "plist size")
            p = plistlib.loads(z.read(f))
            if f == info:
                main = p
            privacy.update(
                {
                    k: v
                    for k, v in p.items()
                    if k.startswith("NS")
                    and k.endswith("UsageDescription")
                    and isinstance(v, str)
                }
            )
            exe = f[:-10] + p["CFBundleExecutable"]
            require(z.getinfo(exe).file_size < 750000000, "executable size")
            data = z.read(exe)
            for match in re.finditer(b"\xfa\xde\x71\x71", data):
                i = match.start()
                n = int.from_bytes(data[i + 4 : i + 8], "big")
                if 8 < n < 500000 and data[i + 8 : i + 9] == b"<":
                    ent = plistlib.loads(data[i + 8 : i + n])
                    perms.update(ent)
                    if f == info:
                        debug = ent.get("get-task-allow")
            del data
    require(main["CFBundleIdentifier"] == bid, "bundle mismatch")
    perms -= {"application-identifier", "com.apple.developer.team-identifier"}
    if debug is False:
        perms.discard("get-task-allow")
    return main, dict(entitlements=sorted(perms), privacy=privacy)


def present(name, versions, perms):
    c = CAT[name]
    return dict(
        name=name,
        bundleIdentifier=c["bundle"],
        developerName=c["publisher"] if "publisher" in c else c["repo"].split("/")[0],
        iconURL=c["icon"],
        localizedDescription=c["ar"] + "\n" + c["en"],
        subtitle=c["ar"].split(".")[0],
        versions=versions,
        appPermissions=perms,
    )


def date(s):
    d = dt.datetime.fromisoformat(s)
    require(d.tzinfo is not None, "timezone")
    return d


def package(name, item, tag, old=None, local=None):
    c = CAT[name]
    history = old["versions"] if old else []
    if (
        old
        and history[0]["sha256"] == item["digest"][7:]
        and history[0]["downloadURL"] == item["browser_download_url"]
        and history[0]["size"] == item["size"]
        and not local
    ):
        return present(name, history, old["appPermissions"])
    with tempfile.TemporaryDirectory() as tmp:
        path = local or Path(tmp) / "package"
        if not local:
            request(item["browser_download_url"], path)
        p, permissions = inspect_ipa(path, c["bundle"], item)
    version = label(p["CFBundleShortVersionString"])
    build = label(str(p["CFBundleVersion"]))
    if old:
        require(
            not any(
                (x["version"], x["buildVersion"]) == (version, build) for x in history
            ),
            "reused version",
        )
        require(permissions == old["appPermissions"], "permission change")
        require(date(item["created_at"]) > date(history[0]["date"]), "older release")
    display = tag.removeprefix("v") if tag else version
    v = dict(
        version=version,
        buildVersion=build,
        marketingVersion=display
        if version == display
        else display + " (" + version + ")",
        date=item["created_at"],
        downloadURL=item["browser_download_url"],
        size=item["size"],
        sha256=item["digest"][7:],
        minOSVersion=p["MinimumOSVersion"],
        localizedDescription=name + " " + display + " · " + c["ar"],
    )
    return present(
        name,
        [v] + [x for x in history if x["downloadURL"] != v["downloadURL"]][:3],
        permissions,
    )


def publisher(name, old, prior, seed=None):
    # The public Download button serves a moving URL. No historical versions on it.
    url = lc_url(old["versions"][0]["downloadURL"] if old else seed[0])
    require(
        b"https://res.lcsignx.com/LCSign.ipa" in request("https://www.sign.lc/"),
        "publisher changed",
    )
    h = request(url, head=True)
    require(
        h["content-type"].split(";")[0].lower()
        in (
            "application/octet-stream",
            "application/zip",
            "application/x-itunes-ipa",
            "application/x-ipa",
        ),
        "html",
    )
    size = int(h["content-length"])
    require(0 < size < 850000000 and h.get("etag") and "last-modified" in h, "metadata")
    stamp = (
        parsedate_to_datetime(h["last-modified"])
        .astimezone(dt.timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    marker = hashlib.sha256(
        (h["etag"] + "|" + stamp + "|" + str(size)).encode()
    ).hexdigest()
    if old and marker == prior and old["versions"][0]["size"] == size:
        return present(name, old["versions"][:1], old["appPermissions"]), marker
    with tempfile.TemporaryDirectory() as tmp:
        path = seed[1] if seed else Path(tmp) / "publisher.ipa"
        if not seed:
            request(url, path)
        require(path.stat().st_size == size and zipfile.is_zipfile(path), "not an IPA")
        digest = sha(path)
        if seed:
            require(digest == seed[2], "independent digest")
        if old and old["versions"][0]["sha256"] == digest:
            return old, marker
        item = dict(
            size=size,
            digest="sha256:" + digest,
            created_at=stamp,
            browser_download_url=url,
        )
        return package(name, item, None, old, path), marker


def source(apps):
    return dict(
        name="iHx-Store",
        identifier=ID,
        subtitle="تطبيقات مختارة من مصادرها الأصلية",
        description="التنزيل من ناشر كل مشروع. استخدم لوحة المتجر للوصول إلى المصادر المستقلة ومتابعة الإصدارات.",
        website=SITE,
        iconURL=ROOT + "icon.png",
        headerURL=ROOT + "banner.png",
        tintColor="#20E3C2",
        featuredApps=[a["bundleIdentifier"] for a in apps],
        apps=apps,
        news=[],
    )


def validate(s, existing=False):
    config()
    require(s["identifier"] == ID and s["name"] == "iHx-Store", "source identity")
    actual = [a["name"] for a in s["apps"]]
    if not existing:
        require(s == source(s["apps"]) and list(store()) == actual, "catalog mismatch")
    require(len(actual) == len(set(actual)), "duplicate name")
    ids = set()
    for a in s["apps"]:
        c = store()[a["name"]]
        bid = a["bundleIdentifier"]
        require(bid not in ids and bid == c["bundle"], "identity")
        ids.add(bid)
        require(
            1 <= len(a["versions"]) <= (1 if c["provider"] == "publisher" else 4),
            "version count",
        )
        require(
            a["iconURL"] == c["icon"]
            and isinstance(a["appPermissions"]["privacy"], dict)
            and isinstance(a["appPermissions"]["entitlements"], list),
            "metadata",
        )
        seen = set()
        urls = set()
        prev = None
        for v in a["versions"]:
            link = v["downloadURL"]
            if c["provider"] == "publisher":
                lc_url(link)
            else:
                require(
                    re.fullmatch(
                        "https://github.com/"
                        + re.escape(c["repo"])
                        + "/releases/download/[a-zA-Z0-9._+-]+/"
                        + c["pattern"],
                        link,
                    ),
                    "url",
                )
            key = label(v["version"]), label(v["buildVersion"])
            require(
                key not in seen
                and link not in urls
                and 0 < v["size"] <= 850000000
                and re.fullmatch("[a-f0-9]{64}", v["sha256"]),
                "version",
            )
            require(
                re.fullmatch(r"\d+(?:\.\d+){0,2}", v["minOSVersion"]), "minimum iOS"
            )
            seen.add(key)
            urls.add(link)
            stamp = date(v["date"])
            require(prev is None or stamp < prev, "ordering")
            prev = stamp


def write(file, data):
    path = OUT / file
    raw = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if not path.exists() or path.read_text() != raw:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(raw)
        tmp.replace(path)


def external(name):
    c = CAT[name]
    mode = c["provider"]
    row = {k: c[k] for k in ("section", "note", "link", "page", "reference") if k in c}
    if mode == "personal":
        # Read only public announcements, never the account-specific source.
        try:
            page = request(c["reference"]).decode()
            candidates = re.findall(r"iPadn v(\d+\.\d+\.\d+) 正式版更新日志", page)
            require(candidates, "no announcement")
            row["value"] = max(
                [c["announcement"], *candidates],
                key=lambda x: tuple(map(int, x.split("."))),
            )
            row["kind"] = "announcement"
        except Exception:
            row.update(value=c["announcement"], kind="last-confirmed")
    elif mode == "feed":
        app = next(
            x
            for x in json.loads(request(c["link"]))["apps"]
            if x["bundleIdentifier"] == "com.frizzlem.sideinstaller"
        )
        v = app["versions"][0] if app.get("versions") else app
        row.update(value=label(v["version"]), kind="official")
    else:
        releases = json.loads(request(API + c["repo"] + "/releases?per_page=5"))
        release = next((r for r in releases if not r["draft"]), None)
        row.update(value=label(release["tag_name"]) if release else "—", kind="tag")
        if mode == "build":
            if release and any(
                x["name"].lower().endswith(".ipa") for x in release["assets"]
            ):
                row.update(
                    kind="candidate",
                    note="ظهر إصدار عام يتطلب التحقق من النشر والتوقيع قبل الإدراج.",
                )
            else:
                cfg = request(RAW + c["repo"] + "/main/Build.xcconfig").decode()
                ver = re.search(r"(?m)^MARKETING_VERSION\s*=\s*([0-9.]+)", cfg)
                require(ver, "missing version")
                row.update(kind="code", value=ver[1])
    return row


def run(seed=None):
    config()
    old = read(OUT / "source.json")
    validate(old, existing=True)
    prev = read(OUT / "status.json")
    existing = {a["name"]: a for a in old["apps"]}
    apps = []
    issues = {}
    records = {}
    markers = {}
    with futures.ThreadPoolExecutor(4) as pool:
        jobs = {
            k: pool.submit(external, k)
            for k, c in CAT.items()
            if c["section"] != "store"
        }
        for name, c in store().items():
            previous = existing.get(name)
            try:
                if c["provider"] == "publisher":
                    app, markers[name] = publisher(
                        name, previous, prev.get("markers", {}).get(name), seed
                    )
                else:
                    app = package(name, *asset(c, release(c)), previous)
                apps.append(app)
            except Exception as e:
                if previous is None:
                    raise ValueError("new entry failed: " + name) from None
                reason = (
                    str(e)
                    if isinstance(e, ValueError)
                    and str(e)
                    in (
                        "permission change",
                        "reused version",
                        "html",
                        "older release",
                        "digest mismatch",
                        "bundle mismatch",
                        "not stable",
                        "ambiguous asset",
                    )
                    else "check failed"
                )
                issues[name] = reason
                apps.append(previous)
        for name, j in jobs.items():
            try:
                row = j.result()
                if row["kind"] == "last-confirmed":
                    prior = prev.get("records", {}).get(name, {})
                    if prior.get("value"):
                        row["value"] = prior["value"]
                if row["kind"] == "candidate":
                    issues[name] = "new candidate"
            except Exception:
                issues[name] = "check failed"
                row = prev.get("records", {}).get(
                    name,
                    dict(section=CAT[name]["section"], value="—", kind="unavailable"),
                )
            records[name] = row
    s = source(apps)
    validate(s)
    data = dict(version=VERSION, records=records, issues=issues, markers=markers)
    if s == old and all(prev.get(k) == v for k, v in data.items()):
        print("No catalog or status changes.")
        return
    data["changed"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    data["history"] = (
        (
            [
                {
                    "date": prev["changed"],
                    "issues": [k for k in prev["issues"] if k in CAT],
                }
            ]
            + prev.get("history", [])
        )[:12]
        if prev.get("version") == VERSION
        else []
    )
    write("source.json", s)
    write("status.json", data)
    print("Catalog", len(apps), "Other projects", len(records), "Review", list(issues))


def verify():
    expected = read(OUT / "source.json")
    validate(expected)
    status = read(OUT / "status.json")
    require(set(status["records"]) == set(CAT) - set(store()), "status mismatch")
    for i in range(5):
        try:
            for name, want in [("source.json", expected), ("status.json", status)]:
                actual = json.loads(
                    request(
                        ROOT
                        + name
                        + "?rev="
                        + os.getenv("GITHUB_RUN_ID", "local")
                        + str(i)
                    )
                )
                require(actual == want, "remote data")
            return print("Verified public source and status")
        except Exception:
            time.sleep(12)
    raise ValueError("Remote verification failed")


if __name__ == "__main__":
    verify() if sys.argv[1:] == ["verify"] else run()
