"""Read only pre-checked drafts. Never wait for inference or follow a redirect."""
import json
import re
import subprocess
import threading
import time

PENDING = "ملاحظات هذا الإصدار قيد المراجعة."
NO_DETAILS = "لم ينشر المطوّر تفاصيل التغييرات لهذا الإصدار."
DRAFTS = {}


def fetch():
    try:
        raw = subprocess.check_output([
            "curl", "-q", "-fsS", "--max-time", "5", "--max-filesize", "85000",
            "https://ihx-monitor.i7moodzy.workers.dev/notes",
        ], timeout=6, stderr=subprocess.DEVNULL)
        data = json.loads(raw)
        if isinstance(data, dict):
            DRAFTS.update(data)
    except Exception:
        pass  # A later scheduled run or the independent Arabic review can fill gaps.


def start():
    # Never join this thread. Pick up drafts completed while IPAs are checked.
    def poll():
        for _ in range(4):
            fetch()
            time.sleep(6)
    threading.Thread(target=poll, daemon=True).start()


def safe(s):
    return (isinstance(s, str) and 10 <= len(s) <= 1100 and s == s.strip()
            and re.search("[ء-ي]", s) is not None
            and not re.search(r"[<>#`*@\x00-\x09\x0b-\x1f\u202a-\u202e\u2066-\u2069]|https?:|www\.|قيد المراجعة", s, re.I))


def initial(c):
    return "لا تتوفر ملاحظات موثّقة لهذا الإصدار في مصدر التنزيل." if c["provider"] == "publisher" else PENDING


import dual


def fill(apps):
    # Copy on write: the baseline may share objects with the sync result.
    out = []
    for a in apps:
        v = a["versions"][0]
        draft = DRAFTS.get(dual.key(a))
        if (v["localizedDescription"] == PENDING and isinstance(draft, dict)
                and draft.get("sha") == v["sha256"] and draft.get("url") == v["downloadURL"]
                and safe(draft.get("notes")) and a["subtitle"] not in draft["notes"]):
            updated = dict(v, localizedDescription=draft["notes"])
            candidate = dict(a, versions=[updated, *a["versions"][1:]])
            if len(json.dumps(out + [candidate] + apps[len(out)+1:], ensure_ascii=False, indent=2).encode()) < 82000:
                a = candidate
        out.append(a)
    return out


def copy_only(before, after):
    if before == after:
        return True
    v, w = before[0], after[0]
    return (v["localizedDescription"] == PENDING and safe(w["localizedDescription"])
            and dict(v, localizedDescription=w["localizedDescription"]) == w
            and before[1:] == after[1:])
