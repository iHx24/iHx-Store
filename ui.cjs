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
      api = true,
      pinned,
      requests = 0;
    const read = (n) => JSON.parse(fs.readFileSync("docs/" + n + ".json"));
    const total = read("status").published.length;
    const run = (event, hours = 0, conclusion = "success") => {
      const time = new Date(Date.now() - hours * 3600000).toISOString();
      return {
        event,
        id: 102,
        head_sha: "a".repeat(40),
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
      if (f === "runs") requests++;
      if (f === "runs")
        return api ? r.fulfill({ json: { workflow_runs: runs } }) : r.abort();
      if (f === "source.json") return s ? r.fulfill({ json: s }) : r.abort();
      if (f === "status.json" && !u.includes("/main/"))
        return r.fulfill({ json: pinned || d });
      if (f === "status.json") return d ? r.fulfill({ json: d }) : r.abort();
      if (
        [
          "contract.js",
          "health221.js",
          "banner.png",
          "icon.png",
          "icons22.webp",
          "sidestore.webp",
          "facet.webp",
          "localdevvpn.webp",
          "aircard.webp",
        ].includes(f)
      )
        return r.fulfill({ path: "docs/" + f });
      return r.abort();
    });
    const reset = () => {
      s = read("source");
      d = read("status");
      d.issues = {};
      d.evidence = { run: "", head: "" };
      for (const [n, kind] of [
        ["iPadn", "announcement"],
        ["LocalDevVPN Builds", "code"],
        ["NeoFreeBird Twitter", "official"],
      ]) {
        const row = d.records[n];
        row.kind = kind;
        row.value = "1.0.0";
        d.manifest.records[n] = require("node:crypto")
          .createHash("sha256")
          .update(JSON.stringify(row))
          .digest("hex");
      }
      runs = [run("schedule")];
      api = true;
      pinned = null;
      requests = 0;
    };
    const show = async (clear = true) => {
      if (clear && p.url().startsWith(origin))
        await p.evaluate(() => sessionStorage.clear());
      await p.goto(origin);
      await p.waitForFunction(
        () => document.body.dataset.ready === "true",
        null,
        { timeout: 7000 },
      );
      assert.deepEqual(errors, []);
    };
    const count = () => p.locator("article:visible").count();
    reset();
    await show();
    assert.equal(await count(), total);
    await p.waitForSelector(".thumb");
    await p.waitForFunction(
      (size) => document.querySelectorAll(".thumb").length === size, total,
    );
    await p.fill("#search", "LocalDevVPN");
    assert.equal(await count(), 2);
    assert.equal(await p.locator("article:visible .thumb").count(), 1);
    await p.fill("#search", "AirCard");
    assert.equal(await count(), 1);
    assert.match(await p.locator("article:visible .thumb").evaluate(el=>el.style.backgroundImage), /aircard[.]webp/);
    await p.fill("#search", "Facet");
    assert.equal(await count(), 1);
    assert.match(await p.locator("article:visible .thumb").evaluate(el=>el.style.backgroundImage), /facet[.]webp/);
    await p.fill("#search", "SideStore");
    assert.equal(await count(), 1);
    const side = s.apps.find((a) => a.name === "SideStore");
    const current = side.versions[0],
      card = p.locator("article:visible");
    assert.equal(await card.locator("strong").textContent(), "SideStore");
    assert.equal(
      await card.locator("em").textContent(),
      current.marketingVersion.split(" (")[0],
    );
    assert.equal(
      await card.getByText("نسخة تجريبية").count(),
      Number(current.marketingVersion.includes("-alpha")),
    );
    assert.ok(
      await card
        .locator(".thumb")
        .evaluate((el) =>
          getComputedStyle(el).backgroundImage.includes("sidestore.webp"),
        ),
    );
    await p.fill("#search", "");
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
      assert.equal(await count(), total + 3);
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
    for (const word of ["سعة البطارية", "سعة البَطَّارِيَّة", "سعة البطـارية"]) {
      await p.fill("#search", word);
      assert.equal(await count(), 1);
      assert.equal(
        await p.locator("article:visible strong").textContent(),
        "BattLab",
      );
      assert.equal(
        await p.locator("#info").textContent(),
        "عدد نتائج البحث · ١",
      );
    }

    await p.fill("#search", "ادارة الملفات");
    assert.ok((await count()) > 0);
    assert.equal(
      await p.locator("article details p[lang=ar][dir=rtl]").count(),
      2 * total,
    );
    assert.equal(await p.locator("article dl").count(), total);
    assert.equal(await p.locator('bdi:text-is("/altsource")').count(), 1);
    assert.equal(
      await p.locator("#stats").textContent(),
      total.toLocaleString("ar-SA-u-nu-arab") + " تطبيقًا في المتجر · ٣ مصادر مستقلة",
    );
    for (const a of s.apps) {
      const box = p
        .locator("article")
        .filter({
          has: p.locator("strong").and(p.getByText(a.name, { exact: true })),
        })
        .first();
      assert.equal(
        await box.locator("div > small").first().textContent(),
        a.subtitle,
      );
      assert.equal(
        await box.locator("details p").first().textContent(),
        a.localizedDescription,
      );
      assert.equal(
        await box.locator("details p").nth(1).textContent(),
        a.versions[0].localizedDescription,
      );
      assert.equal(
        await box.locator("dd").first().textContent(),
        a.versions[0].version,
      );
    }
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
    await show(false);
    assert.equal(requests, 1, "cached repeated view");
    reset();
    d.evidence = { run: "102", head: "a".repeat(40) };
    d.changed = new Date().toISOString();
    runs[0].created_at = d.changed;
    runs[0].updated_at = d.changed;
    pinned = {};
    await show();
    assert.equal(
      await p.locator("#state.good").count(),
      Object.keys(d.issues).length ? 0 : 1,
      "producing run",
    );
    const cases = {
      oldHead: () =>
        (runs[0].created_at = new Date(
          Date.parse(d.changed) - 10000,
        ).toISOString()),
      mismatchedHead: () => (pinned = { ...d, version: "2.2.0" }),
      wrongRun: () => {
        pinned = {};
        d.evidence = { run: "103", head: runs[0].head_sha };
      },
      noManifest: () => delete d.manifest,
      missingMap: () => delete d.manifest.apps,
      emptyMap: () => (d.manifest.apps = {}),
      missingRecords: () => delete d.manifest.records,
      wrongReason: () => (d.issues.Feather = "last-confirmed"),
      invalidValue: () => (d.records.iPadn.value = "wrong"),
      invalidKind: () => (d.records.iPadn.kind = "code"),
      pairedFailures: () => {
        d.issues.Feather = "check failed";
        d.issues.iPadn = "check failed";
      },
      mixedCache: () => (d.manifest.header = "0".repeat(64)),
      date: () => (d.changed = "2026-02-30T00:00:00Z"),
      sideMismatch: () =>
        (s.apps.find((a) => a.name === "SideStore").bundleIdentifier =
          "org.invalid.sidestore"),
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
      if (["hash", "url", "lost", "snapshot", "sideMismatch"].includes(key))
        assert.equal(await count(), total - 1, key);
      if (
        [
          "missingMap",
          "emptyMap",
          "noManifest",
          "missingRecords",
          "mixedCache",
          "noStatus",
        ].includes(key)
      ) {
        assert.equal(await count(), total, key);
        assert.equal(await p.locator("#add").isVisible(), false, key);
        assert.equal(await p.locator("#copy").isDisabled(), true, key);
      }
      if (key === "noSource") assert.equal(await count(), 3);
      if (key === "noStatus") assert.equal(await count(), total);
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
