# compat

Tests a driver version with the handler of a kb-core that is already released, and checks the records of such tests
([ADR-0045](../../docs/adr/ADR-0045-driver-compatibility-after-release.md)). Today a person runs it, for
se05x. `kb resolve` and the configurator read the ranges and the records from the catalogue
([Driver compatibility](../../docs/design/assembler.md#driver-compatibility)): after a new record, rebuild the catalogue in
the same pull request (`tools/prepush/prepush.py --fix`).

```text
python3 tools/compat/compat.py test --kb-core v0.1.0-rc.6 --driver se05x --tag v0.1.0-rc.3           print the record
python3 tools/compat/compat.py test --kb-core v0.1.0-rc.6 --driver se05x --tag v0.1.0-rc.3 --write   also store it
python3 tools/compat/compat.py check                                                                 ranges and records
python3 tools/compat/compat.py check --base origin/main                                              also append-only, tags
```

`test` needs git, `gh` signed in, CMake, Ninja, GCC, Clang, and `arm-none-eabi-g++` for the Cortex-M compile. It builds and
runs the code of the driver tag on your machine.

| File | What | Edited by |
| --- | --- | --- |
| `components/drivers/handler-ranges.yml` | The driver versions each handler supports | A person |
| `catalog/compat/<kb-core version>/<driver>.json` | The records, oldest first (`catalog/schemas/compat-record.schema.json`) | `test --write` only |

## Rules

- **The last record of a driver version counts.** A wrong record is never edited: run the test again, and the new record
  replaces it.
- **Result**: `fail` when a check failed, `incomplete` when none failed but one was not run, else `pass`. Only `pass` may
  ever mean *verified since*.
- **`run` is `null` for a record made by hand.** Nothing signs such a record, so a pass is not evidence and the
  version stays *untested*. A fail still refuses the version.
- **No record** is made when the driver's own CI gate did not pass on the commit, or when CMake cannot configure the
  build: that is usually the machine and not the driver. The command then exits with 2, and a person looks.
- **The Cortex-M check** compiles the binding header for a Cortex-M4. It does not link or run anything.
- A range ends before the next breaking version and its candidates: `<0.2.0` leaves out 0.2.0-rc.1.

On a Mac whose GCC is older than the system, set `MACOSX_DEPLOYMENT_TARGET` (for example to 15.0) if GCC cannot link.

`tests/run.py` runs the tests (no network).
