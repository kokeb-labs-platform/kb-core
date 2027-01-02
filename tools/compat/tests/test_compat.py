# Tests of tools/compat: the range rules, the record rules on a throwaway repository, and the files of this one.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
import json
import re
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
RUN = f"https://github.com/{compat.KB_CORE}/actions/runs/7"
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
        self.signature = mock.Mock(return_value=None)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def problems(self):
        found = compat.check_ranges(self.root) + compat.check_records(self.root)
        with mock.patch.object(compat, "tag_commits", lambda repo, tag: self.tags), \
                mock.patch.object(compat, "signature_problem", self.signature):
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

    def test_a_new_record_of_a_run_must_be_signed(self):
        compat.add_record(self.root, KB, "abc", record())
        self.assertEqual(self.problems(), [])
        self.signature.assert_not_called()  # made by hand: no signature, and no evidence either
        signed = {**record(), "run": RUN}
        compat.add_record(self.root, KB, "abc", signed)
        self.assertEqual(self.problems(), [])
        self.signature.assert_called_once_with(compat.document(KB, "abc", signed))
        self.signature.return_value = "no valid signature"
        self.assertIn("no valid signature", self.problems()[0])

    def test_the_same_intake_twice_adds_nothing(self):
        for _ in range(2):
            compat.add_record(self.root, KB, "abc", {**record(), "run": RUN})
        self.assertEqual(len(json.loads(self.path.read_text())["records"]), 2)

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


class Daily(unittest.TestCase):
    """What daily-driver-compat.yml tests, signs and waits for."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in (compat.LOCK, compat.SCHEMA):
            (self.root / name).parent.mkdir(parents=True)
        (self.root / compat.LOCK).write_text(LOCK)
        shutil.copy(compat.ROOT / compat.SCHEMA, self.root / compat.SCHEMA)
        self.gate = "success"
        self.pair = {"kb_core": KB, "name": "abc", "driver": {"tag": "v0.1.0-rc.3", "commit": "b" * 40}}

    def wanted(self, retest="", driver_tags=("v0.1.0-rc.1", "v0.1.0-rc.2", "v0.1.0-rc.3", "v1")):
        tags = {compat.KB_CORE: {KB["tag"]: KB["commit"]}, "o/driver-abc": dict.fromkeys(driver_tags, "b" * 40)}
        with mock.patch.object(compat, "tag_commits", tags.get), mock.patch.object(compat, "must", return_value=LOCK), \
                mock.patch.object(compat, "gate_result", lambda repo, commit: self.gate):
            return compat.wanted_pairs(self.root, "abc", retest)

    def test_newest_releases(self):
        rcs = ["v0.1.0-rc.9", "v0.1.0-rc.10", "v0.1.0-rc.2", "v0"]
        self.assertEqual(compat.newest_releases(rcs), ["v0.1.0-rc.10", "v0.1.0-rc.9"])
        self.assertEqual(compat.newest_releases([*rcs, "v0.1.0"]), ["v0.1.0"])

    def test_only_tags_newer_than_the_pin_without_a_record_of_a_run(self):
        self.assertEqual(self.wanted(), [self.pair])
        compat.add_record(self.root, KB, "abc", record())
        self.assertEqual(self.wanted(), [self.pair])  # made by hand
        compat.add_record(self.root, KB, "abc", {**record(), "run": RUN})
        self.assertEqual(self.wanted(), [])
        self.assertEqual(self.wanted(retest="v0.1.0-rc.3"), [self.pair])
        self.assertEqual(self.wanted(retest="v0.1.0-rc.2"), [])

    def test_a_tag_whose_gate_did_not_pass_is_left_out(self):
        self.gate = "failure"
        self.assertEqual(self.wanted(), [])

    def test_waiting_counts_only_live_artifacts_of_main(self):
        def waits(expired=False, branch="main", head=1):
            artifact = {"expired": expired, "workflow_run": {"head_branch": branch, "head_repository_id": head,
                                                             "repository_id": 1}}
            with mock.patch.object(compat, "must", return_value=json.dumps({"artifacts": [artifact]})):
                return compat.is_waiting("x")
        self.assertTrue(waits())
        self.assertFalse(waits(expired=True) or waits(branch="other") or waits(head=2))

    def accept(self, *documents, pairs=None):
        work = Path(tempfile.mkdtemp(dir=self.root))
        for i, d in enumerate(documents):
            (work / "in" / str(i)).mkdir(parents=True)
            (work / "in" / str(i) / "record.json").write_text(json.dumps(d))
        with mock.patch.dict("os.environ", GITHUB_RUN_ID="7"):
            lines = compat.accept(self.root, pairs or [self.pair], work / "in", work / "out")
        return lines, [p.read_bytes() for p in (work / "out").iterdir()]

    def test_accept_signs_the_bytes_that_the_check_rebuilds(self):
        doc = compat.document(KB, "abc", {**record(), "run": RUN})
        lines, files = self.accept(doc)
        self.assertEqual(lines, ["abc v0.1.0-rc.3 with kb-core v0.1.0-rc.6: pass"])
        self.assertEqual(files, [compat.canonical(doc)])

    def test_accept_refuses_what_the_run_did_not_ask_for(self):
        good = {**record(), "run": RUN}
        doc = compat.document(KB, "abc", good)
        for name, documents in {
            "no file": [],
            "twice": [doc, doc],
            "two records": [compat.document(KB, "abc", good, good)],
            "other run": [compat.document(KB, "abc", {**good, "run": RUN + "1"})],
            "by hand": [compat.document(KB, "abc", record())],
            "other driver": [compat.document(KB, "xyz", good)],
            "other tag": [compat.document(KB, "abc", {**record("v0.1.0-rc.4"), "run": RUN})],
            "other commit": [compat.document({**KB, "commit": "c" * 40}, "abc", good)],
            "wrong result": [compat.document(KB, "abc", {**good, "result": "fail"})],
            "other form": [{**doc, "extra": 1}],
        }.items():
            with self.subTest(name), self.assertRaises(compat.CompatError):
                self.accept(*documents)

    def test_intake_adds_only_signed_records(self):
        doc = compat.document(KB, "abc", {**record(), "run": RUN})

        def download(*argv, cwd=None):
            (Path(argv[-1]) / "r.json").write_bytes(compat.canonical(doc))
        with mock.patch.object(compat, "must", download):
            with mock.patch.object(compat, "signature_problem", return_value="no"), \
                    self.assertRaises(compat.CompatError):
                compat.intake(self.root, "7")
            self.assertFalse((self.root / compat.RECORDS).exists())
            with mock.patch.object(compat, "signature_problem", return_value=None):
                path, = compat.intake(self.root, "7")
        self.assertEqual(json.loads(path.read_text()), doc)

    def test_only_one_job_can_sign_and_it_is_not_the_test(self):
        text = (compat.ROOT / compat.WORKFLOW).read_text()
        jobs = dict(re.findall(r"(?ms)^  (\w+):\n(.*?)(?=^  \w+:|\Z)", text.partition("\njobs:\n")[2]))
        self.assertEqual(set(jobs), {"look", "test", "sign"})
        for name, body in jobs.items():
            rights = set(re.findall(r"(?m)^      ([a-z-]+: (?:read|write))", body))
            self.assertEqual(rights, {"contents: read"} | (
                {"id-token: write", "attestations: write"} if name == "sign" else set()), name)


class Repository(unittest.TestCase):
    def test_files_are_valid(self):
        self.assertEqual(compat.check_ranges(compat.ROOT) + compat.check_records(compat.ROOT), [])


if __name__ == "__main__":
    unittest.main()
