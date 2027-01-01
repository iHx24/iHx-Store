"""iHx-Store 3.0.0 • Read published metadata. Never run downloaded packages."""

import datetime as dt
import release_notes
import dual
from dual import key as appkey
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
from concurrent import futures
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = "https://raw.githubusercontent.com/iHx24/iHx-Store/main/docs/"
RAW = "https://raw.githubusercontent.com/"
SITE = "https://ihx24.github.io/iHx-Store/"
API = "https://api.github.com/repos/"
OUT = Path("docs")
VERSION = "3.0.0"
SCHEMA = 2
METRICS = {"calls": 0, "packages": 0, "bytes": 0}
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


CONTRACT = json.loads(
    (Path(__file__).parent / "docs/contract.js")
    .read_text()
    .strip()
    .removeprefix("const contract = ")
    .removesuffix(";"),
    object_pairs_hook=unique,
)


def store():
    return {k: v for k, v in CAT.items() if v["section"] == "store"}


def config(approved=None):
    ids = set()
    for name, c in CAT.items():
        if (
            approved is not None
            and name not in approved
            and c.get("section") == "store"
        ):
            continue
        require(
            c["provider"]
            in {
                "store": ["github", "publisher", "pinned"],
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
            require(
                c["channel"]
                in (["latest"] if name == "SideStore" else ["stable", "preview"]),
                "channel",
            )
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
    METRICS["calls"] += 1
    raw = subprocess.check_output(cmd + [url], stderr=subprocess.DEVNULL)
    if dest:
        METRICS["packages"] += 1
        METRICS["bytes"] += dest.stat().st_size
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
    return main, {"entitlements": sorted(perms), "privacy": privacy}


def present(name, versions, perms):
    c = CAT[name]
    return {
        "name": name,
        "bundleIdentifier": c["bundle"],
        "developerName": c["publisher"]
        if "publisher" in c
        else c["repo"].split("/")[0],
        "iconURL": c["icon"],
        "localizedDescription": c["descriptionAR"],
        "subtitle": c["ar"].strip(),
        "versions": versions,
        "appPermissions": perms,
    }


def date(s):
    d = dt.datetime.fromisoformat(s)
    require(d.tzinfo is not None, "timezone")
    require(
        2000 <= d.year and d <= dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5),
        "date range",
    )
    return d


def number(text):
    # Ignore insignificant trailing zeros, but never compare different label families.
    require(bool(re.fullmatch(r"[0-9]+(?:[.][0-9]+)*", text)), "version review")
    parts = list(map(int, text.split(".")))
    while parts and not parts[-1]:
        parts.pop()
    return tuple(parts)


def side_version(version, display):
    """Compare timestamped SideStore alphas below the final release of the same series."""
    match = re.fullmatch(
        r"([0-9]+[.][0-9]+[.][0-9]+)(?:-([0-9]{8})[.]([0-9]+)[+]([a-f0-9]{7,40}))?",
        version,
    )
    require(match is not None, "version review")
    core, day, sequence, _ = match.groups()
    expected = core + ("-alpha" if day else "")
    require(display.split(" (")[0] == expected, "version review")
    return (number(core), day is None, int(day or 0), int(sequence or 0))


def guard(previous, version, build, display, name=None):
    if name == "SideStore":
        before = side_version(previous["version"], previous["marketingVersion"])
        after = side_version(version, display)
        require(
            after > before
            or (after == before and number(build) > number(previous["buildVersion"])),
            "older release",
        )
        return
    old = number(previous["version"])
    current = number(version)
    require(current >= old, "older release")
    if current == old:
        require(number(build) > number(previous["buildVersion"]), "older release")

    def series(text):
        raw = text.split(" (")[0]
        match = re.fullmatch(r"([^0-9]*)([0-9]+(?:[.][0-9]+)*)([^0-9]*)", raw)
        require(match is not None, "version review")
        return (match[1].casefold(), match[3].casefold()), number(match[2])

    family, then = series(dual.series(previous,name))
    new_family, now = series(display)
    require(family == new_family, "version review")
    require(now >= then, "older release")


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
    display = tag.removeprefix("v") if tag else version
    if old:
        require(
            not any(
                (x["version"], x["buildVersion"]) == (version, build) for x in history
            ),
            "reused version",
        )
        require(date(item["created_at"]) > date(history[0]["date"]), "older release")
        guard(history[0], version, build, display, name)
    v = {
        "version": version,
        "buildVersion": build,
        "marketingVersion": display
        if version == display
        else display + " (" + version + ")",
        "date": item["created_at"],
        "downloadURL": item["browser_download_url"],
        "size": item["size"],
        "sha256": item["digest"][7:],
        "minOSVersion": p["MinimumOSVersion"],
        "localizedDescription": release_notes.initial(c),
    }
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
        .astimezone(dt.UTC)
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
        item = {
            "size": size,
            "digest": "sha256:" + digest,
            "created_at": stamp,
            "browser_download_url": url,
        }
        return package(name, item, None, old, path), marker


def source(apps):
    return {
        "name": "iHx-Store",
        "identifier": ID,
        "subtitle": "تطبيقات مختارة من مصادر ناشريها",
        "description": "تأتي التطبيقات من ناشريها، ويستضيف المتجر نسخة LocalDevVPN المصرّح بها. افتح لوحة المتجر لمتابعة الإصدارات والاطّلاع على المصادر المستقلة.",
        "website": SITE,
        "iconURL": ROOT + "icon.png",
        "headerURL": ROOT + "banner.png",
        "tintColor": "#20E3C2",
        "featuredApps": [a["bundleIdentifier"] for a in apps],
        "apps": apps,
        "news": [],
    }


def text_ok(value):
    return isinstance(value, str) and bool(value.strip())


def validate(s, approved=None):
    config(approved)
    require(s["identifier"] == ID and s["name"] == "iHx-Store", "source identity")
    actual = [appkey(a) for a in s["apps"]]
    expected = list(store()) if approved is None else approved
    require(bool(actual) and expected == actual, "catalog mismatch")
    require([n for n in store() if n in actual] == actual, "unregistered name")
    require(s == source(s["apps"]), "catalog mismatch")
    require(len(actual) == len(set(actual)), "duplicate name")
    ids = set()
    for a in s["apps"]:
        c = store()[appkey(a)]
        bid = a["bundleIdentifier"]
        require(bid not in ids and bid == c["bundle"], "identity")
        ids.add(bid)
        require(
            1 <= len(a["versions"]) <= (1 if c["provider"] in ("publisher","pinned") else 4),
            "version count",
        )
        require(
            dual.valid(a,c)
            and isinstance(a["appPermissions"]["privacy"], dict)
            and isinstance(a["appPermissions"]["entitlements"], list),
            "metadata",
        )
        p = a["appPermissions"]
        require(
            all(
                text_ok(a.get(k))
                for k in ("developerName", "subtitle", "localizedDescription")
            ),
            "missing description",
        )
        require(
            all(text_ok(k) and text_ok(v) for k, v in p["privacy"].items()), "privacy"
        )
        require(
            all(map(text_ok, p["entitlements"]))
            and len(set(p["entitlements"])) == len(p["entitlements"]),
            "entitlements",
        )
        seen = set()
        urls = set()
        prev = None
        for v in a["versions"]:
            require(
                all(
                    text_ok(dual.field(v,k,c))
                    for k in (
                        "version",
                        "marketingVersion",
                        "buildVersion",
                        "localizedDescription",
                        "minOSVersion",
                        "date",
                        "downloadURL",
                        "sha256",
                    )
                ),
                "missing version data",
            )
            require(type(v.get("size")) is int, "invalid size")
            link = v["downloadURL"]
            if c["provider"] == "publisher":
                lc_url(link)
            elif c["provider"] == "pinned":
                require(c["pin"].items() <= v.items(), "unapproved mirror")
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
        with tempfile.NamedTemporaryFile(dir=OUT, delete=False) as fp:
            tmp = Path(fp.name)
        try:
            tmp.write_text(raw)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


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
        except (
            ValueError,
            OSError,
            KeyError,
            TypeError,
            IndexError,
            StopIteration,
            subprocess.SubprocessError,
            UnicodeError,
        ):
            row.update(value=c["announcement"], kind="last-confirmed")
    elif mode == "feed":
        # Display the publisher's independent feed only. Never merge its apps.
        feed = json.loads(request(c["link"]), object_pairs_hook=unique)
        (app,) = feed["apps"]
        require(
            app["bundleIdentifier"] == c["bundle"] and app["name"] == c["variant"],
            "wrong feed variant",
        )
        row.update(value=label(app["versions"][0]["version"]), kind="official")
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
                    note="نشر المطوّر إصدارًا جديدًا. نراجع ملف التطبيق ومتطلّبات توقيعه قبل إدراجه في المتجر.",
                )
            else:
                cfg = request(RAW + c["repo"] + "/main/Build.xcconfig").decode()
                ver = re.search(r"(?m)^MARKETING_VERSION\s*=\s*([0-9.]+)", cfg)
                require(ver, "missing version")
                row.update(kind="code", value=ver[1])
    return row


REASONS = {
    "permission change",
    "reused version",
    "html",
    "older release",
    "version review",
    "missing digest",
    "size mismatch",
    "digest mismatch",
    "bundle mismatch",
    "not stable",
    "ambiguous asset",
    "check failed",
    "pending review",
    "last-confirmed",
    "new candidate",
}


def evidence():
    return {"run": os.getenv("GITHUB_RUN_ID", ""), "head": os.getenv("GITHUB_SHA", "")}


def valid_issue(n, code, records):
    if n in records:
        return code == "check failed" or code == CONTRACT["warnings"].get(
            records[n]["kind"]
        )
    if n in CONTRACT["approved"]:
        return code in REASONS - {"pending review", "new candidate", "last-confirmed"}
    return code == "pending review"


def fingerprint(row):
    return hashlib.sha256(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def manifest(s, records):
    return {
        "header": fingerprint({k: v for k, v in s.items() if k != "apps"}),
        "apps": {appkey(a): fingerprint(a) for a in s["apps"]},
        "records": {n: fingerprint(r) for n, r in records.items()},
    }


def check_record(name, r):
    c = CAT[name]
    require(
        r["section"] == c["section"]
        and text_ok(r.get("note"))
        and r["kind"] in CONTRACT["kinds"][name],
        "record",
    )
    patterns = CONTRACT["versions"]
    require(
        text_ok(r["value"])
        and len(r["value"]) <= 64
        and re.fullmatch(patterns.get(r["kind"], patterns["default"]), r["value"]),
        "value",
    )
    require(
        {k: r[k] for k in ("link", "page", "reference") if k in r}
        == CONTRACT["external"][name],
        "external target",
    )
    for key in ("link", "page", "reference"):
        require(r.get(key) == c.get(key), "external link")


def validate_pair(s, status):
    require(
        type(status.get("schemaVersion")) is int
        and status["schemaVersion"] == SCHEMA
        and re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", status.get("version", "")),
        "schema",
    )
    require(isinstance(status.get("published"), list), "published list")
    require(
        status["published"] == list(CONTRACT["approved"])
        and all(CAT[n]["bundle"] == bid for n, bid in CONTRACT["approved"].items()),
        "approved snapshot",
    )
    proof = status.get("evidence")
    require(
        proof == {"run": "", "head": ""}
        or isinstance(proof, dict)
        and set(proof) == {"run", "head"}
        and re.fullmatch("[0-9]+", proof["run"])
        and re.fullmatch("[0-9a-f]{40}", proof["head"]),
        "run evidence",
    )
    validate(s, approved=status["published"])
    require(set(status["records"]) == set(CAT) - set(store()), "status mismatch")
    require(
        status.get("manifest") == manifest(s, status["records"]), "snapshot mismatch"
    )
    require(
        isinstance(status["issues"], dict)
        and all(
            text_ok(n) and code in REASONS and valid_issue(n, code, status["records"])
            for n, code in status["issues"].items()
        ),
        "issues",
    )
    for name, r in status["records"].items():
        check_record(name, r)
        if r["kind"] in ("candidate", "last-confirmed"):
            require(name in status["issues"], "missing warning")
    date(status["changed"])
    require(
        isinstance(status.get("history"), list) and len(status["history"]) <= 12,
        "history",
    )
    last = date(status["changed"])
    for row in status["history"]:
        require(date(row["date"]) <= last, "history order")
        last = date(row["date"])
        if "reasons" in row:
            require(
                set(row["reasons"]) == set(row["issues"])
                and set(row["reasons"].values()) <= REASONS,
                "history codes",
            )
        require(
            isinstance(row["issues"], list) and all(map(text_ok, row["issues"])),
            "history issues",
        )
    require(
        isinstance(status["markers"], dict)
        and set(status["markers"])
        == {n for n in status["published"] if CAT[n]["provider"] == "publisher"}
        and all(re.fullmatch("[a-f0-9]{64}", v) for v in status["markers"].values()),
        "markers",
    )
    require(all(text_ok(x) for x in status["issues"].values()), "reasons")


def run(seed=None):
    old = read(OUT / "source.json")
    prev = read(OUT / "status.json")
    validate_pair(old, prev)
    existing = {appkey(a): a for a in old["apps"]}
    apps = []
    issues = {}
    records = {}
    markers = dict(prev["markers"])
    with futures.ThreadPoolExecutor(4) as pool:
        jobs = {
            k: pool.submit(external, k)
            for k, c in CAT.items()
            if c["section"] != "store"
        }
        for name, c in store().items():
            previous = existing.get(name)
            # New entries must not join a publication silently.
            if previous is None:
                issues[name] = "pending review"
                continue
            try:
                if c["provider"] == "publisher":
                    app, marker = publisher(
                        name, previous, prev.get("markers", {}).get(name), seed
                    )
                else:
                    app = (present(name, previous["versions"], previous["appPermissions"])
                           if c["provider"] == "pinned"
                           else package(name, *asset(c, release(c)), previous))
                if app != previous:
                    require(appkey(app) == name, "identity")
                    validate(source([app]), approved=[name])
                if c["provider"] == "publisher":
                    markers[name] = marker
                apps.append(app)
            except Exception as e:  # noqa: BLE001 — isolate one publisher, keep the validated record
                reason = (
                    str(e)
                    if isinstance(e, ValueError)
                    and str(e)
                    in (
                        "reused version",
                        "html",
                        "older release",
                        "version review",
                        "missing digest",
                        "size mismatch",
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
                check_record(name, row)
                if row["kind"] == "last-confirmed":
                    issues[name] = "last-confirmed"
                    row["value"] = prev["records"][name]["value"]
                if row["kind"] == "candidate":
                    issues[name] = "new candidate"
            except (
                ValueError,
                OSError,
                KeyError,
                TypeError,
                IndexError,
                StopIteration,
                subprocess.SubprocessError,
                UnicodeError,
            ):
                issues[name] = "check failed"
                row = prev["records"][name]
            records[name] = row
    s = source(release_notes.fill(apps))
    mirrors = dual.merge(s["apps"],existing,prev)
    validate(s, approved=prev["published"])
    data = {
        "schemaVersion": SCHEMA,
        "manifest": manifest(s, records),
        "published": prev["published"],
        "version": VERSION,
        "records": records,
        **mirrors,
        "issues": issues,
        "markers": markers,
    }
    print("Partial" if issues else "Checked", len(issues), "review items")
    if s == old and all(prev.get(k) == v for k, v in data.items()):
        print("No catalog or status changes.")
        return
    data["evidence"] = evidence()
    data["changed"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    data["history"] = (
        [
            {
                "date": prev["changed"],
                "reasons": prev["issues"],
                "issues": [k for k in prev["issues"]],
            }
        ]
        + prev.get("history", [])
    )[:12]
    validate_pair(s, data)
    write("source.json", s)
    write("status.json", data)
    print("Catalog", len(apps), "Other projects", len(records), "Review", list(issues))


def gate():
    """Accept only the expected two bounded JSON documents from the read-only runner."""
    import base64

    original = read(OUT / "source.json")
    prior = read(OUT / "status.json")
    validate_pair(original, prior)

    def decode(key):
        raw = base64.b64decode(os.environ[key], validate=True)
        require(0 < len(raw) <= 90000, "transfer size")
        return json.loads(raw, object_pairs_hook=unique)

    s, d = decode("SOURCE_DATA"), decode("STATUS_DATA")
    validate_pair(s, d)
    require(
        d["published"] == prior["published"] and set(d) == set(prior), "snapshot drift"
    )
    require(d["version"] == VERSION, "release mismatch")
    require(date(d["changed"]) >= date(prior["changed"]), "stale status")
    require(
        set(d["markers"]) == set(prior["markers"])
        and all(re.fullmatch("[0-9a-f]{64}", x) for x in d["markers"].values()),
        "marker",
    )
    if s != original or d != prior:
        require(d["evidence"] == evidence(), "wrong run")
        previous = {
            "date": prior["changed"],
            "issues": list(prior["issues"]),
            "reasons": prior["issues"],
        }
        require(
            d["history"] == ([previous] + prior["history"])[:12], "invalid audit trail"
        )
    for old, new in zip(original["apps"], s["apps"], strict=True):
        if old == new:
            continue
        # Permissions describe the new package. A metadata-only edit cannot
        # rewrite the declarations for the same binary.
        if old["versions"][0]["sha256"] == new["versions"][0]["sha256"]:
            require(old["appPermissions"] == new["appPermissions"], "unchanged package")
        require(
            dual.allowed(new, present(appkey(old), new["versions"], new["appPermissions"])),
            "modified metadata",
        )
        v = new["versions"][0]
        before = old["versions"][0]
        if v["sha256"] != before["sha256"]:
            guard(
                before,
                v["version"],
                v["buildVersion"],
                dual.series(v,appkey(new)),
                appkey(new),
            )
            require(date(v["date"]) > date(before["date"]), "older release")
            require(
                (v["version"], v["buildVersion"])
                not in [(x["version"], x["buildVersion"]) for x in old["versions"]],
                "reused version",
            )
            require(
                new["versions"][1:]
                == [x for x in old["versions"] if x["downloadURL"] != v["downloadURL"]][
                    :3
                ],
                "history changed",
            )
        else:
            require(dual.unchanged(old,new,release_notes.copy_only), "history changed")
    write("source.json", s)
    write("status.json", d)


def verify():
    expected = read(OUT / "source.json")
    status = read(OUT / "status.json")
    validate_pair(expected, status)
    # Allow the public branch cache to catch up after a verified push.
    for i in range(18):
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
        except (
            ValueError,
            OSError,
            KeyError,
            TypeError,
            IndexError,
            StopIteration,
            subprocess.SubprocessError,
            UnicodeError,
        ):
            time.sleep(12)
    raise ValueError("Remote verification failed")


def main():
    if sys.argv[1:] == ["gate"]:
        gate()
    elif sys.argv[1:] == ["verify"]:
        verify()
    else:
        require(not sys.argv[1:], "unknown command")
        start = time.monotonic()
        if __name__ == "__main__":
            release_notes.start()
            dual.start()
        run()
        report = read(OUT / "status.json")
        line = (
            f"Checks: {len(report['issues'])} under review · {time.monotonic() - start:.1f}s · "
            f"{METRICS['calls']} requests · {METRICS['packages']} package transfers · "
            f"{METRICS['bytes']} package bytes"
        )
        print(line)
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as report_file:
                print(line, file=report_file)


if __name__ == "__main__":
    main()
