# What is known about a driver version with a kb-core version (ADR-0045): the ranges, the records, the state.
# state() has the same specification as compatOf in configurator/resolver.mjs. Specification:
# docs/design/assembler.md, "Driver compatibility".
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
"""Driver ranges, compatibility records and the state of a driver version."""

import hashlib
import json
import os
import re

from . import semver

RANGES_FILE = "handler-ranges.yml"  # beside drivers.lock.yml
RECORDS_DIR = "catalog/compat"


def parse_range(text):
    """(lower, upper) of ">=LOWER <UPPER"; ValueError unless UPPER is the next breaking version after LOWER."""
    m = re.fullmatch(r">=(\S+) <(\S+)", text)
    low = semver.parse_version(m.group(1)) if m else None
    if low is None:
        raise ValueError(f"not a range '>=X.Y.Z[-rc.N] <X.Y.Z': {text!r}")
    breaking = f"0.{low[1] + 1}.0" if low[0] == 0 else f"{low[0] + 1}.0.0"
    if m.group(2) != breaking:
        raise ValueError(f"{text!r} must end at the next breaking version, <{breaking}")
    return m.group(1), breaking


def in_range(version, text):
    """True when the version is in the range. A candidate of the upper end is outside: 0.2.0-rc.1 is already 0.2."""
    low, high = parse_range(text)
    v = semver.parse_version(version)
    return v is not None and v >= semver.parse_version(low) and v[:3] < semver.parse_version(high)[:3]


def parse_ranges(text):
    """driver -> range from the text of a handler-ranges.yml; ValueError for a line that is not one."""
    ranges = {}
    for line in text.partition("\nranges:\n")[2].splitlines():
        m = re.fullmatch(r'  ([a-z][a-z0-9_]*): "([^"]+)"', line)
        if m is None or m.group(1) in ranges:
            raise ValueError(f"cannot read {line!r}")
        ranges[m.group(1)] = m.group(2)
    if not ranges:
        raise ValueError("no ranges")
    return ranges


def canonical(data):
    """The bytes of JSON data that are hashed and signed: sorted keys and no spaces."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def record_sha256(record):
    """The SHA-256 of one record."""
    return hashlib.sha256(canonical(record)).hexdigest()


def last_records(root, kb_version):
    """driver -> driver version -> {result, run, sha256} of the last record, from catalog/compat/<kb_version>/."""
    folder = os.path.join(root, RECORDS_DIR, kb_version)
    out = {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        with open(os.path.join(folder, name), encoding="utf-8") as fh:
            data = json.load(fh)
        out[data["driver"]] = {r["driver"]["tag"][1:]: {"result": r["result"], "run": r["run"],
                                                        "sha256": record_sha256(r)} for r in data["records"]}
    return out


def catalogue_fields(ranges_text, records):
    """The optional `ranges` and `compat` of a kb-core catalogue entry. No ranges file (a release made before the
    ranges): no `ranges`, so that release supports its pins only."""
    out = {} if ranges_text is None else {"ranges": parse_ranges(ranges_text)}
    return {**out, "compat": records} if records else out


def state(kb, name, version):
    """{state, why, record} of a driver version with the kb-core catalogue entry ``kb``, or None when nothing is known
    (no kb-core, or a catalogue without per-release pins).

    ``why`` is set for `refused` only; ``record`` is the SHA-256 of the record that decided the state, or None."""
    if kb is None or not isinstance(kb.get("pins"), dict):
        return None
    pin = kb["pins"].get(name)
    record = ((kb.get("compat") or {}).get(name) or {}).get(version)
    ranges = kb.get("ranges")

    def found(value, why=None, sha256=None):
        return {"state": value, "why": why, "record": sha256}

    if version == pin:
        return found("shipped")
    if record is not None and record["result"] == "fail":
        return found("refused", "its test with this kb-core failed", record["sha256"])
    if ranges is None:
        return found("undeclared") if pin is None else found("refused", "this release supports only its own pin")
    if name not in ranges:
        return found("undeclared")
    if not in_range(version, ranges[name]):
        return found("refused", f"its handler supports {ranges[name]}")
    # A record made by hand names no run and is not evidence; an incomplete one is not a pass.
    if record is not None and record["result"] == "pass" and record["run"] is not None:
        return found("verified", None, record["sha256"])
    return found("untested")
