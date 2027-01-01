# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
"""mbedtls_list.py: which advisories name a version, and how a list that cannot be read is reported (no network)."""

import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
VULN = HERE.parent
ROOT = VULN.parent.parent
sys.path.insert(0, str(VULN))

import mbedtls_list as m  # noqa: E402
import scan  # noqa: E402

FIX = HERE / "fixtures"


def text(affects, not_affected=None, resolution="None.", cve="CVE-2099-0001", severity="HIGH", title="A title"):
    rows = [f"**Title** | {title}", "--- | ---", f"**CVE** | {cve}", f"**Affects** | {affects}"]
    rows += [f"**Not affected** | {not_affected}"] if not_affected else []
    return "\n".join([*rows, f"**Severity** | {severity}", "", "## Resolution", "", resolution, "", "## Work-around", ""])


def hits(affects, *versions, **kw):
    return [m.affected(text(affects, **kw), m.version(v)) for v in versions]


class RangeTests(unittest.TestCase):
    """The ways the upstream list writes a range (forms read on 2026-12-31)."""

    def test_closed_ranges(self):
        for says in ("Mbed TLS 3.2.0 through 3.6.7; Mbed TLS 4.0.0-beta through 4.1.1; Mbed TLS 4.2.0",
                     "All versions of Mbed TLS from 3.2.0 up to 3.6.7; all versions of Mbed TLS from 4.0.0 to 4.1.1; Mbed TLS version 4.2.0",
                     "Mbed TLS versions 3.2.0 up to and including 3.6.7, 4.0.0 to 4.1.1 and 4.2.x",
                     "<ul><li>`a`: Mbed TLS from 3.2.0 up to 3.6.7.</li><li>`b`: Mbed TLS 4.0.0 to 4.1.1, 4.2.0</li></ul>"):
            with self.subTest(says):
                self.assertEqual(hits(says, "3.1.0", "3.2.0", "3.6.7", "3.6.8", "4.1.1", "4.1.2", "4.2.0", "4.3.0"),
                                 [False, True, True, False, True, False, True, False])

    def test_other_forms(self):
        for says, yes, no in (("All versions of Mbed TLS up to 3.6.3 included", "2.28.0", "3.6.4"),
                              ("Mbed TLS through 3.6.7; TF-PSA-Crypto through 4.0.0", "3.6.7", "3.6.8"),
                              ("Mbed TLS before 3.6.4", "3.6.3", "3.6.4"),
                              ("All versions of Mbed TLS up to and including 2.28.6 and 3.5.1", "3.5.1", "3.5.2"),
                              ("Mbed TLS 3.5.0 through 3.6.6, all Mbed TLS 4 versions up to 4.1.0", "4.0.0", "3.6.7"),
                              ("Mbed TLS up to 3.6.6 and earlier; Mbed TLS 4.0.0 and 4.1.0", "4.1.0", "4.1.1")):
            with self.subTest(says):
                self.assertEqual(hits(says, yes, no), [True, False])

    def test_other_projects_do_not_count(self):
        for says in ("TF-PSA-Crypto 1.0.0", "PolarSSL 1.0 and up", "TF-PSA-Crypto up to 9.0.0 and Mbed Crypto 3.6.7"):
            self.assertEqual(hits(says, "3.6.7"), [False], says)

    def test_all_versions_stay_until_the_advisory_names_a_fix(self):
        for says in ("All versions of Mbed TLS", "All versions of PolarSSL and Mbed TLS", "Mbed TLS 3.2.0 and above"):
            with self.subTest(says):
                self.assertEqual(hits(says, "3.6.8", resolution="Use the workaround described above."), [True])
                self.assertEqual(hits(says, "3.6.8", resolution="No change. The text is clearer in 3.6.1."), [True])
                fix = "Affected users should upgrade to Mbed TLS 3.6.3 or\nMbed TLS 2.28.10. TF-PSA-Crypto 1.0.0 has it."
                self.assertEqual(hits(says, "3.6.2", "3.6.3", "3.6.8", "4.0.0", resolution=fix), [True, False, False, False])

    def test_not_affected_takes_an_open_range_off(self):
        kw = {"not_affected": "Mbed TLS 3.6.8 and later 3.6.x versions; Mbed TLS 4.3 and later 4.x versions"}
        self.assertEqual(hits("All versions of Mbed TLS", "3.6.7", "3.6.8", "4.1.0", "4.3.0", **kw), [True, False, True, False])
        self.assertEqual(hits("All versions of Mbed TLS", "3.6.8", not_affected="Mbed TLS 3 something"), [True])

    def test_a_range_wins_over_a_conditional_not_affected(self):
        self.assertEqual(hits("Mbed TLS 3.5.0 to 3.6.6 with driver-only ECC", "3.6.6",
                              not_affected="Mbed TLS 3.5.0 through 3.6.6 with built-in ECC"), [True])

    def test_an_unknown_form_is_listed_for_a_person(self):
        self.assertEqual(hits("Mbed TLS releases of year 3", "3.6.7"), [None])
        self.assertEqual(hits("Some builds", "3.6.7"), [None])
        got = m.advisories({m.PREFIX + "x.md": text("Some builds")}, "3.6.7")
        self.assertTrue(got[0]["summary"].startswith(m.UNREAD))


class ListTests(unittest.TestCase):
    def test_fields(self):
        files = {m.PREFIX + "b.md": text("All versions of Mbed TLS", cve="N/A", severity="Odd", title="`x<br>` " + "y" * 200),
                 m.PREFIX + "a.md": text("All versions of Mbed TLS", severity=" Medium "),
                 "polarssl-security-advisory-2011-01.md": "not read", "index.md": "not read"}
        a, b = m.advisories(files, "3.6.7")
        self.assertEqual(a, {"id": "CVE-2099-0001", "severity": "medium", "summary": "A title",
                             "url": m.PAGE + m.PREFIX + "a/"})
        self.assertEqual((b["id"], b["severity"], len(b["summary"])), (m.PREFIX + "b", "unrated", 160))
        self.assertNotIn("<", b["summary"])

    def test_a_changed_format_is_refused(self):
        for bad in ("# only a heading\n", text("x").replace("**Affects**", "**Versions**")):
            with self.assertRaises(m.ListError):
                m.advisories({m.PREFIX + "a.md": bad}, "3.6.7")
        two = {m.PREFIX + n: text("All versions of Mbed TLS") for n in ("a.md", "b.md")}
        with self.assertRaises(m.ListError):
            m.advisories(two, "3.6.7")
        with self.assertRaises(m.ListError):
            m.advisories({}, "v-next")

    def test_fetch_reads_a_repository_without_a_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "src"
            (src / m.FOLDER).mkdir(parents=True)
            for i in range(3):
                (src / m.FOLDER / f"{m.PREFIX}{i}.md").write_bytes(f"text {i}\n".encode())
            (src / m.FOLDER / "index.md").write_bytes(b"index\n")
            for args in (["init", "-q"], ["add", "."],
                         ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "x"]):
                subprocess.run(["git", "-C", str(src), *args], check=True, capture_output=True)
            local = tuple(a.replace("protocol.https.allow", "protocol.file.allow") for a in m.GIT)
            with mock.patch.object(m, "REPO", src.as_uri()), mock.patch.object(m, "GIT", local):
                with self.assertRaisesRegex(m.ListError, "at least"):
                    m.fetch()
                with mock.patch.object(m, "MIN_ADVISORIES", 3), mock.patch.dict(m.os.environ, {"GIT_DIR": str(ROOT / "no")}):
                    commit, files = m.fetch()
            self.assertRegex(commit, "^[0-9a-f]{40}$")
            self.assertEqual(files, {f"{m.PREFIX}{i}.md": f"text {i}\n" for i in range(3)})

    def test_the_address_is_fixed_and_no_answer_is_unreachable(self):
        self.assertEqual(m.REPO, "https://github.com/Mbed-TLS/mbedtls-docs.git")
        with mock.patch.object(m.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 1)) as run:
            with self.assertRaises(m.Unreachable):
                m.fetch()
        self.assertEqual(run.call_count, 3)
        self.assertEqual(run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertIn(m.REPO, run.call_args.args[0])


class ScanTests(unittest.TestCase):
    def test_merge_keeps_each_advisory_once(self):
        osv = [{"id": "CVE-1", "severity": "critical"}, {"id": "GHSA-x", "severity": "unrated"}]
        up = [{"id": "CVE-1", "severity": "medium"}, {"id": "CVE-2", "severity": "low"}, {"id": "CVE-3", "severity": "high"}]
        got = scan.merged(osv, up, {"GHSA-x": {"CVE-2"}})
        self.assertEqual([(a["id"], a["severity"]) for a in got], [("CVE-1", "critical"), ("GHSA-x", "low"), ("CVE-3", "high")])

    def run_scan(self, error, *flags):
        """main() with every service answering from the fixture, except the Mbed TLS list."""
        fixture = scan.Fixture(FIX / "osv.json")
        stored = (ROOT / scan.DEFAULT_OUT).read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as said, \
             mock.patch.object(scan, "Osv", lambda: fixture), mock.patch.object(scan, "remote_tag_commit", fixture.resolve), \
             mock.patch.object(scan, "gitlink", fixture.pin), mock.patch.object(scan, "remote_latest_tag", fixture.latest), \
             mock.patch.object(m, "fetch", side_effect=error):
            out = pathlib.Path(tmp) / "v.json"
            out.write_text(stored, encoding="utf-8")
            rc = scan.main(["--root", str(ROOT), "--out", str(out), *flags])
            self.assertEqual(out.read_text(encoding="utf-8"), stored)
        return rc, said.getvalue()

    def test_a_list_that_cannot_be_read_fails_the_scan_and_keeps_the_data_of_a_docs_build(self):
        for error in (m.Unreachable("no route"), m.ListError("the format has changed")):
            rc, said = self.run_scan(error)
            self.assertEqual(rc, 2, said)
            self.assertIn("FAILED: the Mbed TLS security advisories cannot be read", said)
            rc, said = self.run_scan(error, "--keep-if-unreachable")
            self.assertEqual(rc, 0, said)
            self.assertIn("is kept", said)

    def test_the_snapshot_names_the_list(self):
        doc = json.loads((ROOT / scan.DEFAULT_OUT).read_text(encoding="utf-8"))
        got = next(c for c in doc["components"] if c["name"] == "mbedtls")["upstream_list"]
        self.assertGreaterEqual(got["read"], m.MIN_ADVISORIES)
        self.assertEqual(got["url"], m.PAGE)


if __name__ == "__main__":
    unittest.main()
