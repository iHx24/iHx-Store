const pw = require("playwright-core"),
  assert = require("node:assert/strict"),
  fs = require("node:fs");
const origin = "https://ihx24.github.io/iHx-Store/";
const engine = process.env.ENGINE || "chromium";
(async () => {
  const browser = await pw[engine].launch(
    engine === "chromium"
      ? {
          executablePath: process.env.CHROME || "/usr/bin/google-chrome",
          args: ["--disable-gpu"],
        }
      : {},
  );
  try {
    const p = await browser.newPage(),
      errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    let s,
      d,
      runs,
      api = true;
    const read = (n) => JSON.parse(fs.readFileSync("docs/" + n + ".json"));
    const run = (event, hours = 0, conclusion = "success") => {
      const time = new Date(Date.now() - hours * 3600000).toISOString();
      return {
        event,
        updated_at: time,
        created_at: time,
        status: "completed",
        conclusion,
      };
    };
    await p.route("**/*", (r) => {
      const u = r.request().url(),
        f = u.split("?")[0].split("/").pop();
      if (u === origin)
        return r.fulfill({ path: "docs/index.html", contentType: "text/html" });
      if (f === "runs")
        return api ? r.fulfill({ json: { workflow_runs: runs } }) : r.abort();
      if (f === "source.json") return s ? r.fulfill({ json: s }) : r.abort();
      if (f === "status.json") return d ? r.fulfill({ json: d }) : r.abort();
      if (["banner.png", "icon.png", "icons22.webp"].includes(f))
        return r.fulfill({ path: "docs/" + f });
      return r.abort();
    });
    const reset = () => {
      s = read("source");
      d = read("status");
      d.issues = Object.fromEntries(
        Object.entries(d.issues).filter(([n, c]) => c !== "pending review"),
      );
      runs = [run("schedule")];
      api = true;
    };
    const show = async () => {
      await p.goto(origin);
      await p.waitForLoadState("networkidle");
      assert.deepEqual(errors, []);
    };
    const count = () => p.locator("article:visible").count();
    reset();
    await show();
    assert.equal(await count(), 12);
    assert.equal(await p.locator(".thumb").count(), 12);
    assert.equal(
      await p.locator("#state.good").count(),
      Object.keys(d.issues).length ? 0 : 1,
    );
    assert.equal(
      await p.locator("#add").getAttribute("href"),
      "altstore://source?url=" +
        encodeURIComponent(
          "https://raw.githubusercontent.com/iHx24/iHx-Store/main/docs/source.json",
        ),
    );
    for (const width of [320, 375, 430, 768, 1024, 1440]) {
      await p.setViewportSize({ width, height: 900 });
      await p.locator("[data-mode=all]").click();
      assert.equal(await count(), 15);
      assert(
        await p.evaluate(() => {
          document.querySelectorAll("details").forEach((x) => (x.open = true));
          return document.documentElement.scrollWidth <= innerWidth;
        }),
        String(width),
      );
    }
    await p.evaluate(
      () => (window.firstCard = document.querySelector("article")),
    );
    await p.fill("#search", "Twitter");
    assert.equal(await count(), 1);
    const link = d.records["NeoFreeBird Twitter"].link;
    assert.equal(
      await p.locator("article:visible a").first().getAttribute("href"),
      "altstore://source?url=" + encodeURIComponent(link),
    );
    await p.fill("#search", "");
    assert(
      await p.evaluate(
        () => window.firstCard === document.querySelector("article"),
      ),
    );
    const cases = {
      hash: () => delete s.apps[0].versions[0].sha256,
      url: () => delete s.apps[0].versions[0].downloadURL,
      lost: () => s.apps.pop(),
      dup: () => s.apps.push(s.apps[0]),
      snapshot: () => (s.apps[0].subtitle += "!"),
      external: () => delete d.records.iPadn,
      invalid: () => (d.records.iPadn.page = "javascript:alert(1)"),
      wrong: () => d.published.pop(),
      future: () => (d.changed = "2099-01-01T00:00:00Z"),
      schema: () => (d.schemaVersion = 99),
      unknown: () => (d.issues.Feather = "unknown"),
      partial: () => (d.issues.Feather = "check failed"),
      pending: () => (d.issues.Sample = "pending review"),
      offline: () => (api = false),
      stale: () => (runs = [run("workflow_dispatch"), run("schedule", 15)]),
      push: () => (runs = [run("push")]),
      failed: () => (runs = [run("push"), run("schedule", 1, "failure")]),
      noStatus: () => (d = null),
      noSource: () => (s = null),
    };
    for (const [key, mutate] of Object.entries(cases)) {
      reset();
      mutate();
      await show();
      assert.equal(await p.locator("#state.good").count(), 0, key);
      if (["hash", "url", "lost", "snapshot"].includes(key))
        assert.equal(await count(), 11, key);
      if (key === "noSource") assert.equal(await count(), 3);
      if (key === "noStatus") assert.equal(await count(), 12);
      if (key === "pending") {
        await p.locator("[data-mode=pending]").click();
        assert.equal(await count(), 1);
      }
    }
    console.log(
      engine,
      "6 viewports, search, split, identity and",
      Object.keys(cases).length,
      "fault cases passed",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
