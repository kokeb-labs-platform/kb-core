# ADR-0044: BSP early init may use drivers through the port before the scheduler

Status: Accepted (owner decision, 2026-12-19; number provisional). Amends [ADR-0035](ADR-0035-bsp-contract.md)
point 1 (`overlay/`, "early init") and states the run-time rule of [ADR-0037](ADR-0037-product-hal-runtime.md) for the
time before the scheduler.

## Context

Some board checks must run before any RTOS and before the clocks, memories or carriers are touched: on a module
whose power management IC is OTP-programmed, the boot must read the IC's identity and rails, apply a few allowed
writes and, on a mismatch, hold downstream parts in reset. ADR-0035 puts that "early init" in the BSP's `overlay/`.
The first BSP to do it carried its own register code for the chip, beside a driver repository that implements the
same chip, with its own refusals and read-backs, for the product HAL to use at run time. Two implementations of one
chip drift.

The product documents say the HAL's board folder is the only place that creates port objects. That holds once the
scheduler runs. Before it, there is no HAL yet: the early step has to make its own bus object or keep its own
register code.

## Decision

1. A BSP's early init that talks to a chip for which a kb driver exists uses that driver, through kb-core's binding
   for the chip and the MCU port's bus object, not its own register code.
2. The bus object is made in a before-the-scheduler mode of the port (no kb::rtos object, no lock, waits bounded by
   the port's poll cap and the cycle counter; delays below 1 ms spin). The objects live from the start of the step to
   its end; the step releases the peripheral (de-initialised, pins back to reset) before the scheduler starts, so at
   any time one owner holds the bus.
3. At run time the bus belongs to the domain ADR-0037 gives it, and the HAL's board binding makes its own bus object
   and handlers. The HAL's board folder stays the only place that creates port objects after the scheduler starts.
4. The board's values stay board data in the BSP (expected registers, allowed writes, limits) and reach the driver
   through its `Config` and `Limits`; the driver keeps the chip logic. A board table of allowed writes maps each
   entry to one typed driver call, checked at compile time; the driver needs no raw write for it.
5. Interrupt vectors the early step needs keep one owner (KB-BSP-006): the BSP defines them weakly and calls the
   port's handler; an image that builds the port's vectors replaces them.
6. Built alone, a BSP takes kb-core, the port and the driver at pinned versions; in a product build it uses the
   targets the product already added (one kb-core, one port, one driver per image, ADR-0014). The port builds
   against the BSP's HAL (one HAL per image) and leaves out boundary files of HAL modules the BSP does not enable.

## Consequences

- One implementation per chip; the early step gains the driver's identity check, read-backs and refusals.
- A BSP gains a build dependency on kb-core, the port and the drivers it uses, for the core that runs the step only.
- The early step's timing grows by the driver's start-up reads (two identity reads, the charger as found, a few
  register reads at the bus rate); a bench measurement belongs with each BSP.
- Pins follow ADR-0012 (release or rc tags); until a part has a tag, a BSP may pin a full commit SHA and says so.

## Alternatives considered

- **Keep BSP register code for early init.** Rejected: two implementations of one chip, and the early one has none
  of the driver's checks.
- **Move the check into the HAL, after the scheduler.** Rejected: the clocks, memories and carrier must not be
  touched before the rails are known good, and a fault must hold parts in reset from the first instruction on.
- **A port-free driver binding for early boot (bit-banged or HAL-direct).** Rejected: a second bus implementation
  to test, where the port already has one.
