# ADR-0045: A kb-core release is a tested default; newer drivers are verified against it afterwards

Status: Accepted (owner decision, 2027-01-01). Amends
[ADR-0012](ADR-0012-pins-and-release-lock.md), [ADR-0013](ADR-0013-hosted-configurator.md) and
[ADR-0014](ADR-0014-kb-core-is-the-assembler.md).

## Context

An image may name any catalogued version of a driver (ADR-0014 point 2), but a handler is built and tested only against
the version kb-core pins. Checked in the code at `d97e47a`, and by a local trial:

| Finding | Evidence |
| --- | --- |
| No handler says which driver versions it supports | The bindings, `drivers.lock.yml` and `catalog/compat.yml` hold one pin and no range |
| `kb_core_min` checks nothing today | `null` in all 71 driver versions of `configurator/data/catalog.json` |
| The command line does not say that a version is untested | Neither resolver has such a code; `KB-RES-W01` only says "release candidate" |
| The site's warning tells nothing | `build_catalog.py` writes `tested_sets: []`, so `CFG-SET-001` ("untested") appears for every selection, kb-core's own pins included |
| An older kb-core gets today's pins | The catalogue has one `pinned` per driver, not one per kb-core release: `kb resolve` with kb-core rc.5 and mcp9700 unnamed picks mcp9700 rc.3; rc.5 shipped with rc.1 |
| That default can be broken | mcp9700 rc.3 added `Error::NoDevice`; the rc.5 binding does not handle it and its test does not build with kb-core's warning flags |
| The catalogue is rebuilt by a hand-made pull request | For example #86. Until it merges, a new driver tag makes "Catalogue is current" fail on unrelated pull requests (#71) |
| A release does not publish its lock or `compat.yml` | `release.yml` marks the lock as pending; neither is among the v0.1.0-rc.6 files |

The trial (Apple Clang 21, host, each driver's binding test) ran the rc.6 driver pins against both handler sets. With
the rc.6 handlers 22 of 22 passed, with the rc.5 handlers 21 of 22 (ws2812_rmt, ESP32 only, was left out). So most
newer drivers do work with an older kb-core, a few do not, and today nobody is told which.

## Decision

1. **A kb-core release is a tested default, not a lock.** Its tag and pins never change. What is known about newer
   drivers can grow after the release.
2. **Handlers stay in kb-core.** Drivers stand alone and know nothing of kb-core. So the range belongs to the handler,
   not to `driver.yml`, and `kb_core_min` is no longer used for this (the field stays, for compatibility).
3. **Each handler declares a range**, in one file beside `drivers.lock.yml`, for example
   `se05x: ">=0.1.0-rc.2 <0.2.0"`. The lower end is the oldest version tested, the upper end the next breaking version:
   the next minor before 1.0, the next major after. Releases made before this record count as "the pin only", read from
   the lock file at their tag.
4. **A release candidate carries no promise.** Two candidates of one version may differ in any way (mcp9700 did), so
   being in range never makes a candidate more than untested.
5. **Four states** for a driver version with a given kb-core version:

   | State | Meaning | Resolver |
   | --- | --- | --- |
   | Shipped | It is that release's own pin | Accepted |
   | Verified since | In range, and a passing record exists | Accepted, with a note |
   | Untested | In range, no record | Accepted, with a new warning |
   | Refused | Out of range, or a failing record | Error, unless the image overrides it |

   The override names the driver, the exact version and a reason. It is copied into the lock, so a review sees it. A
   passing record does not widen a range; only a new kb-core release does.
6. **An unnamed version means the selected kb-core release's own pin**, never today's pin. This is a defect fix and can
   go first, by itself.
7. **Each new driver tag is tested with the handlers of the newest two kb-core releases** (candidates count until 0.1.0
   is final). The job takes the kb-core tag as it is, points `KB_DRIVER_<NAME>_DIR` at the new driver, and runs the
   binding test with GCC and Clang and a Cortex-M compile (an ESP-IDF build for ESP32-only drivers). The driver's own CI
   gate must have passed, as for a pin.
8. **One intake pull request** carries the rebuilt catalogue and the new records. A person merges it. Moving kb-core's
   own pin stays a separate decision.

### Where the records live

In kb-core on `main`, as `catalog/compat/<kb-core version>/<driver>.json`, copied into the catalogue the site and the
`kb` command read. No tag moves and no release file is replaced. A project pins what it used, because its lock records
the state and the record's SHA-256. A user of an old tag passes the newer catalogue with `--catalog`.

### Integrity

- A record names both tags and both commits, the workflow run, compilers, tests and results, pass or fail.
- Only the test workflow writes records. It signs them with GitHub build provenance, as release files are today, and CI
  on the intake pull request checks the signature, the schema and that each tag still names its commit.
- Records are append-only: CI refuses an edit or a deletion. A wrong record is withdrawn by a later one.
- The job that runs driver code has a read-only token. A separate job, which runs none of it, opens the pull request.

### Tokens

Drivers and kb-core are in different organisations, so a driver's own workflow token cannot start a kb-core workflow.
Pushing from drivers would put a secret in every driver repository. Instead **kb-core looks for new public tags on a
schedule** (daily, about a minute, stops when nothing is new) and by a manual start. This needs no new secret.

Opening the pull request needs write access and the setting that lets Actions create pull requests, which is off
today. A pull request opened with the workflow's own token also does not start CI by itself. The trial therefore ends
at a prepared branch or artifact that a person opens. Later, a GitHub App installed on kb-core only (contents and pull
requests: write) can open it. The owner creates the App and its key; no agent does.

### CI cost

Job minutes, measured on GitHub runs unless marked as an estimate. These are public repositories on standard runners,
so the cost is mostly queue time.

| Work | Minutes |
| --- | --- |
| Binding test of all drivers, one compiler (today's integration job) | 3 |
| One driver tag against two kb-core releases | 5 to 10 (estimate; the se05x test took 7 s per pair locally) |
| A catalogue pull request (#86) | 47 |
| A merge to `main` | 312 |

The tests are cheap; the merge is not. So all tags waiting at one time share one intake pull request. A lighter run on
`main` for changes to records only would save most of the rest, and is a separate CI change.

### What may be claimed

- **Shipped**: the release's evidence at level `high` ([ADR-0011](ADR-0011-assurance-level-high.md)) applies.
- **Verified since**: "this handler's tests passed with this driver version on the host, and it compiled for the
  target". Nothing about MISRA, coverage or mutation of the binding with that version, and nothing about hardware.
- Records are per driver. Several verified drivers are not a set tested together, and the site must say so.
- No safety class is claimed. A high-assurance product uses shipped versions, or repeats its own integration and
  hardware tests for each other version and justifies it in its own records.

### Trial on driver-se05x

Each phase stops for a review before the next.

1. **By hand.** Per-release pins (point 6), the se05x range, the record format, and records for se05x rc.1 and rc.2
   with kb-core rc.5 and rc.6. All four pairs already pass locally, but the public headers of the two candidates are
   the same, so this proves the path and not the detection. mcp9700 rc.3 with kb-core rc.5 is the failing case.
2. **Resolver and site.** The states, the warning, the refusal and the override, in both resolvers and their shared
   vectors. The site shows *shipped*, *verified since*, *untested* or *refused*.
3. **Automatic.** The scheduled look for tags, for se05x only, through its next real tag.
4. **All drivers**, if phase 3 gave no false pass and its cost was as estimated.

**Phase 1 as built** (`tools/compat/README.md`).
Differences from the plan above:

- se05x rc.1 has no record: the newest CI gate run on its commit failed, so point 7 does not allow the test. rc.3,
  released since, takes its place, and the range starts at rc.2.
- A record is `incomplete` when a check was not run. The hand-made ones are, because the machine had no Cortex-M compiler.
  Their `run` is `null`; neither an incomplete nor a hand-made record may give *verified since*.
- rc.5 and rc.6 were released before the ranges, so by point 3 they support their pin only. Their records cannot change a
  state; the first release that can have a *verified since* driver is the next one.

**Phase 2 as built** ([Driver compatibility](../design/assembler.md#driver-compatibility)). The ADR left open:

- **A driver without a range**, in a release that has the ranges file (all but se05x today), resolves as before. It has a
  fifth state, *no range declared*, in the lock (`undeclared`) and on the site, and does not count as tested.
- **rc.6 and older support their pins only, for every driver.** Any other version is refused, unless the image
  overrides it.
- A failing record refuses a version even when it was made by hand; only a pass needs a workflow run.
- An override does not name the kb-core version, so it also holds after a kb-core upgrade, with its warning.

**Phase 3 as built** (`.github/workflows/daily-driver-compat.yml`, `tools/compat/README.md`), for se05x:

- **No intake branch.** Pushing one needs `contents: write`, which is not approved. The run ends at an artifact with the
  signed records, kept for 90 days; one command of a person checks and adds them. `id-token: write` and
  `attestations: write` are in one job, which runs no driver code.
- **What is tested**: driver tags newer than the release's own pin, without a record of a workflow run. A hand-made record
  does not count, so the first run tests se05x rc.3 with rc.5 and rc.6. A tag whose CI gate did not pass is left out.
- **No test twice**: while the artifact of the same pairs waits for its intake, the daily run stops after the look.
  If one of several tests could not be made, that run is red and the test is tried again after the intake.
- **Cost**, measured in a trial run on the branch: 6 seconds for the look, about a minute for each pair.
- **What is signed** is a file with the one record and both names, rebuilt from the record when CI checks it. The signing
  job accepts only the tags and commits that this run looked for.
- **What the signature does not prove**: that driver code did not falsify its own result, since it runs in the job that
  writes it. That job also runs on `main`, so hostile driver code could try to write the Actions cache of `main`. Both rest
  on the trust in the driver repositories that the pins already need.

## Consequences

- A driver fix can reach users of an existing kb-core release, with evidence and without a new release.
- Selections that resolve today may be refused. Existing locks stay valid; the change shows at the next resolve.
- Each handler gains a range to maintain, and maintainers gain an intake pull request to review.
- A pass is only as good as the binding's tests. A behaviour change they do not exercise still passes.

## Alternatives considered

| Option | Why not |
| --- | --- |
| kb-core works only with its pins | Simplest to assure, but every driver fix waits for a kb-core release |
| Any version, with a better warning | mcp9700 shows that a default selection can already be broken |
| Handlers in the driver repositories | Drivers would depend on kb-core and no longer stand alone |
| `kb_core_min` in each driver | The driver would have to know kb-core, and a minimum cannot say "too new" |
| Records as files added to an old release | Changes a published release after its checksums were signed |
| A separate repository for records | Cheaper merges, but another place to protect; reconsider if intake is too slow |
| Test every driver with every kb-core release | Grows without limit; the newest two cover supported use |
