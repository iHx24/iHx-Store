"use strict";
// Cache only the small public run summary. Never cache source data or errors.
async function recentRuns(read, snapshot, fresh = false) {
  const key = "ihx221.runs",
    now = Date.now();
  try {
    const hit = JSON.parse(sessionStorage.getItem(key));
    if (
      !fresh && hit?.snapshot === snapshot &&
      slotInfo(now,hit.rows).next &&
      now >= hit.saved &&
      now - hit.saved < 90000 &&
      Array.isArray(hit.rows)
    )
      return { workflow_runs: hit.rows };
  } catch {}
  const result = await read(
    "https://api.github.com/repos/iHx24/iHx-Store/actions/workflows/sync.yml/runs?branch=main&per_page=50",
  );
  const rows = result.workflow_runs.map(
    ({
      id,
      event,
      created_at,
      updated_at,
      run_started_at,
      head_sha,
      status,
      conclusion,
    }) => ({
      id,
      event,
      created_at,
      updated_at,
      run_started_at,
      head_sha,
      status,
      conclusion,
    }),
  );
  if (!fresh && rows.length && rows.every((r) => r.status === "completed")) {
    try {
      sessionStorage.setItem(
        key,
        JSON.stringify({ snapshot, saved: now, rows }),
      );
    } catch {}
  }
  return { workflow_runs: rows };
}
async function confirmsSnapshot(run, status, read) {
  if (
    !/^[0-9a-f]{40}$/.test(run.head_sha) ||
    !Number.isSafeInteger(run.id) ||
    run.id <= 0
  )
    return false;
  const start = Date.parse(run.run_started_at || run.created_at),
    changed = Date.parse(status.changed);
  if (!Number.isFinite(start) || start > Date.parse(run.updated_at))
    return false;
  // A run that produced a change started on the parent of its data commit.
  if (
    status.evidence.run === String(run.id) &&
    status.evidence.head === run.head_sha &&
    start <= changed
  )
    return true;
  if (start < changed) return false;
  const pinned = await read(
    "https://raw.githubusercontent.com/iHx24/iHx-Store/" +
      run.head_sha +
      "/docs/status.json",
    true,
  );
  return JSON.stringify(pinned) === JSON.stringify(status);
}
function issueFits(name, code, records) {
  if (Object.hasOwn(records, name))
    return (
      code === "check failed" || contract.warnings[records[name]?.kind] === code
    );
  if (Object.hasOwn(contract.approved, name))
    return !["pending review", "new candidate", "last-confirmed"].includes(
      code,
    );
  return code === "pending review";
}
function validExternal(name, row) {
  return (
    contract.kinds[name].includes(row.kind) &&
    typeof row.value === "string" &&
    row.value.length <= 64 &&
    new RegExp(
      "^(?:" +
        (contract.versions[row.kind] || contract.versions.default) +
        ")$",
    ).test(row.value)
  );
}

// A missed slot must remain visible until a real scheduled run is recorded.
function slotInfo(now, runs) {
  const period = 43200000, offset = 315 * 60000;
  const start = Math.floor((now-offset)/period)*period+offset;
  const current = runs?.find(x => x.event==="schedule" &&
    Date.parse(x.created_at)>=start && Date.parse(x.created_at)<=now+5000);
  const minutes = Math.floor((now-start)/60000);
  if (!runs) return {label:"جارٍ التحقق من موعد الفحص الشامل"};
  if (!current) return {label: minutes ?
    "لم يُسجَّل بدء الفحص الشامل منذ الموعد · "+minutes.toLocaleString("ar-SA-u-nu-arab")+" د" :
    "حان موعد الفحص الشامل · بانتظار تسجيل البدء"};
  if (current.status!=="completed")
    return {label:current.status==="in_progress"?"الفحص المجدول قيد التنفيذ":"الفحص المجدول في الانتظار"};
  if (current.conclusion!=="success") return {label:"لم ينجح الفحص المجدول الأخير"};
  return {next:start+period};
}
