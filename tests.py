"""Offline acceptance checks. No signing or installation."""

import copy
import json
import unittest
from unittest.mock import patch

import sync as m


class Checks(unittest.TestCase):
    def setUp(self):
        self.s = m.read(m.OUT / "source.json")
        self.d = m.read(m.OUT / "status.json")
        self.a = self.s["apps"][0]
        self.v = self.a["versions"][0]
        self.lc = next(a for a in self.s["apps"] if a["name"] == "LCSign")
        self.lcv = self.lc["versions"][0]

    def test_legacy_history_without_reasons(self):
        self.d["history"] = [{"date": self.d["changed"], "issues": []}]
        m.validate_pair(self.s, self.d)

    def test_verified_note_is_bound_to_the_file(self):
        import release_notes as rn
        self.v["localizedDescription"] = rn.PENDING
        old = copy.deepcopy(self.a)
        note = "• عولج خلل في عرض أسماء التطبيقات."
        draft = dict(sha=self.v["sha256"], url=self.v["downloadURL"], notes=note)
        with patch.dict(rn.DRAFTS, {self.a["name"]:draft}):
            new = rn.fill([self.a])[0]
            self.assertEqual(old, self.a)
            self.assertEqual(new["versions"][0]["localizedDescription"], note)
            self.assertTrue(rn.copy_only(old["versions"], new["versions"]))
            self.assertFalse(rn.copy_only(new["versions"], old["versions"]))
            for change in [dict(sha="0"*64),dict(url="wrong"),dict(notes="<script>عربي</script>")]:
                with patch.dict(draft, change):
                    self.assertEqual(rn.fill([self.a])[0], old)
            new["versions"][0]["size"] += 1
            self.assertFalse(rn.copy_only(old["versions"], new["versions"]))

    def test_late_notes_through_publish_gate(self):
        import release_notes as rn
        base = copy.deepcopy(self.s)
        base["apps"][0]["versions"][0]["localizedDescription"] = rn.PENDING
        previous = copy.deepcopy(self.d)
        previous["manifest"] = m.manifest(base, previous["records"])
        self.d["history"] = ([dict(date=previous["changed"], issues=list(previous["issues"]),
                                    reasons=previous["issues"])] + previous["history"])[:12]
        self.v["localizedDescription"] = "• تحسّن عرض أسماء التطبيقات."
        self.d["manifest"] = m.manifest(self.s, self.d["records"])
        with patch.object(m, "read", side_effect=[base,previous]):
            self.transfer()
        self.v["size"] += 1
        self.d["manifest"] = m.manifest(self.s, self.d["records"])
        with patch.object(m, "read", side_effect=[base,previous]):
            self.assertRaises(ValueError, self.transfer)

    def test_notes_offline(self):
        import release_notes as rn
        with patch.dict(rn.DRAFTS, {}, clear=True), patch.object(rn.subprocess,"check_output",side_effect=OSError):
            rn.fetch()
            self.assertEqual(rn.fill(self.s["apps"]), self.s["apps"])

    def test_schema(self):
        m.validate_pair(self.s, self.d)
        self.assertEqual(set(self.d["records"]), set(m.CAT) - set(m.store()))
        self.assertEqual(self.d["version"], m.VERSION)
        self.assertEqual(self.s["identifier"], "io.github.ihx24.ihxstore")
        self.assertEqual(
            m.ROOT + "source.json",
            "https://raw.githubusercontent.com/iHx24/iHx-Store/main/docs/source.json",
        )
        for k, r in self.d["records"].items():
            self.assertEqual(r["section"], m.CAT[k]["section"])
            for key in ["page", "link", "reference"]:
                self.assertEqual(r.get(key), m.CAT[k].get(key))

    def test_unique_store_identifiers(self):
        ids = [a["bundleIdentifier"] for a in self.s["apps"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(self.s["featuredApps"], ids)

    def test_duplicate_id_even_in_same_repository(self):
        copy_app = dict(m.CAT["NeoFreeBird X"])
        with patch.dict(m.CAT, {"Same repository, different name": copy_app}):
            self.assertRaisesRegex(ValueError, "duplicate id", m.config)

    def test_neofreebird_split(self):
        apps = [
            a for a in self.s["apps"] if a["bundleIdentifier"] == "com.atebits.Tweetie2"
        ]
        self.assertEqual([m.appkey(a) for a in apps], ["NeoFreeBird X"])
        for v in apps[0]["versions"]:
            self.assertIn("/NeoFreeBird-sideloaded-X_", v["downloadURL"])
        self.assertNotIn("NeoFreeBird Twitter", self.d["published"])
        self.assertEqual(
            self.d["records"]["NeoFreeBird Twitter"]["link"],
            "https://raw.githubusercontent.com/NeoFreeBird/app/refs/heads/v7/resources/AltSource.json",
        )

    def test_official_twitter_metadata(self):
        row = {
            "name": "Twitter",
            "bundleIdentifier": "com.atebits.Tweetie2",
            "versions": [{"version": "14.1"}],
        }
        with patch.object(
            m, "request", return_value=json.dumps({"apps": [row]})
        ) as get:
            info = m.external("NeoFreeBird Twitter")
            self.assertEqual(info["value"], "14.1")
            get.assert_called_once_with(info["link"])
            self.assertNotIn("downloadURL", info)

    def test_wrong_twitter_feed_rejected(self):
        row = {
            "name": "X",
            "bundleIdentifier": "com.atebits.Tweetie2",
            "versions": [{"version": "14.1"}],
        }
        with patch.object(m, "request", return_value=json.dumps({"apps": [row]})):
            self.assertRaisesRegex(
                ValueError, "wrong feed variant", m.external, "NeoFreeBird Twitter"
            )

    def test_sidestore_contract(self):
        (app,) = [a for a in self.s["apps"] if a["name"] == "SideStore"]
        self.assertEqual(app["bundleIdentifier"], "com.SideStore.SideStore")
        self.assertNotEqual(app["bundleIdentifier"], m.CAT["SideInstaller"]["bundle"])
        self.assertEqual(m.CAT["SideStore"]["channel"], "latest")
        for v in app["versions"]:
            tag = v["downloadURL"].split("/")[-2]
            self.assertEqual(
                v["downloadURL"],
                f"https://github.com/SideStore/SideStore/releases/download/{tag}/SideStore.ipa",
            )
            m.side_version(v["version"], v["marketingVersion"])

    def test_sidestore_alpha_promotion(self):
        prior = {
            "version": "0.7.0-20260911.328+6032424a",
            "buildVersion": "0700",
            "marketingVersion": "0.7.0-alpha (0.7.0-20260911.328+6032424a)",
        }
        m.guard(prior, "0.7.0", "0700", "0.7.0", "SideStore")
        m.guard(
            prior, "0.7.0-20260912.329+abcdef00", "0700", "0.7.0-alpha", "SideStore"
        )
        self.assertRaisesRegex(
            ValueError,
            "older release",
            m.guard,
            prior,
            "0.6.4",
            "999",
            "0.6.4",
            "SideStore",
        )
        self.assertRaisesRegex(
            ValueError,
            "version review",
            m.guard,
            prior,
            "0.7.0",
            "0701",
            "0.8.0",
            "SideStore",
        )
        self.assertRaisesRegex(
            ValueError,
            "version review",
            m.guard,
            prior,
            "nightly",
            "0711",
            "nightly",
            "SideStore",
        )
        self.assertRaisesRegex(
            ValueError,
            "older release",
            m.guard,
            prior,
            prior["version"],
            "0700",
            "0.7.0-alpha",
            "SideStore",
        )

    def test_sidestore_rejects_preview(self):
        for flag in ("prerelease", "draft"):
            self.assertRaisesRegex(
                ValueError,
                "not stable",
                m.asset,
                m.CAT["SideStore"],
                {"draft": flag == "draft", "prerelease": flag == "prerelease"},
            )

    def test_sidestore_cached(self):
        app = next(a for a in self.s["apps"] if a["name"] == "SideStore")
        v = app["versions"][0]
        item = {
            "size": v["size"],
            "digest": "sha256:" + v["sha256"],
            "browser_download_url": v["downloadURL"],
        }
        with patch.object(m, "request") as http:
            self.assertEqual(
                m.package("SideStore", item, v["downloadURL"].split("/")[-2], app), app
            )
            http.assert_not_called()

    def test_duplicate(self):
        self.s["apps"].append(self.a)
        self.assertRaises(ValueError, m.validate, self.s)

    def test_bundle(self):
        self.a["bundleIdentifier"] = "other"
        self.assertRaises(ValueError, m.validate, self.s)

    def test_host(self):
        self.v["downloadURL"] = self.v["downloadURL"].replace(
            "github.com", "github.com.invalid"
        )
        self.assertRaises(ValueError, m.validate, self.s)

    def test_hash(self):
        self.v["sha256"] = ""
        self.assertRaises(ValueError, m.validate, self.s)

    def test_duplicate_version(self):
        self.a["versions"].append(self.v)
        self.assertRaises(ValueError, m.validate, self.s)

    def test_cache(self):
        item = {
            "digest": "sha256:" + self.v["sha256"],
            "browser_download_url": self.v["downloadURL"],
            "size": self.v["size"],
        }
        with patch.object(m, "request") as http:
            self.assertEqual(self.a, m.package(self.a["name"], item, "v1", self.a))
            http.assert_not_called()

    def test_aircard_standard_only(self):
        c=m.CAT["AirCard"]
        app=next(a for a in self.s["apps"] if a["bundleIdentifier"]==c["bundle"])
        self.assertEqual(c["repo"], "missuo/aircard-ios")
        self.assertEqual(app["developerName"], "missuo")
        for v in app["versions"]:
            self.assertTrue(v["downloadURL"].endswith("/AirCard.ipa"))
        for name in ["AirCard-unsigned.ipa","AirCard.tipa","AirCard-hotd0g-only.ipa","AirCardXipa"]:
            self.assertIsNone(m.re.fullmatch(c["pattern"],name))

    def test_authorized_mirror(self):
        c=m.CAT["LocalDevVPN"]
        a=next(x for x in self.s["apps"] if x["bundleIdentifier"]==c["bundle"])
        v=a["versions"][0]
        path=m.Path("packages/LocalDevVPN/1.4.0-1/LocalDevVPN-fakesigned.ipa")
        info,perms=m.inspect_ipa(path,c["bundle"],dict(size=v["size"],digest="sha256:"+v["sha256"]))
        self.assertEqual((info["CFBundleShortVersionString"],str(info["CFBundleVersion"])),(v["version"],v["buildVersion"]))
        self.assertEqual(perms,a["appPermissions"])
        for k in ["version","buildVersion","sha256","downloadURL"]:
            with patch.dict(v,{k:"changed"}),self.assertRaisesRegex(ValueError,"unapproved mirror"):
                m.validate(self.s)

    def test_offline(self):
        saved = {}
        with (
            patch.object(m, "request", side_effect=OSError),
            patch.object(m, "write", side_effect=lambda k, d: saved.update({k: d})),
        ):
            m.run()
        if not saved:
            saved = {"source.json": self.s, "status.json": self.d}
        self.assertEqual(saved["source.json"], self.s)
        self.assertEqual(
            set(saved["status.json"]["issues"]),
            {n for n,c in m.CAT.items() if c["provider"]!="pinned"},
        )
        self.assertEqual(saved["status.json"]["markers"], self.d["markers"])
        self.assertEqual(saved["status.json"]["issues"]["iPadn"], "last-confirmed")
        self.assertEqual(
            saved["status.json"]["records"]["iPadn"]["kind"], "last-confirmed"
        )

    def test_replace(self):
        with patch.object(
            m,
            "inspect_ipa",
            return_value=(
                {
                    "CFBundleShortVersionString": self.v["version"],
                    "CFBundleVersion": self.v["buildVersion"],
                },
                {},
            ),
        ):
            self.assertRaisesRegex(
                ValueError,
                "reused version",
                m.package,
                self.a["name"],
                {"digest": "sha256:" + "1" * 64},
                "v1",
                self.a,
                "test",
            )

    def test_new_permissions(self):
        for perms in [
            {"entitlements": ["new"], "privacy": {"NSCameraUsageDescription": "Scan"}},
            {"entitlements": [], "privacy": {}},
        ]:
            with self.subTest(perms=perms), patch.object(
                m, "inspect_ipa",
                return_value=({"CFBundleShortVersionString": "9000",
                               "CFBundleVersion": "38", "MinimumOSVersion": "16.0"}, perms),
            ):
                app = m.package(
                    self.a["name"],
                    {"digest": "sha256:" + "1" * 64, "size": 100,
                     "created_at": (m.date(self.v["date"]) + m.dt.timedelta(seconds=1)).isoformat(),
                     "browser_download_url": self.v["downloadURL"]},
                    "v9000", self.a, "test",
                )
                self.assertEqual(app["appPermissions"], perms)

    def test_private_source_not_public(self):
        self.assertNotIn("/altsource?", json.dumps(self.d))
        with patch.dict(m.CAT["iPadn"], {"page": "https://example.org/?token=private"}):
            self.assertRaises(ValueError, m.config)

    def test_announcement(self):
        with patch.object(
            m,
            "request",
            return_value="iPadn v8.1.10 正式版更新日志 iPadn v8.1.9 正式版更新日志".encode(),
        ):
            self.assertEqual(m.external("iPadn")["value"], "8.1.10")

    def test_latest_code_not_package(self):
        with patch.object(
            m, "request", side_effect=[b"[]", b"MARKETING_VERSION = 1.4.0"]
        ):
            r = m.external("LocalDevVPN Builds")
            self.assertEqual((r["kind"], r["value"]), ("code", "1.4.0"))

    def test_candidate_held(self):
        with patch.object(
            m,
            "request",
            return_value=json.dumps(
                [
                    {
                        "draft": False,
                        "tag_name": "v1",
                        "assets": [{"name": "example.ipa"}],
                    }
                ]
            ).encode(),
        ):
            self.assertEqual(m.external("LocalDevVPN Builds")["kind"], "candidate")
        self.assertNotIn("LocalDevVPN Builds", m.store())

    def test_lc_guard(self):
        self.assertRaises(ValueError, m.lc_url, self.lcv["downloadURL"] + "x")

    def test_lc_html(self):
        with patch.object(
            m,
            "request",
            side_effect=[
                b"https://res.lcsignx.com/LCSign.ipa",
                {"content-type": "text/html"},
            ],
        ):
            self.assertRaisesRegex(
                ValueError, "html", m.publisher, "LCSign", self.lc, ""
            )

    def test_lc_unchanged(self):
        h = {
            "content-type": "application/octet-stream",
            "last-modified": "Fri, 25 Dec 2026 06:37:44 GMT",
            "etag": "a",
            "content-length": str(self.lcv["size"]),
        }
        marker = m.hashlib.sha256(
            ("a|2026-12-25T06:37:44Z|" + h["content-length"]).encode()
        ).hexdigest()
        with patch.object(
            m, "request", side_effect=[b"https://res.lcsignx.com/LCSign.ipa", h]
        ) as req:
            self.assertEqual(m.publisher("LCSign", self.lc, marker), (self.lc, marker))
            self.assertEqual(req.call_count, 2)

    def test_lc_history(self):
        p = {
            "CFBundleShortVersionString": "45",
            "CFBundleVersion": "46",
            "MinimumOSVersion": "16.0",
        }
        item = {
            "digest": "sha256:" + "1" * 64,
            "created_at": (
                m.date(self.lcv["date"]) + m.dt.timedelta(seconds=1)
            ).isoformat(),
            "browser_download_url": self.lcv["downloadURL"],
            "size": 100,
        }
        with patch.object(
            m, "inspect_ipa", return_value=(p, self.lc["appPermissions"])
        ):
            new = m.package("LCSign", item, None, self.lc, "test")
            self.assertEqual(len(new["versions"]), 1)

    def test_previews_opt_in(self):
        v = self.v
        tag = v["downloadURL"].split("/")[-2]
        d = {
            "draft": False,
            "prerelease": True,
            "tag_name": tag,
            "assets": [
                {
                    "name": v["downloadURL"].split("/")[-1],
                    "state": "uploaded",
                    "browser_download_url": v["downloadURL"],
                    "digest": "sha256:" + v["sha256"],
                }
            ],
        }
        c = copy.copy(m.CAT[self.a["name"]])
        c["channel"] = "stable"
        self.assertRaises(ValueError, m.asset, c, d)
        c["channel"] = "preview"
        self.assertEqual(m.asset(c, d)[1], tag)

    def test_schedule(self):
        s = m.Path(".github/workflows/sync.yml").read_text()
        self.assertEqual(s.count("cron:"), 1)
        self.assertIn("15 5,17 * * *", s)
        self.assertIn("workflow_dispatch:", s)

    def test_downgrade_new_timestamp(self):
        with (
            patch.object(
                m,
                "inspect_ipa",
                return_value=(
                    {"CFBundleShortVersionString": "0.0.0", "CFBundleVersion": "1"},
                    self.a["appPermissions"],
                ),
            ),
            self.assertRaisesRegex(ValueError, "older release"),
        ):
            m.package(
                self.a["name"],
                {
                    "digest": "sha256:" + "0" * 64,
                    "created_at": (
                        m.date(self.v["date"]) + m.dt.timedelta(seconds=1)
                    ).isoformat(),
                },
                "v99",
                self.a,
                "sample",
            )

    def test_build_reset(self):
        m.guard(
            {"version": "1", "buildVersion": "80", "marketingVersion": "1"},
            "2",
            "1",
            "2",
        )

    def test_marketing_rollback(self):
        self.assertRaisesRegex(
            ValueError,
            "older release",
            m.guard,
            {"version": "1", "buildVersion": "2", "marketingVersion": "2.10"},
            "2",
            "1",
            "2.9",
        )

    def test_build_rollback(self):
        self.assertRaisesRegex(
            ValueError,
            "older release",
            m.guard,
            {"version": "1", "buildVersion": "10", "marketingVersion": "1"},
            "1.0",
            "9",
            "1.1",
        )

    def test_unknown_scheme(self):
        self.assertRaisesRegex(
            ValueError, "version review", m.guard, self.v, "9", "1", "nightly"
        )

    def test_arabic_decimals(self):
        c = m.CAT[self.a["name"]]
        with patch.dict(
            c, ar="يدعم الإصدارات من 16.0 إلى 17.2.1. تحقّق من إصدار النظام."
        ):
            self.assertEqual(m.present(self.a["name"], [], {})["subtitle"], c["ar"])

    def test_required_fields(self):
        for field in [
            "marketingVersion",
            "localizedDescription",
            "date",
            "minOSVersion",
            "buildVersion",
        ]:
            with (
                self.subTest(field=field),
                patch.dict(self.v, {field: " "}),
                self.assertRaises(ValueError),
            ):
                m.validate(self.s)

    def test_empty_privacy(self):
        self.a["appPermissions"]["privacy"] = {"NSCameraUsageDescription": " "}
        self.assertRaises(ValueError, m.validate, self.s)

    def test_incomplete_status(self):
        self.d["records"].pop("iPadn")
        self.assertRaises(ValueError, m.validate_pair, self.s, self.d)

    def test_schema_version(self):
        self.d["schemaVersion"] = 99
        self.assertRaises(ValueError, m.validate_pair, self.s, self.d)

    def test_lost_app(self):
        self.s["apps"].pop()
        self.assertRaises(ValueError, m.validate_pair, m.source(self.s["apps"]), self.d)

    def test_pending_isolated(self):
        saved = {}
        fixture = dict(m.CAT[self.a["name"]], bundle="org.example.unpublished")
        with (
            patch.dict(m.CAT, {"Fixture": fixture}),
            patch.object(m, "request", side_effect=OSError),
            patch.object(m, "write", side_effect=lambda k, d: saved.update({k: d})),
        ):
            m.run()
        self.assertEqual(saved["source.json"], self.s)
        self.assertEqual(saved["status.json"]["issues"]["Fixture"], "pending review")
        self.assertEqual(saved["status.json"]["markers"], self.d["markers"])

    def test_no_change_no_write(self):
        def package(name, *args):
            return next(a for a in self.s["apps"] if m.appkey(a) == name)

        if self.d["issues"]:
            self.d["issues"] = {}

        def load(path):
            return self.d if path.name == "status.json" else self.s

        with (
            patch.object(m, "read", side_effect=load),
            patch.object(
                m, "external", side_effect=lambda k: dict(self.d["records"][k])
            ),
            patch.object(m, "release", return_value={}),
            patch.object(m, "asset", return_value=({}, "")),
            patch.object(m, "package", side_effect=package),
            patch.object(
                m, "publisher", return_value=(self.lc, self.d["markers"]["LCSign"])
            ),
            patch.object(m, "write") as out,
        ):
            for row in self.d["records"].values():
                if row["kind"] in ("candidate", "last-confirmed"):
                    row["kind"] = (
                        "code" if row["kind"] == "candidate" else "announcement"
                    )
                    row["value"] = "1.0.0"
            self.d["manifest"] = m.manifest(self.s, self.d["records"])
            for n in set(m.store()) - set(self.d["published"]):
                self.d["issues"][n] = "pending review"
            m.run()
            out.assert_not_called()

    def transfer(self):
        import base64
        import os

        env = {
            k: base64.b64encode(json.dumps(v, ensure_ascii=False, indent=2).encode()).decode()
            for k, v in (("SOURCE_DATA", self.s), ("STATUS_DATA", self.d))
        }
        with (
            patch.dict(os.environ, env),
            patch.object(m, "evidence", return_value=self.d["evidence"]),
            patch.object(m, "write") as writer,
        ):
            m.gate()
            self.assertEqual(writer.call_count, 2)

    def test_metadata_only(self):
        self.d["history"] = (
            [
                {
                    "date": self.d["changed"],
                    "issues": list(self.d["issues"]),
                    "reasons": self.d["issues"],
                }
            ]
            + self.d["history"]
        )[:12]
        key = self.a["name"]
        with patch.dict(m.CAT[key], {"ar": "عنوان تجريبي"}):
            self.s["apps"][0] = m.present(
                key, self.a["versions"], self.a["appPermissions"]
            )
            self.d["manifest"] = m.manifest(self.s, self.d["records"])
            self.transfer()

    def test_gate_transition(self):
        self.d["history"] = (
            [
                {
                    "date": self.d["changed"],
                    "issues": list(self.d["issues"]),
                    "reasons": self.d["issues"],
                }
            ]
            + self.d["history"]
        )[:12]
        self.lc["appPermissions"] = {
            "entitlements": ["example.new"],
            "privacy": {"NSCameraUsageDescription": "Scan"},
        }
        self.lcv.update(
            version="99999",
            buildVersion="99999",
            marketingVersion="99999",
            date=(m.date(self.lcv["date"]) + m.dt.timedelta(seconds=1)).isoformat(),
            sha256="a" * 64,
        )
        self.d["manifest"] = m.manifest(self.s, self.d["records"])
        self.transfer()
        self.lcv["version"] = "0"
        self.d["manifest"] = m.manifest(self.s, self.d["records"])
        self.assertRaises(ValueError, self.transfer)

    def test_gate_bad_history(self):
        self.d["history"] = []
        self.d["issues"] = {**self.d["issues"], "BattLab": "check failed"}
        self.assertRaises(ValueError, self.transfer)

    def test_gate_preserves_markers(self):
        self.d["markers"] = {}
        self.assertRaises(ValueError, self.transfer)

    def test_gate_partial_status(self):
        self.d["history"] = (
            [
                {
                    "date": self.d["changed"],
                    "issues": list(self.d["issues"]),
                    "reasons": self.d["issues"],
                }
            ]
            + self.d["history"]
        )[:12]
        self.d["issues"] = {**self.d["issues"], "BattLab": "check failed"}
        self.transfer()

    def test_gate_snapshot(self):
        self.transfer()

    def test_gate_rejects_rewriting_permissions_for_same_file(self):
        self.a["appPermissions"]["entitlements"].append("unknown")
        self.d["manifest"] = m.manifest(self.s, self.d["records"])
        self.d["history"] = ([{"date": self.d["changed"], "issues": list(self.d["issues"]),
                               "reasons": self.d["issues"]}] + self.d["history"])[:12]
        self.assertRaisesRegex(ValueError, "unchanged package", self.transfer)

    def test_gate_external_link(self):
        self.d["records"]["iPadn"]["page"] = "https://example.org"
        self.assertRaises(ValueError, self.transfer)

    def test_least_privilege(self):
        y = m.Path(".github/workflows/sync.yml").read_text()
        scan, publish = y.split("\n  publish:")
        self.assertNotIn("contents: write", scan)
        self.assertIn("contents: read", scan)
        self.assertIn("persist-credentials: false", scan)
        self.assertNotIn("Check publishers", publish)
        self.assertIn("sync.py gate", publish)
        self.assertNotIn("git push --force", publish)


class EditorialTests(unittest.TestCase):
    def setUp(self):
        self.s, self.d = (m.read(m.OUT / f) for f in ("source.json", "status.json"))
        self.c = copy.deepcopy(m.CAT["BattLab"])
        context = patch.dict(m.CAT, {"BattLab": self.c})
        context.start()
        self.addCleanup(context.stop)

    def test_current_arabic(self):
        for a in self.s["apps"]:
            v = a["versions"][0]
            self.assertIn("أبرز المزايا", a["localizedDescription"])
            self.assertNotIn(a["subtitle"], v["localizedDescription"])
            self.assertRegex(v["localizedDescription"], "[ء-ي]")
            self.assertEqual(a["localizedDescription"], m.CAT[m.appkey(a)]["descriptionAR"])

    def test_first_review_is_optional(self):
        import editorial
        self.c.pop("reviewAR", None)
        self.assertFalse(editorial.apply(self.s, self.d))

    def test_no_rewrite(self):
        import editorial
        self.assertFalse(editorial.apply(self.s, self.d))

    def test_wrong_build_never_reused(self):
        import editorial
        for key in ("sha256", "version", "buildVersion"):
            with patch.dict(self.c["reviewAR"], {key: "other", "notes": "نص مختلف"}):
                self.assertFalse(editorial.apply(self.s, self.d))

    def test_reject_link_and_duplicate(self):
        import editorial
        for text in ("رابط https://example.org", self.c["ar"], "", "English", "<b>تغيير</b>"):
            with patch.dict(self.c["reviewAR"], {"notes": text}):
                with self.assertRaises(ValueError):
                    editorial.apply(self.s, self.d)

    def test_only_reviewed_text(self):
        import editorial
        before = copy.deepcopy(self.s)
        self.c["reviewAR"]["notes"] = "تغيّر وصف الإصدار للاختبار."
        a = next(x for x in before["apps"] if x["name"] == "BattLab")
        if a["versions"][0]["sha256"] != self.c["reviewAR"]["sha256"]:
            self.assertFalse(editorial.apply(self.s, self.d))
            return
        a["versions"][0]["localizedDescription"] = self.c["reviewAR"]["notes"]
        self.assertTrue(editorial.apply(self.s, self.d))
        self.assertEqual(before, self.s)
        self.assertFalse(editorial.apply(self.s, self.d))


def load_tests(loader, suite, pattern):
    import test_quality

    suite.addTests(loader.loadTestsFromModule(test_quality))
    return suite


class DualSync(unittest.TestCase):
    def test_publisher_metadata_is_independent_of_package(self):
        a=copy.deepcopy(next(x for x in self.data() if m.appkey(x)=="Cyanide Terminus"))
        c=m.CAT[m.appkey(a)]
        v=a["versions"][0]
        w=dict(v,minOSVersion="27.0",localizedDescription="unreviewed")
        x=dict(a,name="New title",versions=[w],localizedDescription="unreviewed",appPermissions={})
        out,row=m.dual.overlay(a,c,{"apps":[x]})
        self.assertEqual(row["mode"],"matched")
        self.assertEqual(out["name"],"New title")
        self.assertEqual(m.appkey(out),"Cyanide Terminus")
        self.assertEqual(out["localizedDescription"],a["localizedDescription"])
        self.assertEqual(out["appPermissions"],a["appPermissions"])
        self.assertEqual(out["versions"][0]["localizedDescription"],v["localizedDescription"])
        self.assertTrue(m.dual.unchanged(a,out,m.release_notes.copy_only))
        w["downloadURL"]="https://example.org/fake.ipa"
        self.assertEqual(m.dual.overlay(a,c,{"apps":[x]})[0],a)
        w.update(downloadURL=v["downloadURL"],size=1)
        self.assertEqual(m.dual.overlay(a,c,{"apps":[x]})[0]["versions"],a["versions"])
        self.assertRaises(ValueError,m.dual.overlay,a,c,{"apps":[x,x]})

    def data(self):
        return m.read(m.OUT/"source.json")["apps"]

    def test_all_registered_apps(self):
        for a in self.data():
            c=m.CAT[m.appkey(a)]
            self.assertEqual(c["bundle"],a["bundleIdentifier"])
            self.assertTrue(m.dual.valid(a,c))
            if c["provider"]=="github":
                self.assertTrue(m.dual.feed(c))
                self.assertIsNone(m.dual.image("https://example.net/icon.png",c))
        self.assertEqual(m.dual.feed(dict(repo="example/new",provider="github")),
                         "https://raw.githubusercontent.com/example/new/main/source.json")


if __name__ == "__main__":
    unittest.main()
