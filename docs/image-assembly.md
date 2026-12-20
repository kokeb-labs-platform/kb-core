# From a selection to a firmware image

This page is the one walk-through of how a product goes from a configurator selection to a built image. Other
repositories (BSPs, product HALs, applications) link here instead of repeating it. The rules behind each step are
in the [resolver specification](design/assembler.md) and [Image, lock and SBOM](design/image-lock.md).

## The layers and who pins what

| Layer | Repository | What it holds | How it is pinned |
| --- | --- | --- | --- |
| kb-core | `kb-core` | contracts (`kb::iface`), handlers and bindings, runtime, the resolver, the configurator | a submodule of the product HAL at a tag |
| MCU port | `port-<family>` | the `kb::iface` implementations over the vendor SDK | the image's `mcu.port.version` |
| Drivers | `driver-<chip>` | one chip each, platform-free | kb-core's `drivers.lock.yml` (schema 2) or the image (schema 1) |
| BSP | `bsp-<board>` | generated vendor code, the board's early boot, linker scripts | the image's `board` (schema 2) |
| Product HAL | `hal-<product>` | the product's interfaces, managers and one binding per board | holds `firmware/boards/<board>/kb-image.yml` |
| Application | `app-<product>` | the application, per variant | the HAL as a submodule |

Each pin is a `vX.Y.Z` or `vX.Y.Z-rc.N` tag and its full commit, never a branch (ADR-0002, ADR-0012).

## Step 1: choose in the configurator or write kb-image.yml

Pick the MCU family, target and board, the RTOS and the drivers in the [configurator](configurator.md), or write
the same selection by hand. The board picks the target; it is not part of the image file. For the VELA-MICRO-H7
module (STM32H747XI), the supervisor core's I2C1 parts:

```yaml
# kb-image.yml (schema 1)
schema: 1
image: vela-micro-h7-cm7
kb_core:
  version: 0.1.0-rc.4
mcu:
  family: stm32
  target: stm32h7
  port:
    version: 0.1.0-rc.2
rtos: freertos
drivers:
  - name: pf1550
    version: 0.1.0-rc.3
  - name: se05x
    version: 0.1.0-rc.2
buses:
  i2c1:
    model: guarded
    kind: i2c
    devices: [pf1550, se05x]
```

## Step 2: resolve

```bash
kb resolve --catalog configurator/data/catalog.json -o out kb-image.yml
```

The configurator's Downloads produce the same bytes. The resolver checks the selection and writes:

- `kb-image.lock.yml`: every component with tag and commit;
- `CMakePresets.json` and `kb_image.cmake`: `KB_MCU`, `KB_RTOS`, `KB_PARTS`, and `KB_ENABLE_<CHIP>` with
  `KB_DRIVER_<CHIP>_DIR`;
- `kb-fetch.sh`: adds each component as a submodule under `external/` at its tag and checks its commit.

The example resolves with one warning per release candidate (KB-RES-W01).

## Step 3: put it in the product (schema 2)

A product HAL uses schema 2 ([Image, lock and SBOM](design/image-lock.md)):

- kb-core is the submodule `firmware/kb-core`.
- The BSP is at `firmware/bsp/<bsp>` and the ports at `firmware/ports/port-<name>`.
- The drivers are the ones kb-core's own `drivers.lock.yml` pins, as nested submodules. A product does not override
  a driver version: a new driver version is a kb-core release.
- Each board has `firmware/boards/<board>/kb-image.yml`, and `kb resolve --layout firmware` writes its lock and
  `kb_image.cmake` next to it. `kb fetch` initialises the pinned submodules. `kb verify` checks in CI that a fresh
  resolve gives the same bytes and that the gitlinks match.

The BSP builds alone too, for its own gate: it takes kb-core, the port and its early-boot drivers from its own
submodules at the same tags. In a product build the HAL's targets come first, so the image links one kb-core, one
port and one driver of each part.

## Step 4: build and check

The product's presets build each core. Every repository runs its own gate: the drivers' host tests, the port's,
kb-core's resolver vectors, the BSP's contract and cross builds, the HAL's host tests and coverage. The lock's
SBOM (`kb sbom`) and the configurator's supply-chain panel come from the same lock.
