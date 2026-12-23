#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
"""Code-size and stack-frame budgets of the code kb-core itself compiles for Cortex-M (tools/budgets/budgets.json).

  budgets.py [--root DIR] [--work DIR] [--budgets FILE]

Builds, for Cortex-M0+, M4F and M7F with Arm GCC, MinSizeRel and -fstack-usage: the cross target kb_parts_cross (the
boundary sources of the parts, the CANopenNode glue among them) and the ThreadX backend. Then checks, per group of
objects and per core, the bytes of code and constants (text), the bytes of static RAM (data + bss) and the largest
stack frame of one function. It fails on a value over its budget, on a frame whose size the compiler cannot bound, on a
measured group without a budget and on a budget without a measured group.

The budgets are the values measured with Arm GNU 14.3.rel1 on 2026-12-23 plus 10 %, rounded up to 64 bytes (text) and
16 bytes (RAM, frame). Raise one only in the pull request that needs it, and say why there.

Not measured: the header-only templates (a program sizes those, not this library), the stack of a call chain (only one
function's own frame), the third-party stacks (ThreadX, CANopenNode) and any linked image.

Needs arm-none-eabi-gcc on the PATH, and third_party/threadx and third_party/canopennode checked out. --work must
not exist yet (default: a new temporary folder); nothing is removed.

Exit code 0: within budget; 1: a check failed; 2: cannot measure.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import tempfile

CORES = {
    "cortex-m0plus": ("cortex_m0", "-mcpu=cortex-m0plus -mthumb -mfloat-abi=soft"),
    "cortex-m4": ("cortex_m4", "-mcpu=cortex-m4 -mthumb -mfloat-abi=hard -mfpu=fpv4-sp-d16"),
    "cortex-m7": ("cortex_m7", "-mcpu=cortex-m7 -mthumb -mfloat-abi=hard -mfpu=fpv5-d16"),
}
# group -> the sources whose objects it sums; "headers" is every generated header check.
GROUPS = {
    "rtos-none": ("components/lib/rtos/backends/none/",),
    "rtos-threadx": (),  # every object of the backend's own target
    "canopen-glue": ("components/lib/canopen/boundary/co_driver_kb.cpp", "components/lib/canopen/boundary/device_node.cpp"),
    "headers": ("kb_header_checks/",),
}


class CannotMeasure(Exception):
    pass


def run(cmd: list[str], log: pathlib.Path) -> None:
    with log.open("a") as out:
        if subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT).returncode != 0:
            raise CannotMeasure(f"{' '.join(cmd[:4])} ... failed:\n" + "\n".join(log.read_text().splitlines()[-25:]))


def build(root: pathlib.Path, work: pathlib.Path, core: str, rtos: str) -> pathlib.Path:
    port, flags = CORES[core]
    tc = work / f"{core}.cmake"
    tc.write_text(
        "set(CMAKE_SYSTEM_NAME Generic)\nset(CMAKE_SYSTEM_PROCESSOR arm)\n"
        "set(CMAKE_C_COMPILER arm-none-eabi-gcc)\nset(CMAKE_CXX_COMPILER arm-none-eabi-g++)\n"
        "set(CMAKE_ASM_COMPILER arm-none-eabi-gcc)\nset(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)\n"
        + "".join(f'set(CMAKE_{lang}_FLAGS_INIT "{flags} -ffunction-sections -fdata-sections -fstack-usage")\n'
                  for lang in ("C", "CXX"))
        + f'set(CMAKE_ASM_FLAGS_INIT "{flags} -x assembler-with-cpp")\n')
    out = work / f"{core}-{rtos.lower()}"
    cmd = ["cmake", "-S", str(root), "-B", str(out), "-G", "Ninja", "-DCMAKE_BUILD_TYPE=MinSizeRel",
           f"-DCMAKE_TOOLCHAIN_FILE={tc}", "-DKB_MCU=HOST", f"-DKB_RTOS={rtos}"]
    target = "kb_parts_cross"
    if rtos == "THREADX":
        cmd += [f"-DKB_THREADX_PORT={port}", "-DKB_PARTS=rtos"]
        target = "kb_rtos_backend_threadx"
    run(cmd, work / f"{core}-{rtos.lower()}.log")
    run(["cmake", "--build", str(out), "--target", target], work / f"{core}-{rtos.lower()}.log")
    return out


def group_of(obj: pathlib.Path) -> str | None:
    """The group of an object file, from the source path CMake names it after."""
    name = obj.as_posix()
    # The ThreadX backend's target sits in its source folder, so its object names carry no leading folders.
    if "/kb_rtos_backend_threadx.dir/" in name:
        return "rtos-threadx"
    for group, sources in GROUPS.items():
        if any((src if src.endswith("/") else src + ".obj") in name for src in sources):
            return group
    return None


def sizes(obj: pathlib.Path) -> tuple[int, int]:
    out = subprocess.run(["arm-none-eabi-size", "-B", str(obj)], capture_output=True, text=True, check=True).stdout
    text, data, bss = (int(v) for v in out.splitlines()[1].split()[:3])
    return text, data + bss


def measure(builds: list[pathlib.Path]) -> tuple[dict[str, dict[str, int]], list[str]]:
    result: dict[str, dict[str, int]] = {}
    unbounded: list[str] = []
    for tree in builds:
        for obj in sorted(tree.rglob("*.obj")):
            group = group_of(obj)
            if group is None:
                continue
            row = result.setdefault(group, {"text": 0, "ram": 0, "frame": 0, "objects": 0})
            text, ram = sizes(obj)
            row["text"] += text
            row["ram"] += ram
            row["objects"] += 1
            su = obj.with_suffix(".su")
            if not su.is_file() and text:
                raise CannotMeasure(f"no stack-usage file beside {obj}")
            for line in su.read_text().splitlines() if su.is_file() else []:
                where, size, kind = line.rsplit("\t", 2)
                row["frame"] = max(row["frame"], int(size))
                if kind == "dynamic":
                    unbounded.append(f"{group}: {where}")
    return result, unbounded


def check(measured: dict, budgets: dict, unbounded: list[str]) -> list[str]:
    fails = [f"stack frame without a bound: {u}" for u in sorted(set(unbounded))]
    for core in sorted(set(measured) | set(budgets)):
        have, want = measured.get(core, {}), budgets.get(core, {})
        for group in sorted(set(have) | set(want)):
            if group not in want:
                fails.append(f"{core} {group}: measured but has no budget")
            elif group not in have:
                fails.append(f"{core} {group}: has a budget but nothing was measured")
            else:
                for key in ("text", "ram", "frame"):
                    if have[group][key] > want[group][key]:
                        fails.append(f"{core} {group}: {key} {have[group][key]} B over the budget {want[group][key]} B")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--work")
    ap.add_argument("--budgets")
    args = ap.parse_args()
    root = pathlib.Path(args.root).resolve()
    budgets = json.loads(pathlib.Path(args.budgets or root / "tools/budgets/budgets.json").read_text())
    try:
        for sub in ("third_party/threadx/common/inc/tx_api.h", "third_party/canopennode/CANopen.c"):
            if not (root / sub).is_file():
                raise CannotMeasure(f"{sub} is missing: git submodule update --init third_party/threadx "
                                    "third_party/canopennode")
        if args.work:
            work = pathlib.Path(args.work).resolve()
            work.mkdir(parents=True, exist_ok=False)
        else:
            work = pathlib.Path(tempfile.mkdtemp(prefix="kb-budgets."))
        measured, unbounded = {}, []
        for core in CORES:
            trees = [build(root, work, core, "NONE"), build(root, work, core, "THREADX")]
            measured[core], more = measure(trees)
            unbounded += more
    except (CannotMeasure, subprocess.CalledProcessError, FileExistsError) as e:
        print(f"cannot measure: {e}", file=sys.stderr)
        return 2
    print("| Core | Group | Objects | text B (budget) | data+bss B (budget) | largest frame B (budget) |")
    print("| --- | --- | --- | --- | --- | --- |")
    for core, groups in measured.items():
        for group, row in sorted(groups.items()):
            want = budgets.get(core, {}).get(group, {})
            cells = " | ".join(f"{row[k]} ({want.get(k, '-')})" for k in ("text", "ram", "frame"))
            print(f"| {core} | {group} | {row['objects']} | {cells} |")
    fails = check(measured, budgets, unbounded)
    for f in fails:
        print(f"FAIL {f}")
    print("PASS budgets" if not fails else f"{len(fails)} budget failure(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
