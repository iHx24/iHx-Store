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

    def test_schema(self):
        m.validate(self.s)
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

    def test_offline(self):
        saved = {}
        with (
            patch.object(m, "request", side_effect=OSError),
            patch.object(m, "write", side_effect=lambda k, d: saved.update({k: d})),
        ):
            m.run()
        self.assertEqual(saved["source.json"], self.s)
        self.assertEqual(
            set(saved["status.json"]["issues"]),
            {k for k, c in m.CAT.items() if c["provider"] != "personal"},
        )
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
        with patch.object(
            m,
            "inspect_ipa",
            return_value=(
                {"CFBundleShortVersionString": "9000", "CFBundleVersion": "38"},
                {"entitlements": ["new"]},
            ),
        ):
            self.assertRaisesRegex(
                ValueError,
                "permission change",
                m.package,
                self.a["name"],
                {"digest": "sha256:" + "1" * 64},
                "v1",
                self.a,
                "test",
            )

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
            r = m.external("LocalDevVPN")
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
            self.assertEqual(m.external("LocalDevVPN")["kind"], "candidate")
        self.assertNotIn("LocalDevVPN", m.store())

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
        item = dict(
            digest="sha256:" + "1" * 64,
            created_at="2099-02-03T00:00:00Z",
            browser_download_url=self.lcv["downloadURL"],
            size=100,
        )
        with patch.object(
            m, "inspect_ipa", return_value=(p, self.lc["appPermissions"])
        ):
            new = m.package("LCSign", item, None, self.lc, "test")
            self.assertEqual(len(new["versions"]), 1)

    def test_previews_opt_in(self):
        v = self.v
        tag = v["downloadURL"].split("/")[-2]
        d = dict(
            draft=False,
            prerelease=True,
            tag_name=tag,
            assets=[
                dict(
                    name=v["downloadURL"].split("/")[-1],
                    state="uploaded",
                    browser_download_url=v["downloadURL"],
                    digest="sha256:" + v["sha256"],
                )
            ],
        )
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


if __name__ == "__main__":
    unittest.main()
