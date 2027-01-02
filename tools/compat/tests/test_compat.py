# Tests of tools/compat: the range rules, the record rules on a throwaway repository, and the files of this one.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compat  # noqa: E402

KB = {"tag": "v0.1.0-rc.6", "commit": "a" * 40}
LOCK = "drivers:\n  - name: abc\n    repo: o/driver-abc\n    tag: v0.1.0-rc.2\n    commit: " + "b" * 40 + "\n"


def record(tag="v0.1.0-rc.3", arm="pass"):
    checks = {n: {"result": "pass", "compiler": "c", "detail": "ok"} for n in ("gcc", "clang", "cortex-m")}
    checks["cortex-m"]["result"] = arm
    return {"driver": {"tag": tag, "commit": "b" * 40}, "run": None, "result": compat.overall(checks), "checks": checks}


class Ranges(unittest.TestCase):
    def test_in_range(self):
        r = ">=0.1.0-rc.2 <0.2.0"
        for version, want in (("0.1.0-rc.1", False), ("0.1.0-rc.2", True), ("0.1.0", True), ("0.1.9", True),
                              ("0.2.0-rc.1", False), ("0.2.0", False), ("main", False)):
            self.assertEqual(compat.in_range(version, r), want, version)
        self.assertTrue(compat.in_range("1.9.0", ">=1.2.0 <2.0.0"))
        self.assertFalse(compat.in_range("2.0.0-rc.1", ">=1.2.0 <2.0.0"))

    def test_bad_ranges(self):
        for text in (">=0.1.0", ">=0.1.0 <0.3.0", ">=1.0.0 <1.1.0", ">=main <0.2.0", ">=0.1.0  <0.2.0", "0.1.0"):
            with self.assertRaises(ValueError, msg=text):
                compat.parse_range(text)


class Results(unittest.TestCase):
    def test_overall(self):
        def of(*results):
            return compat.overall({str(i): {"result": r} for i, r in enumerate(results)})
        self.assertEqual(of("pass", "pass"), "pass")
        self.assertEqual(of("pass", "not run"), "incomplete")
        self.assertEqual(of("not run", "fail"), "fail")

    def test_first_error_prefers_the_compiler_and_hides_the_folder(self):
        out = "FAILED: [code=1] x.o\n/w/kb-core/a.hpp:1:2: error: no\n"
        self.assertEqual(compat.first_error(out, Path("/w")), "kb-core/a.hpp:1:2: error: no")

    def test_a_failed_step_fails_and_a_failed_configure_is_no_record(self):
        ok, bad = [sys.executable, "-c", ""], [sys.executable, "-c", "raise SystemExit('x error: y')"]
        here = Path(__file__).parent
        self.assertEqual(compat.check(None, "none", bad, [], here)["result"], "not run")
        self.assertEqual(compat.check(sys.executable, "", ok, [ok, bad], here)["detail"], "x error: y")
        with self.assertRaises(compat.CompatError):
            compat.check(sys.executable, "", bad, [ok], here)

    def test_gate(self):
        with mock.patch.object(compat, "must", return_value="success\n"):
            compat.require_gate("o/r", "b" * 40)
        for got in ("failure\n", "null\n", ""):
            with mock.patch.object(compat, "must", return_value=got), self.assertRaises(compat.CompatError):
                compat.require_gate("o/r", "b" * 40)


class Records(unittest.TestCase):
    """A repository whose first commit (the base) holds one record."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, text in ((compat.LOCK, LOCK), (compat.RANGES, '# x\nranges:\n  abc: ">=0.1.0-rc.1 <0.2.0"\n')):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        (self.root / compat.SCHEMA).parent.mkdir(parents=True)
        shutil.copy(compat.ROOT / compat.SCHEMA, self.root / compat.SCHEMA)
        self.path = compat.add_record(self.root, KB, "abc", record())
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                 "commit", "-q", "-m", "base")
        self.tags = {KB["tag"]: KB["commit"], "v0.1.0-rc.3": "b" * 40}

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def problems(self):
        found = compat.check_ranges(self.root) + compat.check_records(self.root)
        with mock.patch.object(compat, "tag_commit", lambda repo, tag: self.tags.get(tag)):
            return found or compat.check_against_base(self.root, "HEAD")

    def edit(self, change):
        data = json.loads(self.path.read_text())
        change(data)
        self.path.write_text(json.dumps(data))

    def test_unchanged_and_added(self):
        self.assertEqual(self.problems(), [])
        compat.add_record(self.root, KB, "abc", record(arm="not run"))
        self.assertEqual(self.problems(), [])

    def test_edited_and_deleted(self):
        self.edit(lambda d: d["records"][0]["checks"]["gcc"].update(detail="other"))
        self.assertIn("edited or removed", self.problems()[0])
        self.path.unlink()
        self.assertIn("never deleted", self.problems()[0])

    def test_a_new_record_must_name_the_tags_commit(self):
        compat.add_record(self.root, KB, "abc", record())
        self.tags["v0.1.0-rc.3"] = "c" * 40
        self.assertIn("the record says", self.problems()[0])

    def test_result_must_follow_the_checks(self):
        self.edit(lambda d: d["records"].append({**record(arm="not run"), "result": "pass"}))
        self.assertIn("its checks say 'incomplete'", self.problems()[0])

    def test_schema_path_and_unknown_driver(self):
        self.edit(lambda d: d["records"][0].pop("run"))
        self.assertEqual(len(self.problems()), 1)
        self.edit(lambda d: d["records"][0].update(run=None) or d.update(driver="xyz"))
        self.assertEqual(len(self.problems()), 2)

    def test_pin_outside_its_range(self):
        (self.root / compat.RANGES).write_text('# x\nranges:\n  abc: ">=0.1.0-rc.3 <0.2.0"\n')
        self.assertIn("is not in", self.problems()[0])

    def test_a_moved_kb_core_tag_is_refused(self):
        with self.assertRaises(compat.CompatError):
            compat.add_record(self.root, {**KB, "commit": "c" * 40}, "abc", record())


class Repository(unittest.TestCase):
    def test_files_are_valid(self):
        self.assertEqual(compat.check_ranges(compat.ROOT) + compat.check_records(compat.ROOT), [])


if __name__ == "__main__":
    unittest.main()
