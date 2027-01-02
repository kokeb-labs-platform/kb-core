#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
"""Test a driver version with the handler of a released kb-core, and check the records of such tests (ADR-0045).

usage: compat.py test --kb-core TAG --driver NAME --tag TAG [--write] [--out FILE]
       compat.py check [--base REF]
       compat.py intake RUN
       compat.py wanted --driver NAME [--retest TAG]      (daily-driver-compat.yml)
       compat.py accept --pairs JSON TESTED SIGNED        (daily-driver-compat.yml)

test   clones both tags from GitHub, runs the driver's binding test with GCC and Clang, compiles the binding for a
       Cortex-M, and prints the record. --write adds it to catalog/compat/<kb-core version>/<driver>.json; --out
       writes it alone, in the same form, to FILE.
       Exit: 0 pass or incomplete, 1 fail, 2 the test could not be made (then there is no record).
check  the ranges (components/drivers/handler-ranges.yml) and every record: form, file name, result. With --base also
       that no record of REF was edited or removed, that the tags of each new record name its commits, and that each
       new record of a workflow run has the signature of daily-driver-compat.yml (network).
intake downloads the signed records of a run of daily-driver-compat.yml, checks the signatures and adds the records.
wanted prints, as GITHUB_OUTPUT lines, the pairs of a kb-core release and a newer driver tag that still need a test.
accept checks the records that the test jobs of this run made and writes those to sign.

Compilers: CXX_GCC (default g++-15, then g++), CXX_CLANG (default clang++), CXX_ARM (default arm-none-eabi-g++).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "configurator" / "tools")]
from jsonschema_lite import validate  # noqa: E402
from kb import semver  # noqa: E402
from kb.compat import canonical, in_range, parse_range, parse_ranges  # noqa: E402, F401

KB_CORE = "kokeb-labs-platform/kb-core"
LOCK = "components/drivers/drivers.lock.yml"
RANGES = "components/drivers/handler-ranges.yml"
RECORDS = "catalog/compat"
SCHEMA = "catalog/schemas/compat-record.schema.json"
GATE = "CI gate / gate"
WORKFLOW = ".github/workflows/daily-driver-compat.yml"  # the only signer of records
INTAKE = "compat-intake-"  # the name of its artifact with signed records
ARM_FLAGS = "-mcpu=cortex-m4 -mthumb -mfloat-abi=hard -mfpu=fpv4-sp-d16"


class CompatError(Exception):
    """The command cannot do its work; says nothing about the driver."""


def run(*argv: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)


def must(*argv: str, cwd: Path = ROOT) -> str:
    done = run(*argv, cwd=cwd)
    if done.returncode != 0:
        raise CompatError(f"{' '.join(argv)}: {done.stderr.strip()}")
    return done.stdout


# -- Ranges ----------------------------------------------------------------------------------------------------------


def read_ranges(root: Path) -> dict[str, str]:
    try:
        return parse_ranges((root / RANGES).read_text())
    except ValueError as e:
        raise CompatError(f"{RANGES}: {e}") from None


def read_lock(text: str) -> dict[str, dict[str, str]]:
    """name -> {repo, tag, commit, kind} of a drivers.lock.yml."""
    drivers = {}
    for entry in re.split(r"(?m)^  - ", text)[1:]:
        fields = dict(re.findall(r"(?m)^\s*(name|repo|tag|commit|kind): (\S+)", entry))
        drivers[fields.pop("name")] = fields
    return drivers


# -- The test --------------------------------------------------------------------------------------------------------


def clone(repo: str, tag: str, dest: Path) -> str:
    """Clone one tag without submodules; its commit."""
    must("git", "clone", "--quiet", "--depth", "1", "--branch", tag, f"https://github.com/{repo}.git", str(dest))
    return must("git", "rev-parse", "HEAD", cwd=dest).strip()


def gate_result(repo: str, commit: str) -> str:
    """The conclusion of the newest run of the driver's own CI gate on the commit."""
    return must("gh", "api", f"repos/{repo}/commits/{commit}/check-runs?per_page=100&check_name={quote(GATE)}",
                "--jq", ".check_runs | sort_by(.started_at) | last | .conclusion").strip()


def require_gate(repo: str, commit: str) -> None:
    """The driver's own CI gate must have passed, as for a pin (PIN-005)."""
    got = gate_result(repo, commit)
    if got != "success":
        raise CompatError(f"{repo}@{commit}: the newest '{GATE}' is {got}, not success")


def find_compiler(variable: str, *names: str) -> str | None:
    wanted = os.environ.get(variable)
    return next((path for n in ([wanted] if wanted else names) if (path := shutil.which(n))), None)


def first_error(output: str, work: Path) -> str:
    """The first compiler error, else the first failed test line, without the temporary folder."""
    lines = output.replace(f"{work.resolve()}/", "").replace(f"{work}/", "").splitlines()
    found = [line.strip() for mark in ("error:", "FAIL") for line in lines if mark in line]
    return found[0][:300] if found else "failed without an error line"


def check(compiler: str | None, missing: str, configure: list[str], steps: list[list[str]], work: Path) -> dict:
    """Configure, then run the steps in order; the first that fails fails the check.

    A failed configure is usually a broken compiler or machine, so it makes no record: a person must look."""
    if compiler is None:
        return {"result": "not run", "compiler": None, "detail": missing}
    version = must(compiler, "--version").splitlines()[0]
    must(*configure, cwd=work)
    output = ""
    for step in steps:
        done = run(*step, cwd=work)
        output = done.stdout + done.stderr
        if done.returncode != 0:
            return {"result": "fail", "compiler": version, "detail": first_error(output, work)}
    summary = re.search(r"\d+ test cases, \d+ failed", output)
    return {"result": "pass", "compiler": version, "detail": summary.group(0) if summary else "compiled"}


def overall(checks: dict[str, dict]) -> str:
    results = {c["result"] for c in checks.values()}
    return "fail" if "fail" in results else "incomplete" if "not run" in results else "pass"


def run_checks(name: str, work: Path) -> dict[str, dict]:
    """The three checks on the clones <work>/kb-core and <work>/driver."""
    def configure(build: str, compiler: str | None, *args: str) -> list[str]:
        return ["cmake", "-S", "kb-core", "-B", build, "-G", "Ninja", f"-DCMAKE_CXX_COMPILER={compiler}",
                "-DKB_PARTS=handlers", f"-DKB_DRIVER_{name.upper()}_DIR={work / 'driver'}", *args]

    test = f"kb_binding_{name}"
    checks = {}
    for check_name, compiler in (("gcc", find_compiler("CXX_GCC", "g++-15", "g++")),
                                 ("clang", find_compiler("CXX_CLANG", "clang++"))):
        checks[check_name] = check(compiler, f"no {check_name} found",
                                   configure(check_name, compiler, "-DKB_BUILD_TESTS=ON", "-DKB_BUILD_INTEGRATION=ON"), [
            ["cmake", "--build", check_name, "--parallel", "4", "--target", test, f"{test}_o2"],
            ["ctest", "--test-dir", check_name, "-R", f"^{test}$", "--no-tests=error", "--verbose", "--timeout", "300"],
        ], work)
    arm = find_compiler("CXX_ARM", "arm-none-eabi-g++")
    checks["cortex-m"] = check(arm, "no arm-none-eabi-g++ found", configure(
        "cortex-m", arm, "-DKB_MCU=HOST", "-DKB_RTOS=NONE", "-DKB_CHECK_BINDINGS=ON",
        "-DCMAKE_SYSTEM_NAME=Generic", "-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY",
        f"-DCMAKE_C_COMPILER={(arm or '').replace('g++', 'gcc')}", f"-DCMAKE_CXX_FLAGS={ARM_FLAGS}"), [
        ["cmake", "--build", "cortex-m", "--parallel", "4", "--target", "kb_parts_cross"],
    ], work)
    return checks


def make_record(kb_tag: str, name: str, tag: str, work: Path) -> tuple[dict, dict]:
    """(the kb-core of the record file, the record)."""
    for t in (kb_tag, tag):
        if not semver.is_tag(t):
            raise CompatError(f"{t!r} is not a release or release-candidate tag")
    for tool in ("cmake", "ninja"):
        if shutil.which(tool) is None:
            raise CompatError(f"{tool} is not installed")
    kb_commit = clone(KB_CORE, kb_tag, work / "kb-core")
    shipped = read_lock((work / "kb-core" / LOCK).read_text())
    if name not in shipped:
        raise CompatError(f"kb-core {kb_tag} has no driver {name}")
    commit = clone(shipped[name]["repo"], tag, work / "driver")
    require_gate(shipped[name]["repo"], commit)
    checks = run_checks(name, work)
    return ({"tag": kb_tag, "commit": kb_commit},
            {"driver": {"tag": tag, "commit": commit}, "run": this_run(), "result": overall(checks), "checks": checks})


def this_run() -> str | None:
    """A run inside GitHub Actions names itself; anything else was made by hand."""
    run_id = os.environ.get("GITHUB_RUN_ID")
    return f"https://github.com/{KB_CORE}/actions/runs/{run_id}" if run_id else None


def document(kb_core: dict, name: str, *records: dict) -> dict:
    """The content of a record file. With one record it is also what gets signed: it names both components."""
    return {"schema": "kb-compat/1", "kb_core": kb_core, "driver": name, "records": list(records)}


def add_record(root: Path, kb_core: dict, name: str, record: dict) -> Path:
    path = root / RECORDS / kb_core["tag"][1:] / f"{name}.json"
    data = document(kb_core, name)
    if path.exists():
        data = json.loads(path.read_text())
        if data["kb_core"] != kb_core:
            raise CompatError(f"{path}: {kb_core['tag']} was another commit, a moved tag")
    if record["run"] is not None and record in data["records"]:
        return path  # the same intake again
    data["records"].append(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path


# -- The daily workflow and its intake -------------------------------------------------------------------------------


def newest_releases(tags: list[str]) -> list[str]:
    """The two newest kb-core releases; candidates count until there is a final release (ADR-0045 point 7)."""
    final = [t for t in tags if semver.tag_kind(t) == "release"]
    candidates = [t for t in tags if semver.tag_kind(t) == "rc"]
    return sorted(final or candidates, key=lambda t: semver.parse_version(t[1:]), reverse=True)[:2]


def tested_by_workflow(root: Path, kb_tag: str, name: str) -> set[str]:
    """The driver tags with a record of a workflow run. A record made by hand is no evidence, so it does not count."""
    path = root / RECORDS / kb_tag[1:] / f"{name}.json"
    records = json.loads(path.read_text())["records"] if path.exists() else []
    return {r["driver"]["tag"] for r in records if r["run"] is not None}


def wanted_pairs(root: Path, name: str, retest: str) -> list[dict]:
    """Each of the newest kb-core releases with each driver tag newer than its own pin that has no record yet.

    With retest: that driver tag only, also when it has a record."""
    repo = read_lock((root / LOCK).read_text())[name]["repo"]
    kb_tags, driver_tags = tag_commits(KB_CORE), tag_commits(repo)
    pairs = []
    for kb_tag in newest_releases(list(kb_tags)):
        pin = read_lock(must("git", "show", f"{kb_tags[kb_tag]}:{LOCK}", cwd=root)).get(name)
        if pin is None:
            continue
        done = tested_by_workflow(root, kb_tag, name)
        newer = [t for t in driver_tags if semver.is_tag(t) and semver.compare(t[1:], pin["tag"][1:]) > 0]
        pairs += [{"kb_core": {"tag": kb_tag, "commit": kb_tags[kb_tag]}, "name": name,
                   "driver": {"tag": t, "commit": driver_tags[t]}}
                  for t in sorted(newer) if (t == retest if retest else t not in done)]
    gates = {c: gate_result(repo, c) for c in {p["driver"]["commit"] for p in pairs}}
    for p in pairs:
        if gates[p["driver"]["commit"]] != "success":
            print(f"compat: {name} {p['driver']['tag']} is left out, its CI gate did not pass", file=sys.stderr)
    return [p for p in pairs if gates[p["driver"]["commit"]] == "success"]


def intake_name(pairs: list[dict]) -> str:
    """The same waiting pairs give the same name, so the next day's run finds the artifact and does not test again."""
    return INTAKE + hashlib.sha256(canonical(pairs)).hexdigest()[:12]


def is_waiting(artifact: str) -> bool:
    """True when main has an unexpired artifact of this name. A fork's run can use any name, so it does not count."""
    found = json.loads(must("gh", "api", f"repos/{KB_CORE}/actions/artifacts?per_page=100&name={artifact}"))
    return any(not a["expired"] and a["workflow_run"]["head_branch"] == "main"
               and a["workflow_run"]["head_repository_id"] == a["workflow_run"]["repository_id"]
               for a in found["artifacts"])


def accept(root: Path, pairs: list[dict], tested: Path, signed: Path) -> list[str]:
    """Write each record to sign to its own file, and say what it is.

    Driver code ran in the job that made the files, so nothing in them is trusted: the tags and commits must be a pair
    this run looked for. One file that is not as expected stops everything."""
    schema = json.loads((root / SCHEMA).read_text())
    left = list(pairs)
    lines = []
    signed.mkdir(parents=True)
    for path in sorted(tested.rglob("*.json")):
        data = json.loads(path.read_text())
        problems = document_problems(data, schema)
        if problems or len(data["records"]) != 1:
            raise CompatError(f"{path.name}: {problems or 'not one record'}")
        record = data["records"][0]
        pair = {"kb_core": data["kb_core"], "name": data["driver"], "driver": record["driver"]}
        if pair not in left or record["run"] != this_run():
            raise CompatError(f"{path.name}: not a record this run asked for, or a second one")
        left.remove(pair)
        names = (data["kb_core"]["tag"], data["driver"], record["driver"]["tag"])
        (signed / f"{'-'.join(names)}.json").write_bytes(canonical(data))
        lines.append(f"{names[1]} {names[2]} with kb-core {names[0]}: {record['result']}")
    if not lines:
        raise CompatError("no test made a record")
    return lines


def signature_problem(data: dict) -> str | None:
    """Why the file with one record is not signed by the daily workflow on main; None when it is."""
    with tempfile.TemporaryDirectory(prefix="kb-compat-") as tmp:
        path = Path(tmp) / "record.json"
        path.write_bytes(canonical(data))
        done = run("gh", "attestation", "verify", str(path), "--repo", KB_CORE, "--signer-workflow",
                   f"{KB_CORE}/{WORKFLOW}", "--source-ref", "refs/heads/main", "--deny-self-hosted-runners")
    return None if done.returncode == 0 else f"no valid signature of {WORKFLOW}: {done.stderr.strip()[:300]}"


def intake(root: Path, run_id: str) -> list[Path]:
    """Add the signed records of a run to the record files; the files it wrote."""
    if not run_id.isdigit():
        raise CompatError(f"{run_id!r} is not the number of a workflow run")
    schema = json.loads((root / SCHEMA).read_text())
    with tempfile.TemporaryDirectory(prefix="kb-compat-") as tmp:
        must("gh", "run", "download", run_id, "--repo", KB_CORE, "--pattern", f"{INTAKE}*", "--dir", tmp)
        documents = [json.loads(p.read_text()) for p in sorted(Path(tmp).rglob("*.json"))]
    for data in documents:
        problems = document_problems(data, schema) or [p for p in [signature_problem(data)] if p]
        if problems:
            raise CompatError(f"run {run_id}: {problems[0]}")
    return [add_record(root, d["kb_core"], d["driver"], d["records"][0]) for d in documents]


# -- The checks of the files -----------------------------------------------------------------------------------------


def check_ranges(root: Path) -> list[str]:
    lock = read_lock((root / LOCK).read_text())
    problems = []
    for name, text in read_ranges(root).items():
        if name not in lock:
            problems.append(f"{RANGES}: {name} is not in {LOCK}")
            continue
        try:
            if not in_range(lock[name]["tag"][1:], text):
                problems.append(f"{RANGES}: the pin {name} {lock[name]['tag']} is not in {text!r}")
        except ValueError as e:
            problems.append(f"{RANGES}: {name}: {e}")
    return problems


def document_problems(data: dict, schema: dict) -> list[str]:
    """What is wrong with the content of a record file by itself."""
    return validate(data, schema) or [
        f"record {i}: result is {r['result']!r}, its checks say {overall(r['checks'])!r}"
        for i, r in enumerate(data["records"]) if r["result"] != overall(r["checks"])]


def check_records(root: Path) -> list[str]:
    lock = read_lock((root / LOCK).read_text())
    schema = json.loads((root / SCHEMA).read_text())
    problems = []
    for path in sorted(p for p in (root / RECORDS).rglob("*") if p.is_file()):
        where = path.relative_to(root).as_posix()
        try:
            data = json.loads(path.read_text())
        except ValueError as e:
            problems.append(f"{where}: not JSON: {e}")
            continue
        errors = document_problems(data, schema)
        if errors:
            problems += [f"{where}: {e}" for e in errors]
            continue
        if where != f"{RECORDS}/{data['kb_core']['tag'][1:]}/{data['driver']}.json":
            problems.append(f"{where}: the path does not match its kb_core and driver")
        if data["driver"] not in lock:
            problems.append(f"{where}: {data['driver']} is not in {LOCK}")
    return problems


def tag_commits(repo: str, pattern: str = "v*") -> dict[str, str]:
    """tag -> the commit it names on GitHub now (the peeled one of an annotated tag)."""
    listed = must("git", "ls-remote", f"https://github.com/{repo}.git", f"refs/tags/{pattern}",
                  f"refs/tags/{pattern}^{{}}").splitlines()
    refs = {ref.removeprefix("refs/tags/"): commit for commit, ref in (line.split("\t") for line in listed)}
    return {tag: refs.get(f"{tag}^{{}}", commit) for tag, commit in refs.items() if not tag.endswith("^{}")}


def check_against_base(root: Path, base: str) -> list[str]:
    """Records are append-only since the merge base, and each new record names real tags and, when it names a
    workflow run, is signed by it. Needs valid files."""
    since = must("git", "merge-base", base, "HEAD", cwd=root).strip()
    listed = must("git", "ls-tree", "-r", "--name-only", since, "--", RECORDS, cwd=root).splitlines()
    old = {name: json.loads(must("git", "show", f"{since}:{name}", cwd=root)) for name in listed}
    new = {p.relative_to(root).as_posix(): json.loads(p.read_text()) for p in sorted((root / RECORDS).rglob("*.json"))}
    lock = read_lock((root / LOCK).read_text())
    problems = [f"{name}: records are never deleted" for name in sorted(old.keys() - new.keys())]
    wanted = {}  # (repo, tag, commit) -> file
    for name, data in new.items():
        before = old.get(name, {"kb_core": data["kb_core"], "records": []})
        count = len(before["records"])
        if data["records"][:count] != before["records"] or data["kb_core"] != before["kb_core"]:
            problems.append(f"{name}: a record was edited or removed; add a new record at the end instead")
            continue
        for record in data["records"][count:]:
            for repo, item in ((KB_CORE, data["kb_core"]), (lock[data["driver"]]["repo"], record["driver"])):
                wanted[repo, item["tag"], item["commit"]] = name
            if record["run"] is not None:
                why = signature_problem(document(data["kb_core"], data["driver"], record))
                problems += [f"{name}: {record['driver']['tag']}: {why}"] if why else []
    for (repo, tag, commit), name in wanted.items():
        now = tag_commits(repo, tag).get(tag)
        if now != commit:
            problems.append(f"{name}: {repo} {tag} is {now or 'no tag'}, the record says {commit}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    t = sub.add_parser("test")
    t.add_argument("--kb-core", required=True)
    t.add_argument("--driver", required=True)
    t.add_argument("--tag", required=True)
    t.add_argument("--write", action="store_true")
    t.add_argument("--out", type=Path)
    c = sub.add_parser("check")
    c.add_argument("--base")
    i = sub.add_parser("intake")
    i.add_argument("run")
    w = sub.add_parser("wanted")
    w.add_argument("--driver", required=True)
    w.add_argument("--retest", default="")
    s = sub.add_parser("accept")
    s.add_argument("--pairs", required=True, type=json.loads)
    s.add_argument("tested", type=Path)
    s.add_argument("signed", type=Path)
    a = ap.parse_args(argv)
    try:
        if a.command == "test":
            with tempfile.TemporaryDirectory(prefix="kb-compat-") as tmp:
                kb_core, record = make_record(a.kb_core, a.driver, a.tag, Path(tmp))
            print(json.dumps(record, indent=2))
            if a.write:
                print(f"compat: added to {add_record(ROOT, kb_core, a.driver, record).relative_to(ROOT)}")
            if a.out:
                a.out.write_bytes(canonical(document(kb_core, a.driver, record)))
            return 1 if record["result"] == "fail" else 0
        if a.command == "intake":
            for path in intake(ROOT, a.run):
                print(f"compat: {path.relative_to(ROOT)}")
            return 0
        if a.command == "wanted":
            pairs = wanted_pairs(ROOT, a.driver, a.retest)
            if a.retest and not pairs:
                raise CompatError(f"{a.driver} {a.retest}: no such tag, not newer than the pins, or its gate failed")
            name = intake_name(pairs)
            if pairs and not a.retest and is_waiting(name):
                print(f"compat: {name} is tested and waits for its intake pull request", file=sys.stderr)
                pairs = []
            print(f"pairs={json.dumps(pairs)}\nartifact={name}")
            return 0
        if a.command == "accept":
            print("\n".join(f"- {line}" for line in accept(ROOT, a.pairs, a.tested, a.signed)))
            return 0
        problems = check_ranges(ROOT) + check_records(ROOT)
        if a.base and not problems:
            problems = check_against_base(ROOT, a.base)
    except CompatError as e:
        print(f"compat: {e}", file=sys.stderr)
        return 2
    for p in problems:
        print(f"compat: {p}", file=sys.stderr)
    print(f"compat: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
