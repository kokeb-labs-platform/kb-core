#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
"""The Mbed TLS project's own security advisories, for the version ESP-IDF ships (used by scan.py).

OSV lists only a part of them, so for this component "OSV knows nothing" does not mean "nothing is known". The project
publishes one Markdown file per advisory; a shallow clone of that public repository is read. The address is fixed here,
no login is used, nothing of the clone is run or checked out, and no text of it is trusted as anything but text.

What an advisory says decides, in this order:
  1. a version range in "Affects" that holds the version: affected;
  2. no upper end in "Affects" ("all versions", "2.26.0 and up"): affected, unless "Not affected" or the upgrade
     sentence of "Resolution" names this version or an earlier one of its branch;
  3. "Affects" names other versions only: not affected;
  4. "Affects" cannot be read: listed, and the summary says that a person must read it.

Usage: mbedtls_list.py VERSION    print the advisories that name VERSION as affected (network)
"""

from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import tempfile

REPO = "https://github.com/Mbed-TLS/mbedtls-docs.git"
FOLDER = "security-advisories"
PAGE = "https://mbed-tls.readthedocs.io/en/latest/security-advisories/"
NAME = "Mbed TLS security advisories"
PREFIX = "mbedtls-security-advisory-"  # the polarssl-* files (2011 to 2014) concern PolarSSL 0.x and 1.x only
MIN_ADVISORIES = 80  # 91 on 2026-12-31, and the list only grows: fewer means that the layout changed
MAX_BYTES = 1 << 20
UNREAD = "affected versions could not be read, check by hand: "

GIT = ("git", "-c", "core.hooksPath=/dev/null", "-c", "credential.helper=", "-c", "core.askPass=",
       "-c", "protocol.allow=never", "-c", "protocol.https.allow=always")

Version = tuple[int, ...]
_NUM = r"(\d+(?:\.\d+)+)"
_ENDLESS: Version = (1 << 30,)


class ListError(Exception):
    """The list was fetched but is not what this reader understands."""


class Unreachable(Exception):
    """The repository did not answer."""


def version(text: str) -> Version:
    """"3.6.8" as (3, 6, 8); "4.3" is 4.3.0."""
    parts = [int(p) for p in text.split(".")]
    return tuple(parts + [0] * (3 - len(parts)))


def _in(v: Version, low: Version, high: Version) -> bool:
    return low <= v <= high


def _segments(text: str) -> list[str]:
    """The parts of a field that speak of Mbed TLS, normalised to `A to B`, `to B`, `A +` and single versions."""
    t = re.sub(r"<[^>]+>|[`*]", " ", text.lower())
    t = re.sub(r"(\d)-(?:alpha|beta|rc)\d*", r"\1", t)
    t = re.sub(r"\bup to and including\b|\bup to\b|\bthrough\b", "to", t)
    t = re.sub(r"\bprior to\b|\bbefore\b", "below", t)
    t = re.sub(_NUM + r" (?:and|or) later \d+(?:\.\d+)*(?:\.x)?\b", r"\1 +", t)  # "3.6.8 and later 3.6.x versions"
    t = re.sub(r"(\d) and (?:up|above|later)\b|(\d) (?:upwards|or later)\b", lambda m: (m.group(1) or m.group(2)) + " +", t)
    t = re.sub(r"\b(?:since|from)(?: version)? " + _NUM + r"(?![\d.]*\d| *to\b)", r"\1 +", t)
    t = re.sub(r"\s+", " ", t)
    names = r"mbed tls|tf-psa-crypto|mbed crypto|polarssl"
    out = []
    for m in re.finditer(rf"({names})(.*?)(?={names}|$)", t):
        if m.group(1) == "mbed tls":
            out.append(m.group(2))
    return out


def ranges(says: str) -> tuple[list[tuple[Version, Version]], list[Version]]:
    """(closed ranges, lower ends of ranges without an upper end) of Mbed TLS in a field. "All versions" is (0,).

    Raises ValueError for a part that has figures but no range this reader knows.
    """
    closed, opened = [], []
    for seg in _segments(says):
        before = len(closed) + len(opened)
        major = re.match(r"\s*(\d+)(?:\.x)? versions\b", seg)
        floor: Version = (int(major.group(1)),) if major else (0,)
        rest = seg
        for pat, add in ((_NUM + r" ?(?:to|-) ?" + _NUM, lambda m: closed.append((version(m[1]), version(m[2])))),
                         (r"\bto (?:version )?" + _NUM, lambda m: closed.append((floor, version(m[1])))),
                         (r"\bbelow (?:version )?" + _NUM, lambda m: closed.append((floor, version(m[1])[:2] + (version(m[1])[2] - 1,)))),
                         (_NUM + r" and earlier", lambda m: closed.append((floor, version(m[1])))),
                         (_NUM + r" \+", lambda m: opened.append(version(m[1]))),
                         (_NUM + r"\.x\b", lambda m: closed.append((version(m[1]), tuple(map(int, m[1].split("."))) + _ENDLESS))),
                         (_NUM, lambda m: closed.append((version(m[1]), version(m[1]))))):
            for m in re.finditer(pat, rest):
                add(m)
            rest = re.sub(pat, " ", rest)
        if not re.search(r"\d", seg):
            opened.append(floor)
        if len(closed) + len(opened) == before:
            raise ValueError(f"no version range in {seg.strip()!r}")
    return closed, opened


def _fixed(v: Version, first: list[Version]) -> bool:
    """True when `v` is a fixed release or later in its own branch (X.Y), or newer than every fixed release."""
    return bool(first) and (v >= max(first) or any(v[:2] == f[:2] and v >= f for f in first))


def upgrades(resolution: str) -> list[Version]:
    """The Mbed TLS releases that the upgrade sentences of the Resolution section name."""
    out = []
    for s in re.split(r"(?<=[.!?])\s+", " ".join(resolution.split())):
        if re.search(r"\bupgrade\b|^starting with\b", s, re.I):
            for seg in re.split(r"(?i)(?=mbed tls|tf-psa-crypto|mbed crypto|polarssl)", s):
                if seg.lower().startswith("mbed tls"):
                    out += [version(n) for n in re.findall(_NUM, seg)]
    return out


def field(text: str, name: str) -> str | None:
    m = re.search(r"^\*\*" + re.escape(name) + r"\*\*\s*\|[ \t]*(.*)$", text, re.M)
    return m.group(1).strip() if m else None


def affected(text: str, v: Version) -> bool | None:
    """What the advisory says about version `v`; None when "Affects" cannot be read."""
    says = field(text, "Affects") or ""
    try:
        closed, opened = ranges(says)
    except ValueError:
        return None
    if any(_in(v, low, high) for low, high in closed):
        return True
    if any(v >= low for low in opened):
        try:
            n_closed, n_open = ranges(field(text, "Not affected") or "")
        except ValueError:
            n_closed, n_open = [], []  # then it takes nothing off the list
        if any(_in(v, low, high) for low, high in n_closed) or _fixed(v, n_open):
            return False
        m = re.search(r"^#+\s*Resolution[^\n]*\n(.*?)(?=^#|\Z)", text, re.M | re.S)
        return not _fixed(v, upgrades(m.group(1) if m else ""))
    if closed or opened or re.search(r"tf-psa-crypto|mbed crypto|polarssl", says, re.I):
        return False
    return None


def advisories(files: dict[str, str], installed: str) -> list[dict]:
    """The advisories of `files` (name -> text) that name version `installed`, in the shape scan.py stores."""
    try:
        v = version(installed)
    except ValueError as exc:
        raise ListError(f"{installed!r} is not a version number") from exc
    ours = {n: t for n, t in files.items() if n.startswith(PREFIX) and n.endswith(".md")}
    out: dict[str, dict] = {}
    for name, text in sorted(ours.items()):
        title = field(text, "Title")
        if not title or not field(text, "Affects"):
            raise ListError(f"{name} has no Title or no Affects line: the format has changed")
        hit = affected(text, v)
        if hit is False:
            continue
        slug = name[:-len(".md")]
        cve = re.search(r"CVE-\d{4}-\d{4,}", field(text, "CVE") or "")
        severity = (field(text, "Severity") or "").strip().lower()
        summary = ("" if hit else UNREAD) + " ".join(re.sub(r"<[^>]+>|[`*\\]", "", title).split())
        vid = cve.group(0) if cve else slug
        if vid in out:
            raise ListError(f"{name}: {vid} is in the list twice")
        out[vid] = {"id": vid, "severity": severity if severity in ("critical", "high", "medium", "low") else "unrated",
                    "summary": summary if len(summary) <= 160 else summary[:157].rstrip() + "...",
                    "url": f"{PAGE}{slug}/"}
    return [out[k] for k in sorted(out)]


def _git(args: list[str], stdin: bytes | None = None, timeout: int = 180) -> bytes:
    # A hook or a rebase sets GIT_DIR and others: the clone must not read the repository this runs in.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1")
    return subprocess.run([*GIT, *args], input=stdin, capture_output=True, check=True, timeout=timeout, env=env).stdout


def fetch(tries: int = 3) -> tuple[str, dict[str, str]]:
    """(commit, name -> text) of the advisory files, read from the objects of a shallow clone without a checkout."""
    last: Exception | None = None
    for _ in range(tries):
        with tempfile.TemporaryDirectory(prefix="kb-mbedtls-") as tmp:
            dest = str(pathlib.Path(tmp) / "docs")
            try:
                _git(["clone", "--quiet", "--depth", "1", "--no-checkout", "--no-tags", "--", REPO, dest])
            except (OSError, subprocess.SubprocessError) as exc:
                last = exc
                continue
            try:
                return _read(dest)
            except (OSError, subprocess.SubprocessError, UnicodeDecodeError, ValueError) as exc:
                raise ListError(f"{REPO}: {exc}") from exc
    raise Unreachable(f"cannot clone {REPO}: {last}")


def _read(dest: str) -> tuple[str, dict[str, str]]:
    commit = _git(["-C", dest, "rev-parse", "HEAD"]).decode().strip()
    names, wanted = [], []
    for line in _git(["-C", dest, "ls-tree", "-l", "-z", "HEAD", f"{FOLDER}/"]).decode().split("\0"):
        if not line:
            continue
        meta, _, path = line.partition("\t")
        mode, kind, sha, size = meta.split()
        name = path.rsplit("/", 1)[-1]
        if kind == "blob" and mode == "100644" and name.startswith(PREFIX):  # no symbolic link is followed
            if int(size) > MAX_BYTES:
                raise ValueError(f"{path} has {size} bytes")
            names.append(name)
            wanted.append(sha)
    data = _git(["-C", dest, "cat-file", "--batch"], stdin="".join(f"{s}\n" for s in wanted).encode())
    out, at = {}, 0
    for name in names:
        end = data.index(b"\n", at)
        size = int(data[at:end].split()[2])
        out[name] = data[end + 1:end + 1 + size].decode("utf-8")
        at = end + 1 + size + 1
    if len(out) < MIN_ADVISORIES:
        raise ValueError(f"{len(out)} advisories found, at least {MIN_ADVISORIES} expected: the list has moved or changed")
    return commit, out


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        commit, files = fetch()
        found = advisories(files, argv[0])
    except (ListError, Unreachable) as exc:
        print(f"mbedtls_list: FAILED: {exc}")
        return 2
    print(f"mbedtls_list: {len(files)} advisories at {commit[:12]}; {len(found)} name {argv[0]}")
    for a in found:
        print(f"  {a['id']} ({a['severity']}): {a['summary']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
