"""Apply reviewed Arabic copy to existing records only. No network access."""
import re
import sync as m


def apply(s, d):
    m.validate_pair(s, d)
    for a in s["apps"]:
        c = m.CAT[m.appkey(a)]
        v = a["versions"][0]
        review = c.get("reviewAR") or {}
        if any(review.get(k) != v[k] for k in ("sha256", "version", "buildVersion")):
            continue
        fields = c["ar"], c["descriptionAR"], review["notes"]
        for value in fields:
            m.require(
                value == value.strip() and re.search("[ء-ي]", value)
                and not re.search(r"https?://|[<>]|[\x00-\x09\x0b-\x1f]", value),
                "invalid editorial text",
            )
        m.require(len(set(fields)) == 3 and c["ar"] not in review["notes"]
                  and "قيد المراجعة" not in review["notes"], "duplicate copy")
        a["subtitle"], a["localizedDescription"], v["localizedDescription"] = fields
    manifest = m.manifest(s, d["records"])
    if manifest == d["manifest"]:
        return False
    prior = dict(date=d["changed"], issues=list(d["issues"]), reasons=d["issues"])
    d.update(manifest=manifest, history=([prior] + d["history"])[:12],
             changed=m.dt.datetime.now(m.dt.UTC).isoformat(timespec="seconds"),
             evidence={"run": "", "head": ""})
    m.validate_pair(s, d)
    m.require(len(m.json.dumps(s, ensure_ascii=False, indent=2).encode()) < 90000,
              "source too large")
    return True


if __name__ == "__main__":
    source, status = (m.read(m.OUT / f) for f in ("source.json", "status.json"))
    if apply(source, status):
        m.write("source.json", source)
        m.write("status.json", status)
