#!/usr/bin/env bash
# Build kb-core twice and compare byte for byte. Run by CI (ci-cross-build.yml, job Reproducible build) and, in the CI
# image, by the pre-flight (tools/preflight.sh --container).
#
# Compared: every object and static library of the Cortex-M0+, M4F and M7F builds (kb_parts_cross with the CANopenNode
# glue, and the ThreadX backend and kernel), the port SDK archive and manifest, the SBOMs and the OpenVEX statements.
# The second build differs from the first in the checkout path, the build path, the file times, the time zone, the
# locale, the umask and the number of parallel jobs. Debug information is on, and -ffile-prefix-map takes the two
# paths out of it, and the archives are made with `ar D`: without it the static libraries differ by the member times.
# A consumer needs both settings to get the same bytes.
# Not covered: another machine, another compiler version, host libraries, ESP-IDF builds, the release's source
# archive (made by ci-tools) and any linked image.
#
#   tools/preflight/reproducible.sh [SRC]     SRC: a checkout with third_party/threadx and canopennode (default .)
#   BUILD_DIR: where to work; it must not exist yet (default: a new temporary folder). The script removes nothing.
# Needs git, python3, cmake, ninja and arm-none-eabi-gcc.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
set -euo pipefail
src="$(cd "${1:-.}" && pwd)"
for f in third_party/threadx/common/inc/tx_api.h third_party/canopennode/CANopen.c; do
  [ -f "$src/$f" ] || { echo "missing $f: git submodule update --init third_party/threadx third_party/canopennode"; exit 2; }
done
if [ -n "${BUILD_DIR:-}" ]; then
  [ ! -e "$BUILD_DIR" ] || { echo "BUILD_DIR $BUILD_DIR exists: give a path that does not"; exit 2; }
  mkdir -p "$BUILD_DIR"; work="$(cd "$BUILD_DIR" && pwd)"
else
  work="$(mktemp -d "${TMPDIR:-/tmp}/kb-repro.XXXXXX")"
fi
version="$(sed -n 's/^set(KB_VERSION_\(MAJOR\|MINOR\|PATCH\) \([0-9]*\)).*/\2/p' "$src/cmake/kb_version.cmake" | paste -sd. -)"

# build <checkout> <build root> <output folder> <jobs>
build() {
  local tree="$1" root="$2" out="$3" jobs="$4" spec core port flags rtos b tc map args targets
  mkdir -p "$root" "$out/release"
  python3 -I "$tree/tools/release/port_sdk.py" build --root "$tree" --version "$version" --out "$out/release" >/dev/null
  python3 -I "$tree/tools/release/release_sbom.py" build --root "$tree" --tag "v$version" --commit HEAD --out "$out/release" >/dev/null
  python3 -I "$tree/tools/release/release_vex.py" build --root "$tree" --tag "v$version" --commit HEAD --out "$out/release" >/dev/null
  for spec in "cortex_m0:-mcpu=cortex-m0plus -mthumb -mfloat-abi=soft" \
              "cortex_m4:-mcpu=cortex-m4 -mthumb -mfloat-abi=hard -mfpu=fpv4-sp-d16" \
              "cortex_m7:-mcpu=cortex-m7 -mthumb -mfloat-abi=hard -mfpu=fpv5-d16"; do
    port="${spec%%:*}"; flags="${spec#*:}"
    for rtos in NONE THREADX; do
      b="$root/$port-$rtos"; tc="$root/$port-$rtos.cmake"
      map="-ffile-prefix-map=$tree=/kb -ffile-prefix-map=$b=/build"
      {
        echo "set(CMAKE_SYSTEM_NAME Generic)"
        echo "set(CMAKE_SYSTEM_PROCESSOR arm)"
        echo "set(CMAKE_C_COMPILER arm-none-eabi-gcc)"
        echo "set(CMAKE_CXX_COMPILER arm-none-eabi-g++)"
        echo "set(CMAKE_ASM_COMPILER arm-none-eabi-gcc)"
        echo "set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)"
        echo "set(CMAKE_C_FLAGS_INIT \"$flags -g -ffunction-sections -fdata-sections $map\")"
        echo "set(CMAKE_CXX_FLAGS_INIT \"$flags -g -ffunction-sections -fdata-sections $map\")"
        echo "set(CMAKE_ASM_FLAGS_INIT \"$flags -g -x assembler-with-cpp $map\")"
        # Deterministic archives (ar D): without it the Arm toolchain's ar stores each member's time and mode.
        for lang in C CXX ASM; do
          echo "set(CMAKE_${lang}_ARCHIVE_CREATE \"<CMAKE_AR> qcD <TARGET> <LINK_FLAGS> <OBJECTS>\")"
          echo "set(CMAKE_${lang}_ARCHIVE_APPEND \"<CMAKE_AR> qD <TARGET> <LINK_FLAGS> <OBJECTS>\")"
          echo "set(CMAKE_${lang}_ARCHIVE_FINISH \"<CMAKE_RANLIB> -D <TARGET>\")"
        done
      } >"$tc"
      args=(-DKB_MCU=HOST "-DKB_RTOS=$rtos"); targets=(kb_parts_cross)
      if [ "$rtos" = THREADX ]; then
        args+=("-DKB_THREADX_PORT=$port" -DKB_PARTS=rtos); targets=(kb_rtos_backend_threadx threadx)
      fi
      cmake -S "$tree" -B "$b" -G Ninja -DCMAKE_BUILD_TYPE=MinSizeRel "-DCMAKE_TOOLCHAIN_FILE=$tc" "${args[@]}" \
        >"$b.log" 2>&1 || { tail -30 "$b.log"; return 1; }
      cmake --build "$b" --parallel "$jobs" --target "${targets[@]}" >>"$b.log" 2>&1 || { tail -30 "$b.log"; return 1; }
      (cd "$b" && find . -type f \( -name '*.obj' -o -name '*.a' \) ! -path '*/CMakeFiles/[0-9]*' -print0 |
        while IFS= read -r -d '' f; do
          mkdir -p "$out/$port-$rtos/$(dirname "$f")"; cp "$f" "$out/$port-$rtos/$f"
        done)
    done
  done
}

one="$work/one/kb-core"; two="$work/a-second-and-longer-location/nested/kb-core"
mkdir -p "$(dirname "$one")" "$(dirname "$two")"
cp -a "$src" "$one"; cp -a "$src" "$two"
find "$two" -path "$two/.git" -prune -o -type f -exec touch -t 200001010000 {} +
echo "build 1 ..."; (export TZ=UTC LANG=C LC_ALL=C; umask 022; build "$one" "$work/one/build" "$work/out1" "$(nproc)")
echo "build 2 ..."; (export TZ=Pacific/Auckland LANG=C.UTF-8 LC_ALL=C.UTF-8; umask 077; build "$two" "$work/a-second-and-longer-location/nested/build" "$work/out2" 1)

list() { (cd "$1" && find . -type f -print0 | sort -z | xargs -0 sha256sum); }
list "$work/out1" >"$work/out1.sha256"; list "$work/out2" >"$work/out2.sha256"
objects="$(grep -c '\.obj$' "$work/out1.sha256" || true)"
libs="$(grep -c '\.a$' "$work/out1.sha256" || true)"
release="$(grep -c ' \./release/' "$work/out1.sha256" || true)"
echo "compared: $objects objects, $libs static libraries, $release release files"
if [ "$objects" -eq 0 ] || [ "$libs" -eq 0 ] || [ "$release" -lt 4 ]; then echo "FAIL: too little was built to compare"; exit 1; fi
if ! diff "$work/out1.sha256" "$work/out2.sha256"; then echo "FAIL: the two builds differ (files above)"; exit 1; fi
echo "PASS reproducible: the two builds are byte for byte equal"
