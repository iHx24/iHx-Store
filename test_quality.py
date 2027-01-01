"""Isolated fault injection. All network and package inputs are synthetic."""

import json
import os
import plistlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import sync as m


class Quality(unittest.TestCase):
    def setUp(self):
        self.s = m.read(m.OUT / "source.json")
        self.d = m.read(m.OUT / "status.json")
        self.lc = next(a for a in self.s["apps"] if a["name"] == "LCSign")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.p = self.root / "sample"
        metrics = patch.dict(m.METRICS)
        metrics.start()
        self.addCleanup(metrics.stop)

    def archive(self, debug=False):
        with zipfile.ZipFile(self.p, "w") as z:
            for prefix in (
                "Payload/Test.app/",
                "Payload/Test.app/PlugIns/Widget.appex/",
            ):
                z.writestr(
                    prefix + "Info.plist",
                    plistlib.dumps(
                        {
                            "CFBundleIdentifier": "org.test",
                            "CFBundleExecutable": "dummy",
                            "NSCameraUsageDescription": "test",
                        }
                    ),
                )
                magic = bytes.fromhex("fade7171")
                blob = plistlib.dumps(
                    {
                        "get-task-allow": debug,
                        "application-identifier": "org.test",
                        "example": True,
                    }
                )
                z.writestr(
                    prefix + "dummy",
                    magic
                    + bytes(4)
                    + magic
                    + (len(blob) + 8).to_bytes(4, "big")
                    + blob,
                )
        return {"size": self.p.stat().st_size, "digest": "sha256:" + m.sha(self.p)}

    def test_archive(self):
        for debug in (True, False):
            item = self.archive(debug)
            _, p = m.inspect_ipa(self.p, "org.test", item)
            self.assertEqual(p["privacy"], {"NSCameraUsageDescription": "test"})
            self.assertEqual(
                p["entitlements"], ["example"] + ["get-task-allow"] * debug
            )
            self.assertRaisesRegex(
                ValueError, "bundle mismatch", m.inspect_ipa, self.p, "org.other", item
            )
            self.assertRaisesRegex(
                ValueError,
                "digest mismatch",
                m.inspect_ipa,
                self.p,
                "org.test",
                dict(item, digest="bad"),
            )

    def test_unsafe_archive(self):
        with zipfile.ZipFile(self.p, "w") as z:
            z.writestr("../file", "")
        self.assertRaisesRegex(
            ValueError,
            "unsafe archive",
            m.inspect_ipa,
            self.p,
            "test",
            {"size": self.p.stat().st_size, "digest": "sha256:" + m.sha(self.p)},
        )

    def test_transport(self):
        self.p.write_bytes(b"test")
        with patch.object(
            m.subprocess,
            "check_output",
            side_effect=[
                b"hello",
                b"Status\nETag: a:b",
                b"https://github.com/",
                b"https://invalid.test",
            ],
        ) as call:
            self.assertEqual(m.request(m.API), b"hello")
            self.assertEqual(
                m.request(self.lc["versions"][0]["downloadURL"], head=True),
                {"etag": "a:b"},
            )
            m.request("https://github.com/", self.p)
            self.assertRaisesRegex(
                ValueError, "unexpected host", m.request, "https://github.com/", self.p
            )
            self.assertRaises(ValueError, m.request, "http://github.com/")
            self.assertEqual(call.call_count, 4)

    def test_mock_releases(self):
        with patch.object(
            m,
            "request",
            side_effect=[
                b'{"apps":[{"version":"1"}]}',
                b"{}",
                b'[{"draft":true},{"draft":false}]',
                b"{}",
            ],
        ):
            self.assertEqual(m.release({"repo": "RXTikTok/rxtiktok.github.io"}), {})
            self.assertFalse(
                m.release({"repo": "test/app", "channel": "preview"})["draft"]
            )
            self.assertEqual(m.release({"repo": "test/app", "channel": "stable"}), {})

    def test_marker(self):
        item = self.archive()
        h = {
            "content-type": "application/zip",
            "etag": "abc",
            "last-modified": "Fri, 25 Dec 2026 06:37:44 GMT",
            "content-length": str(item["size"]),
        }

        def fake(url, path=None, head=False):
            if head:
                return h
            if path:
                return path.write_bytes(self.p.read_bytes())
            return b"https://res.lcsignx.com/LCSign.ipa"

        seed = (self.lc["versions"][0]["downloadURL"], self.p, m.sha(self.p))
        with (
            patch.object(m, "request", side_effect=fake),
            patch.object(m, "package", return_value="fixture"),
        ):
            self.assertEqual(m.publisher("LCSign", None, None, seed)[0], "fixture")
            self.lc["versions"][0]["sha256"] = seed[-1]
            self.assertEqual(m.publisher("LCSign", self.lc, None)[0], self.lc)

    def test_replace_and_recover(self):
        with patch.object(m, "OUT", self.root):
            m.write("sample", self.d)
            stamp = self.p.stat().st_mtime_ns
            m.write("sample", self.d)
            self.assertEqual(stamp, self.p.stat().st_mtime_ns)
            with patch.object(Path, "replace", side_effect=OSError):
                self.assertRaises(OSError, m.write, "sample", {})
            self.assertEqual(list(self.root.iterdir()), [self.p])
            self.assertEqual(m.read(self.p), self.d)

    def test_verify(self):
        with (
            patch.object(m.time, "sleep") as wait,
            patch.object(
                m,
                "request",
                side_effect=[b"{}", json.dumps(self.s), json.dumps(self.d)],
            ),
        ):
            m.verify()
            wait.assert_called_once()
        with (
            patch.object(m.time, "sleep"),
            patch.object(m, "request", side_effect=OSError),
        ):
            self.assertRaisesRegex(ValueError, "Remote", m.verify)

    def test_commands(self):
        for arg in ["gate", "verify"]:
            with (
                patch.object(m.sys, "argv", ["prog", arg]),
                patch.object(m, arg) as call,
            ):
                m.main()
                call.assert_called_once()
        with (
            patch.object(m.sys, "argv", ["prog"]),
            patch.object(m, "run"),
            patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(self.p)}),
        ):
            m.main()
            self.assertIn("requests", self.p.read_text())
            del os.environ["GITHUB_STEP_SUMMARY"]
            m.main()

    def test_contract(self):
        m.validate_pair(self.s, dict(self.d, version="2.3.0"))
        for change in [
            {"schemaVersion": True},
            {"changed": "2099-01-01T00:00:00Z"},
            {"issues": {"BattLab": "unknown"}},
            {"published": []},
            {"manifest": {}},
        ]:
            self.assertRaises(
                ValueError, m.validate_pair, self.s, dict(self.d, **change)
            )

    def test_partial(self):
        saved = {}
        bad = dict(self.lc, subtitle="")
        with (
            patch.dict(m.CAT, {"Pending": {"section": "store"}}),
            patch.object(m, "request", side_effect=OSError),
            patch.object(m, "publisher", return_value=(bad, "0" * 64)),
            patch.object(m, "write", side_effect=lambda k, d: saved.update({k: d})),
        ):
            m.run()
        d = saved["status.json"]
        self.assertEqual(saved["source.json"], self.s)
        self.assertEqual(d["markers"], self.d["markers"])
        self.assertEqual(d["issues"]["Pending"], "pending review")
        m.validate_pair(self.s, d)

    def test_candidate_and_fallback(self):
        saved = {}
        rows = self.d["records"]
        rows["LocalDevVPN Builds"].update(kind="candidate", value="1")
        rows["iPadn"].update(kind="last-confirmed")
        with (
            patch.object(m, "external", side_effect=lambda n: rows[n]),
            patch.object(m, "request", side_effect=OSError),
            patch.object(m, "write", side_effect=lambda k, d: saved.update({k: d})),
        ):
            m.run()
        self.assertEqual(saved["status.json"]["issues"]["LocalDevVPN Builds"], "new candidate")

    def test_empty_history_fixture(self):
        p = {
            "CFBundleShortVersionString": "1",
            "CFBundleVersion": "1",
            "MinimumOSVersion": "15",
        }
        item = {
            "created_at": "2026-01-01T00:00:00Z",
            "digest": "sha256:" + "0" * 64,
            "size": 1,
            "browser_download_url": "https://example.org/sample",
        }
        with (
            patch.object(m, "request") as req,
            patch.object(m, "inspect_ipa", return_value=(p, {})),
        ):
            a = m.package("Feather", item, None)
            self.assertEqual(len(a["versions"]), 1)
            req.assert_called_once()

    def test_label_only(self):
        with (
            patch.dict(
                m.CAT,
                {
                    "Sample": {
                        "section": "monitor",
                        "provider": "label",
                        "repo": "org/sample",
                    }
                },
            ),
            patch.object(m, "request", return_value=b"[]"),
        ):
            self.assertEqual(m.external("Sample")["kind"], "tag")

    def test_reject_unknown_command(self):
        import runpy

        with (
            patch.object(m.sys, "argv", ["sync.py", "typo"]),
            self.assertRaisesRegex(ValueError, "unknown command"),
        ):
            runpy.run_path("sync.py", run_name="__main__")

    def test_approved_snapshot_independent(self):
        self.assertEqual(m.CONTRACT["release"], m.VERSION)
        self.assertEqual(m.CONTRACT["schema"], m.SCHEMA)
        short = m.source(self.s["apps"][:-1])
        self.d.update(
            published=self.d["published"][:-1],
            manifest=m.manifest(short, self.d["records"]),
        )
        self.assertRaisesRegex(
            ValueError, "approved snapshot", m.validate_pair, short, self.d
        )

    def test_inconsistent_issue_codes(self):
        for n, c in [
            ("Feather", "last-confirmed"),
            ("iPadn", "new candidate"),
            ("Unknown", "check failed"),
        ]:
            with self.subTest(n=n):
                self.assertRaises(
                    ValueError, m.validate_pair, self.s, dict(self.d, issues={n: c})
                )

    def test_external_version_semantics(self):
        row = self.d["records"]["iPadn"]
        for value in ("wrong", "1..3", "v2", "1.0\n", ""):
            self.assertRaises(
                ValueError, m.check_record, "iPadn", dict(row, value=value)
            )

    def test_warning_combinations(self):
        import copy

        # Fixed examples. Public status is never mutated or used to choose cases.
        for mask in range(8):
            with self.subTest(mask=mask):
                d = copy.deepcopy(self.d)
                d["issues"] = {}
                d["records"]["iPadn"].update(kind="announcement", value="1.0.0")
                d["records"]["LocalDevVPN Builds"].update(kind="code", value="1.0")
                if mask & 1:
                    d["records"]["iPadn"]["kind"] = "last-confirmed"
                    d["issues"]["iPadn"] = "last-confirmed"
                if mask & 2:
                    d["records"]["LocalDevVPN Builds"].update(
                        kind="candidate", value="v1.0-rc1"
                    )
                    d["issues"]["LocalDevVPN Builds"] = "new candidate"
                if mask & 4:
                    d["issues"]["Feather"] = "check failed"
                d["manifest"] = m.manifest(self.s, d["records"])
                m.validate_pair(self.s, d)
                if mask & 3:
                    d["issues"].clear()
                    self.assertRaisesRegex(
                        ValueError, "missing warning", m.validate_pair, self.s, d
                    )

    def test_evidence(self):
        import base64
        import copy

        proof = {"run": "32", "head": "a" * 40}
        d = copy.deepcopy(self.d)
        d["history"] = (
            [
                {
                    "date": d["changed"],
                    "issues": list(d["issues"]),
                    "reasons": d["issues"],
                }
            ]
            + d["history"]
        )[:12]
        d["evidence"] = proof
        env = {
            "SOURCE_DATA": base64.b64encode(json.dumps(self.s, ensure_ascii=False, indent=2).encode()).decode(),
            "STATUS_DATA": base64.b64encode(json.dumps(d, ensure_ascii=False, indent=2).encode()).decode(),
            "GITHUB_RUN_ID": "33",
            "GITHUB_SHA": proof["head"],
        }
        with patch.dict(os.environ, env), patch.object(m, "write") as writer:
            self.assertRaisesRegex(ValueError, "wrong run", m.gate)
            writer.assert_not_called()
            os.environ["GITHUB_RUN_ID"] = "32"
            m.gate()
            self.assertEqual(writer.call_count, 2)
