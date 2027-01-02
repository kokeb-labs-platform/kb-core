#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
"""Test a driver version with the handler of a released kb-core, and check the records of such tests (ADR-0045).

usage: compat.py test --kb-core TAG --driver NAME --tag TAG [--write]
       compat.py check [--base REF]

test   clones both tags from GitHub, runs the driver's binding test with GCC and Clang, compiles the binding for a
       Cortex-M, and prints the record. --write adds it to catalog/compat/<kb-core version>/<driver>.json.
       Exit: 0 pass or incomplete, 1 fail, 2 the test could not be made (then there is no record).
check  the ranges (components/drivers/handler-ranges.yml) and every record: form, file name, result. With --base also
       that no record of REF was edited or removed, and that the tags of each new record name its commits (network).

Compilers: CXX_GCC (default g++-15, then g++), CXX_CLANG (default clang++), CXX_ARM (default arm-none-eabi-g++).
"""

from __future__ import annotations

import argparse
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

KB_CORE = "kokeb-labs-platform/kb-core"
LOCK = "components/drivers/drivers.lock.yml"
RANGES = "components/drivers/handler-ranges.yml"
RECORDS = "catalog/compat"
SCHEMA = "catalog/schemas/compat-record.schema.json"
GATE = "CI gate / gate"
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


def parse_range(text: str) -> tuple[str, str]:
    """(lower, upper) of ">=LOWER <UPPER"; ValueError unless UPPER is the next breaking version after LOWER."""
    m = re.fullmatch(r">=(\S+) <(\S+)", text)
    low = semver.parse_version(m.group(1)) if m else None
    if low is None:
        raise ValueError(f"not a range '>=X.Y.Z[-rc.N] <X.Y.Z': {text!r}")
    breaking = f"0.{low[1] + 1}.0" if low[0] == 0 else f"{low[0] + 1}.0.0"
    if m.group(2) != breaking:
        raise ValueError(f"{text!r} must end at the next breaking version, <{breaking}")
    return m.group(1), breaking


def in_range(version: str, text: str) -> bool:
    """True when the version is in the range. A candidate of the upper end is outside: 0.2.0-rc.1 is already 0.2."""
    low, high = parse_range(text)
    v = semver.parse_version(version)
    return v is not None and v >= semver.parse_version(low) and v[:3] < semver.parse_version(high)[:3]


def read_ranges(root: Path) -> dict[str, str]:
    ranges = {}
    for line in (root / RANGES).read_text().partition("\nranges:\n")[2].splitlines():
        m = re.fullmatch(r'  ([a-z][a-z0-9_]*): "([^"]+)"', line)
        if m is None or m.group(1) in ranges:
            raise CompatError(f"{RANGES}: cannot read {line!r}")
        ranges[m.group(1)] = m.group(2)
    if not ranges:
        raise CompatError(f"{RANGES}: no ranges")
    return ranges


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


def require_gate(repo: str, commit: str) -> None:
    """The newest run of the driver's own CI gate on the commit must have passed, as for a pin (PIN-005)."""
    got = must("gh", "api", f"repos/{repo}/commits/{commit}/check-runs?per_page=100&check_name={quote(GATE)}",
               "--jq", ".check_runs | sort_by(.started_at) | last | .conclusion").strip()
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
    # A run inside GitHub Actions names itself; anything else was made by hand.
    run_id = os.environ.get("GITHUB_RUN_ID")
    run_url = f"https://github.com/{KB_CORE}/actions/runs/{run_id}" if run_id else None
    return ({"tag": kb_tag, "commit": kb_commit},
            {"driver": {"tag": tag, "commit": commit}, "run": run_url, "result": overall(checks), "checks": checks})


def add_record(root: Path, kb_core: dict, name: str, record: dict) -> Path:
    path = root / RECORDS / kb_core["tag"][1:] / f"{name}.json"
    data = {"schema": "kb-compat/1", "kb_core": kb_core, "driver": name, "records": []}
    if path.exists():
        data = json.loads(path.read_text())
        if data["kb_core"] != kb_core:
            raise CompatError(f"{path}: {kb_core['tag']} was another commit, a moved tag")
    data["records"].append(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path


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
        errors = validate(data, schema)
        if errors:
            problems += [f"{where}: {e}" for e in errors]
            continue
        if where != f"{RECORDS}/{data['kb_core']['tag'][1:]}/{data['driver']}.json":
            problems.append(f"{where}: the path does not match its kb_core and driver")
        if data["driver"] not in lock:
            problems.append(f"{where}: {data['driver']} is not in {LOCK}")
        for i, record in enumerate(data["records"]):
            if record["result"] != overall(record["checks"]):
                problems.append(f"{where}: record {i}: result is {record['result']!r}, its checks say "
                                f"{overall(record['checks'])!r}")
    return problems


def tag_commit(repo: str, tag: str) -> str | None:
    """The commit a tag names on GitHub now (the peeled one of an annotated tag)."""
    refs = dict(reversed(line.split("\t")) for line in must(
        "git", "ls-remote", f"https://github.com/{repo}.git", f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}").splitlines())
    return refs.get(f"refs/tags/{tag}^{{}}", refs.get(f"refs/tags/{tag}"))


def check_against_base(root: Path, base: str) -> list[str]:
    """Records are append-only since the merge base, and each new record names real tags. Needs valid files."""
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
    for (repo, tag, commit), name in wanted.items():
        now = tag_commit(repo, tag)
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
    c = sub.add_parser("check")
    c.add_argument("--base")
    a = ap.parse_args(argv)
    try:
        if a.command == "test":
            with tempfile.TemporaryDirectory(prefix="kb-compat-") as tmp:
                kb_core, record = make_record(a.kb_core, a.driver, a.tag, Path(tmp))
            print(json.dumps(record, indent=2))
            if a.write:
                print(f"compat: added to {add_record(ROOT, kb_core, a.driver, record).relative_to(ROOT)}")
            return 1 if record["result"] == "fail" else 0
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
