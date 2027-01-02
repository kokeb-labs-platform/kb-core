# Testing and CI

## Per part

| Part | Unit tests | Fuzz | Mutation | Other |
| --- | --- | --- | --- | --- |
| utils | Every function, boundaries, `static_assert` tests, compile-fail tests | containers, CRCs, curves | yes | Branch coverage is measured, not at 100 % ([results](assurance/evidence.md)) |
| rtos | `none` backend with the fake clock; FreeRTOS and ThreadX boundaries over fake kernels; the threaded suite on std::thread and on the ThreadX Linux port | queue and flag sequences | yes | ESP32 builds, ThreadX backend and kernel for Cortex-M0+, M4F, M7F |
| interfaces | Concept conformance per port, compile-fail tests, host fault injection | loopback bus scripts | yes | ESP-IDF build of the ESP32 port |
| handlers | Bindings over host ports and chip models; start-up plans stage by stage; both thread models; health transitions | command sequences | handler core yes, bindings no | Integration matrix |
| runtime | Channels, rings, safe line and worker, part table, start runner, presence hub; compile-fail tests for every table rule; review regression tests | - | yes | `std::thread` stress tests |
| canopen | The CiA 402 tables: every controlword, every (state, trigger, option) pair, the statusword of every state, option codes, modes; the device node and the driver layer over the host controller | any CAN traffic, timing and bus fault on the device node | tables generated, device node from the catalogue | - |
| components/ports/esp32 | Link-seam host tests of each boundary file | - | - | ESP-IDF v5.5 build of its examples |

## Coverage and mutation

- **Coverage:** gcovr with GCC 14 measures the library code: `components/lib/<part>/inc` of every part, the RTOS
  backends and the two CANopenNode glue files of `kb::canopen` (CANopenNode itself is third-party code and is not
  counted). The enforced floors are 85 % of lines and 75 % of branches (level `high`) and 97 % of MC/DC (GCC
  `-fcondition-coverage`; kb-core's own floor, just under the measured 97.2 %, so that it cannot regress. It is not
  100 % MC/DC). At the release candidate `v0.1.0-rc.5` lines were 100.0 % and branches
  95.6 %, so 100 % of branches is a goal that is not met. The measured values per part and the files below 100 % are
  on the [test evidence](assurance/evidence.md) page, the one place for these numbers. Tests pass their inputs through
  `kb_test::Rt()` (a volatile copy), so a `constexpr` function runs at run time and is measured, instead of being
  folded by the compiler.
- **Test counts:** a count depends on the build that ran it. The evidence page counts every part built and tested
  alone (the five library parts, 294 tests at `v0.1.0-rc.5`); the `canopen` part is also built alone (69 tests in the
  same run) and is not in that total. The coverage and sanitizer build compiles the whole
  tree once and ran 132 CTest tests in run [50609211968][run-full]. The two counts are not additive and not a
  mismatch.
- **Mutation:** level `high`, enforced: every scored mutant is killed. A mutant that cannot change behaviour (an
  initial value every path overwrites, a comparison whose two forms agree at the only value where they differ, a
  compile-time margin) is listed in `docs/assurance/equivalent-mutants.yml` with its reason; never deleted. The handler
  core (`kb/handlers/common`) has generated mutants like the other parts. The handler bindings
  (`kb/handlers/bindings`) have none: their tests are integration tests that need every driver's submodule, so they
  rely on coverage and the integration matrix.
  The full set (12 shards; the mutant counts of each release are on the
  [test evidence](assurance/evidence.md) page) runs on `main`, on `v*` tags and in the merge queue. A pull request
  mutates only the code it changes: the generated mutants on the lines the pull request adds or modifies, and the
  catalogue mutants whose line or catalogue entry is in the diff (`ru-mutation`, `changed_only`). The 100 % gate
  applies to that subset. Add the label `full-ci` before the push to run the full set on a pull request; a pull request
  that changes the build (`cmake/`, `CMakeLists.txt`, `kb.yml`, `third_party/`), the shared test support
  (`tests/fakes`, `tests/harness`), the equivalent-mutant record or the CI workflows runs the full set without the
  label, because those can change the verdict of lines the diff does not show. A weakened test is not seen by the
  changed-only run (its lines are not in `mutate_paths`); `main` catches it after the merge.
- Locally: `python3 tools/prepush/prepush.py` checks the generated data and the site (`--smoke` for the seconds-long
  offline part); `tools/preflight.sh --container` runs coverage, sanitizers and fuzzing in the CI image.
- **Hung tests:** every kb-core CTest test has a `TIMEOUT` of `KB_TEST_TIMEOUT` seconds (120 by default, about ten
  times the slowest suite's normal run), and the preflight and container gates pass `ctest --timeout 300` for the
  rest, so a hang fails in minutes instead of holding a runner.

## CI

<!-- figure: ci-flow -->
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="diagrams/ci-flow.dark.svg">
  <img src="diagrams/ci-flow.svg"
    alt="Flow from the local preflight to a pull request, then always-run and path-gated checks into one
    required gate, with the drivers' own tests never re-run, and a tag producing the release assets that
    a schedule re-scans.">
</picture>
<!-- /figure -->

| Check | Workflow | ci-tools reusable workflow |
| --- | --- | --- |
| Host build, tests, clang-tidy, cppcheck | `ci-host.yml` | `ru-host-ci` |
| Coverage, sanitizers, fuzz, complexity (level `high`) | `ci-quality.yml` | `ru-host-quality` |
| ThreadSanitizer on the host tests and examples | `ci-tsan.yml` | - (`tools/preflight/tsan.sh`) |
| MISRA C++:2023 and KB-CPP20 (level `high`): the parts, and the handler bindings with the CANopenNode glue | `ci-misra.yml` | `ru-misra` (two jobs) |
| Cortex-M cross build | `ci-cross-build.yml` | `ru-cross-build` |
| Code size, static RAM and stack-frame budgets on Cortex-M | `ci-cross-build.yml` | - (`tools/budgets`) |
| Reproducible build: two builds, byte for byte | `ci-cross-build.yml` | - (`tools/preflight/reproducible.sh`) |
| ESP32 port and its examples | `ci-esp32.yml` | `ru-build` |
| Docs | `ci-docs.yml` | `ru-mkdocs-publish` |
| DCO, org standard, lint, handbook, drift | `ci-repo-checks.yml` | `ru-repo-checks` |
| Each part alone, install consumers | `ci-standalone.yml` | `ru-cmake-matrix` |
| Integration of pinned drivers | `ci-integration.yml` | `ru-cmake-matrix`, `ru-host-ci` |
| Mutation | `ci-mutation.yml` | `ru-mutation` |
| Pin hygiene | `ci-pins.yml` | `ru-pin-hygiene` |
| Layering and poison build | `ci-layering.yml` | `ru-layering` |
| compat.yml | `ci-catalog.yml` | `ru-catalog` |
| Layout allowlist, retired locations, example index | `ci-layout.yml` | - (`tools/layout`, `tools/examples`) |
| Driver ranges and compatibility records | `ci-layout.yml` | - (`tools/compat`) |
| New driver tags with the newest two releases (daily, not in the gate) | `daily-driver-compat.yml` | - (`tools/compat`) |
| Release lock, SBOM, CVE scan, licence report | `release.yml` | `ru-release-evidence` |

**Not re-run for driver content**: unit tests, coverage, mutation, fuzzing, MISRA, clang-tidy, cppcheck,
complexity and handbook checks of the drivers. Each pinned driver passed them in its own CI at its release tag;
pin hygiene proves the pin is that tag ([ADR-0004](adr/ADR-0004-ci-strategy.md)).

### Which change runs which jobs

A push to a pull request branch starts one run (the `pull_request` event). Pushes start CI only on `main` and on
`v*` tags, so the same commit is not built twice. The two long jobs, Mutation (shards of 48 to 86 minutes for the full
set) and MISRA (about 30 minutes), are run on a pull request only when it changes something they read. Mutation then
covers the changed code only (see "Coverage and mutation"; the table below says which paths force the full set).
ThreadSanitizer (a few minutes) follows the same decision as those two. The `Changed files` job decides, and the `CI gate` counts a job skipped by that decision as passed. If the
`Changed files` job itself fails or is cancelled, the gate fails.

| Changed path in the pull request | Mutation, MISRA and ThreadSanitizer | Configurator exports | All other jobs |
| --- | --- | --- | --- |
| `docs/**` (except `docs/assurance/equivalent-mutants.yml`), `*.md`, `CHANGELOG.md`, `mkdocs.yml` | skipped | skipped | run |
| `configurator/**` | skipped | run | run |
| `catalog/**` | skipped | run for `catalog/schemas/**` only | run |
| `tools/kb/**` | skipped | run | run |
| `tools/docs`, `tools/examples`, `tools/release`, `tools/vuln`, `tools/evidence`, `tools/pins`, `tools/catalog`, `tools/include_checker` | skipped | skipped | run |
| `examples/**`, `components/drivers/**`, `components/ports/esp32/**` | skipped | run (`components/**`) | run |
| `components/lib/**`, `components/ports/host/**` | run | run | run |
| `cmake/**`, `CMakeLists.txt`, `kb.yml`, `third_party/**`, `deviations/**` | run | run | run |
| `tools/mutants/**`, `tools/lint/**`, `tools/layout/paths.yml`, `docs/assurance/equivalent-mutants.yml` | run | skipped | run |
| `tests/fakes`, `tests/harness`, `tests/integration`, `tests/poison`, `tests/layering`, `tests/standalone` | run | skipped | run |
| `.github/workflows/ci.yml`, `ci-mutation.yml`, `ci-misra.yml` | run | skipped | run |
| `cmake/**`, `CMakeLists.txt`, `CMakePresets.json`, `kb.yml`, `third_party/**`, `tests/fakes`, `tests/harness`, `docs/assurance/equivalent-mutants.yml`, `ci.yml`, `ci-mutation.yml` | run, mutation on every mutant | as above | run |
| Any other path that runs mutation (the rows above) | run, mutation on the changed code only | as above | run |
| Pull request with the label `full-ci` (add it before the push, then push) | run, mutation on every mutant | run | run |
| Push to `main`, a `v*` tag, a merge queue entry | run, mutation on every mutant | run | run |

"Run" and "skipped" apply to a pull request; every other job runs on every pull request and every push. There is no
scheduled run of the full checks: the trigger policy of ci-tools (docs/triggers.md there) allows `schedule` and
`workflow_dispatch` only for the weekly vulnerability scan (`weekly-vulnerabilities.yml`) and the daily look for driver
tags (`daily-driver-compat.yml`, [ADR-0045](adr/ADR-0045-driver-compatibility-after-release.md)), and otherwise `push`,
`pull_request`, `merge_group` and `workflow_call`. Mutation and MISRA therefore run on `main` after the merge, which
catches anything a filter let through. A push to `main` that a newer push cancels leaves its commit without a
completed full run; the next completed run on `main` covers it.

## Not covered yet

What the checks above do not do, as of 2026-12-20 (checked against CI run
[50609211968](https://github.com/kokeb-labs-platform/kb-core/actions/runs/50609211968) on `main`, whose result was
success). None of these is a gate today.

| Gap | State | First step |
| --- | --- | --- |
| ThreadSanitizer on the RTOS kernels | CI runs the host tests under ThreadSanitizer over the `std::thread` backend (`ci-tsan.yml`); the FreeRTOS and ThreadX kernels and the targets are not run under it, and it sees only the interleavings the tests produce | Race evidence on a kernel or a bench |
| MC/DC above the floor | 97 % is enforced; the conditions above that floor are measured, not gated, and 100 % is not met. Most of the uncovered ones are in the CANopenNode glue ([why](parts/canopen.md#soup-and-the-build)) | Cover the uncovered conditions, then raise the floor |
| Compiler-decided MISRA guidelines in the bindings scan | `misra-bindings` (`ci-misra.yml`) reports Dir 0.3.2 and Rules 5.13.7, 19.0.1 and 19.1.2 as "not enforced (build flags missing)": `ru-misra` also asks for the C++ warning set on the C files of CANopenNode, which build without it on purpose. Every C++ file has the flags, so the compiler does decide them for kb-core's code | `ru-misra` checks the flags of the C++ files under `paths` only |
| MISRA compliance matrix, per-part traceability, review records | Not in the repository; the per-guideline report is a CI artifact | Commit the first matrix from the report |
| Reproducibility beyond one machine | CI builds twice on one runner with one toolchain (Cortex-M objects and libraries with `-ffile-prefix-map` and `ar D`, port SDK, SBOMs, OpenVEX). A build without those two settings is not reproducible. Another machine or compiler, host and ESP-IDF builds and the release source archive are not compared | Compare the release assets with a rebuild |
| Stack and code size beyond kb-core's own objects | Budgets cover the Cortex-M objects kb-core compiles (RTOS backends, CANopenNode glue, header checks): size, static RAM and each function's own frame (`tools/budgets`). Not covered: instantiated templates, the stack of a call chain, ThreadX and CANopenNode, linked images; the ESP32 size report has no limit | A call-graph stack analysis and budgets on a linked image in each HAL |
| Tests on target hardware | None in CI; Cortex-M and ESP32 targets are built and linked, and the ThreadX Linux port runs the host suites | A bench job; bench evidence goes to `docs/assurance/bench/` |
| Driver content | Tests, fuzzing, mutation and MISRA of drivers are not re-run here ([ADR-0004](adr/ADR-0004-ci-strategy.md)) | Per-driver evidence from each driver's own CI |

[run-full]: https://github.com/kokeb-labs-platform/kb-core/actions/runs/50609211968
