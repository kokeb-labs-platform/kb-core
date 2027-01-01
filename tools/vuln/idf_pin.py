#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
"""One ESP-IDF version everywhere: what CI builds with is what the SBOM names and the vulnerability scan asks about.

`tools/kb/sbom.py` names the version. This check compares it with every place that repeats it: the container images of
the workflows (which must also be pinned by digest), the configurator's SBOM, the scan's scope list and the SOUP list.
The ESP32 example matrix names a release branch (`release/vX.Y`), so only its X.Y is compared.

Usage: idf_pin.py    exit 0 when all agree, 1 with one line per difference. No network. Standard library only.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))

from kb import sbom  # noqa: E402  (tools/kb: the SOUP versions are written once, there)

WORKFLOWS = ".github/workflows"
PAGE_SBOM = "configurator/js/generate.js"
SCOPE = "tools/vuln/scope.json"
SOUP = "docs/assurance/soup.md"
MATRIX = "components/ports/esp32/examples/app_config.yml"

IMAGE = re.compile(r"\bespressif/idf(?::([^\s@\"']+))?(@sha256:[0-9a-f]{64}\b)?")


def pinned() -> str:
    """The ESP-IDF version of the SBOM."""
    return next(s["version"] for s in sbom.soup({"mcu": {"family": "esp32"}, "rtos": "none"}) if s["name"] == "esp-idf")


def image_problems(name: str, text: str, version: str) -> tuple[int, list[str]]:
    """(images found, differences) of one workflow. Comments are skipped."""
    found, out = 0, []
    for n, line in enumerate(text.splitlines(), 1):
        for m in IMAGE.finditer(re.sub(r"(^|\s)#.*", "", line)):
            found += 1
            if m.group(1) != version:
                out.append(f"{name}:{n}: the container is ESP-IDF {m.group(1) or 'without a version'}, the SBOM names {version}")
            if not m.group(2):
                out.append(f"{name}:{n}: the ESP-IDF container is not pinned by digest")
    return found, out


def one(name: str, what: str, pattern: str, text: str, want: str) -> list[str]:
    """Every match of `pattern` must be `want`, and there must be one."""
    got = re.findall(pattern, text, re.M)
    if not got:
        return [f"{name}: no {what} found"]
    return [f"{name}: {what} is {g}, expected {want}" for g in got if g != want]


def problems(root: pathlib.Path = ROOT, version: str | None = None) -> list[str]:
    version = version or pinned()

    def read(rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8")

    found, out = 0, []
    for path in sorted((root / WORKFLOWS).glob("*.y*ml")):
        n, errs = image_problems(f"{WORKFLOWS}/{path.name}", path.read_text(encoding="utf-8"), version)
        found += n
        out += errs
    if not found:
        out.append(f"{WORKFLOWS}: no espressif/idf container found; this check has nothing to compare")
    out += one(PAGE_SBOM, "the ESP-IDF version", r"name: 'esp-idf', version: '([^']+)'", read(PAGE_SBOM), version)
    out += [f"{SCOPE}: {c['name']} was read from ESP-IDF {c['idf']}, the SBOM names {version}"
            for c in json.loads(read(SCOPE))["components"] if c.get("idf", version) != version]
    out += one(SOUP, "the ESP-IDF version", r"^\| ESP-IDF \| `?([^\s`|]+)", read(SOUP), version)
    out += one(MATRIX, "the ESP-IDF branch", r"[\"'](release/[^\"']+)[\"']", read(MATRIX),
               "release/" + ".".join(version.split(".")[:2]))
    return out


def main() -> int:
    errs = problems()
    for e in errs:
        print(f"idf_pin: {e}")
    if not errs:
        print(f"idf_pin: ESP-IDF {pinned()} in the containers, the SBOMs, the scan scope and the SOUP list")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
