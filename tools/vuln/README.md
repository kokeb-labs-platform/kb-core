# tools/vuln/

The known-vulnerability scan of the components this kb-core revision pins: every driver at its pinned tag, the
ThreadX kernel, the ESP-IDF release, and what `scope.json` adds (below). Each is looked up in the
[OSV](https://osv.dev) database by the commit of its pin; for Mbed TLS the project's own list is read too. Standard
library only; the scan workflow is `.github/workflows/ci-vulnerabilities.yml`.

```bash
python3 tools/vuln/scan.py                          # scan (network) and write configurator/data/vulnerabilities.json
python3 tools/vuln/scan.py --keep-if-unreachable    # the same; keeps the stored file when a service does not answer
python3 tools/vuln/scan.py --check                  # validate the committed file: schema, sums, order (no network)
python3 tools/vuln/scan.py --offline-fixture F --out OUT --date 2026-01-01    # answers from a fixture (tests)
python3 tools/vuln/collect.py --site configurator/data --docs docs/assurance/vulnerabilities.md
python3 tools/vuln/collect.py --site configurator/data --docs docs/assurance/vulnerabilities.md --check
python3 tools/vuln/mbedtls_list.py 3.6.8            # what the upstream Mbed TLS list says of a version (network)
python3 tools/vuln/idf_pin.py                       # the ESP-IDF version is the same in CI, SBOM, scope and SOUP list
python3 tools/vuln/tests/run.py                     # the tests (ctest: kb_vuln_unit)
```

Exit status of `scan.py`: 0 done (advisories found are reported, not an error), 1 `--check` found a problem, 2 the
scan itself failed (network, an answer it cannot read, a component it cannot resolve); a failed scan writes nothing.
With `--keep-if-unreachable` (the docs build from main) a service that does not answer, or a Mbed TLS list that cannot be
read, is a warning and status 0, as long as the stored file is valid; every other failure is still status 2.
`collect.py` writes `vulnerabilities.js` (the file as a script for the page) and the Markdown page; its `--check`
judges the page as of the scan's own date, so it never depends on the clock and never rescans.

## The scope list

`scope.json` (`kb-scope/1`, `catalog/schemas/vuln-scope.schema.json`) names the components beyond the drivers, ThreadX
and ESP-IDF: the libraries and toolchains of the pinned ESP-IDF release (FreeRTOS kernel, Mbed TLS, cJSON, protobuf-c,
spiffs, micro-ecc, the ESP32 GCC and CMake), the compilers of the gates (Arm GCC, LLVM), the newest kb-core release and
the newest ESP32 port release. Each has a tag (or its own commit) and `from`, the file where its version was read. An
entry read from ESP-IDF carries `idf`; when `tools/kb/sbom.py` moves ESP-IDF, `scan.py` stops with an error until the
list is read again. `idf_pin.py` fails when the version in `sbom.py` differs from the ESP-IDF containers of the
workflows (which must be pinned by digest), the configurator's SBOM, this list or the SOUP list; its test runs with
the others. Where ESP-IDF ships a fork, the upstream tag of the same version is asked about and the entry says
so in `note`. `not_scanned` lists what is left out and why; it is copied into the output and the page. `scan.py --check`
also fails when a driver gitlink, a driver of `catalog/compat.json` or ThreadX is missing from the data.

## The Mbed TLS list

OSV holds only a part of the advisories of Mbed TLS: on 2026-12-31 it had 2 of the 21 of November 2026 that name 3.6.7.
The entry of `scope.json` therefore has `advisory_list: mbedtls`, and `mbedtls_list.py` reads the
[upstream list](https://mbed-tls.readthedocs.io/en/latest/security-advisories/) as well.

- **Source:** the Markdown files of the public repository `Mbed-TLS/mbedtls-docs`, from a shallow clone. The address is a
  constant, no login is used, and nothing is checked out or run.
- **Which advisories count:** the ones whose *Affects* line holds the version. "All versions" counts too, unless
  *Not affected* or the upgrade sentence of *Resolution* names this version or an earlier one of its branch. An advisory
  that no release fixes therefore stays open. The exact order is in the head of the script.
- **When the text cannot be understood:** the advisory is listed, and its summary says that a person must read it.
- **Double entries:** an advisory that OSV also has appears once, with OSV's link and the higher severity.
- **When the list cannot be read** (no answer, a changed layout, fewer than 80 files) the scan fails; only the docs build
  from main keeps the stored data. The scan never falls back to OSV alone.

The list is asked about the version number, not the commit. A fix that Espressif adds to its fork is not seen.

## The reviewed list

`reviewed.json` (`kb-vex/1`, `catalog/schemas/vex.schema.json`) holds advisories that were checked against their
primary source. `scan.py` reads it, adds a `review` to each advisory an entry covers, and counts it as reviewed, not
open; only open advisories open the issue. Fields: `id`, `aliases`, `component`, `component_version`, `status`
(`fixed_in_pinned_version`; `not_affected` is allowed and unused), `reason`, `source` (https URL), `reviewed` (date).

To add an entry, the **review rule** applies: the primary source (for ThreadX the upstream GitHub security advisory,
`gh api repos/eclipse-threadx/threadx/security-advisories/GHSA-...`) must name our exact pinned version as patched.
Check that, then write the reason as plain fact (what the source says, which version is pinned), put the advisory URL
in `source` and today's date in `reviewed`. Do not add inference (for example that code is not compiled) to the data.
`component_version` is the version string the scan prints for the component; an entry stops applying when the pin
moves, and the advisory is open again. Then run `scan.py` and `collect.py` and commit the regenerated files.

Known data issue (nothing filed): OSV's range for the eight ThreadX advisories ends with `last_affected` at the pinned
commit and has no `fixed` event, although the upstream advisories list the pinned release as patched; see
[Known data issues](../../docs/configurator.md#known-data-issues).

Schema: `catalog/schemas/vulnerabilities.schema.json` (`kb-vulns/1`; `status` is `none known`, `advisories open` or
`reviewed: ...`). Guide:
[Vulnerability data](../../docs/configurator.md#vulnerability-data).
