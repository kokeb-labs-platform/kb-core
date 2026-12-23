#!/usr/bin/env bash
# The host tests and examples of kb-core under ThreadSanitizer: the threaded suites of dma, rtos (the std::thread
# backend), handlers and runtime, with every other host test beside them. Run by CI (ci-tsan.yml) and, in the CI
# image, by the pre-flight (tools/preflight.sh --container).
#
#   tools/preflight/tsan.sh [SRC]          SRC: the checkout (default .)
#   CXX, CC (default clang++-18, clang-18), JOBS (default: every core),
#   BUILD_DIR: where to build; it must not exist yet (default: a new temporary folder). The script removes nothing.
#   TSAN_REPEAT (default 3): each test must pass this many times in a row, because a race shows only on some schedules.
#
# Not covered: the FreeRTOS and ThreadX kernels (their host ports schedule with signals, which ThreadSanitizer cannot
# follow as threads), any target, and an interleaving no test produces. The tool tests (ctest label `tools`, Python
# and build checks of no instrumented program) are left out.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
set -euo pipefail
cd "${1:-.}"
if [ -n "${BUILD_DIR:-}" ]; then
  [ ! -e "$BUILD_DIR" ] || { echo "BUILD_DIR $BUILD_DIR exists: give a path that does not"; exit 2; }
  mkdir -p "$BUILD_DIR"
  build="$BUILD_DIR"
else
  build="$(mktemp -d "${TMPDIR:-/tmp}/kb-tsan.XXXXXX")"
fi
jobs="${JOBS:-$(nproc)}"
cc="${CC:-clang-18}" cxx="${CXX:-clang++-18}"
flags="-fsanitize=thread -fno-omit-frame-pointer -O1 -g"
export TSAN_OPTIONS="halt_on_error=1:second_deadlock_stack=1"

# Canary: a deliberate data race must be reported, or a clean run below would prove nothing.
cat >"$build/race.cpp" <<'CPP'
#include <thread>
int main() {
  int shared = 0;
  std::thread other([&shared] { for (int i = 0; i < 1000; ++i) { ++shared; } });
  for (int i = 0; i < 1000; ++i) { ++shared; }
  other.join();
  return 0;
}
CPP
"$cxx" -std=c++20 -pthread -fsanitize=thread -g "$build/race.cpp" -o "$build/race"
if "$build/race" >"$build/race.log" 2>&1 || ! grep -q "WARNING: ThreadSanitizer: data race" "$build/race.log"; then
  cat "$build/race.log"; echo "FAIL: ThreadSanitizer did not report the canary race"; exit 1
fi
echo "canary: the deliberate race was reported"

cmake -S . -B "$build/kb" -G Ninja -DCMAKE_BUILD_TYPE=Debug -DCMAKE_C_COMPILER="$cc" -DCMAKE_CXX_COMPILER="$cxx" \
  -DCMAKE_C_FLAGS="$flags" -DCMAKE_CXX_FLAGS="$flags" -DCMAKE_EXE_LINKER_FLAGS=-fsanitize=thread \
  -DKB_BUILD_TESTS=ON -DKB_BUILD_EXAMPLES=ON
cmake --build "$build/kb" --parallel "$jobs"
ctest --test-dir "$build/kb" --output-on-failure --timeout 600 --parallel "$jobs" \
  --repeat "until-fail:${TSAN_REPEAT:-3}" -LE '^tools$'
