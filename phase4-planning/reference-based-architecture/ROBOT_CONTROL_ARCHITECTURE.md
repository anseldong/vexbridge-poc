# VEXBridge Phase 4 — Reference-Based Robot Control Architecture

**Document ID:** `VEXBRIDGE-P4-REF-ARCH-001`  
**Status:** Design Specification Only (Planning Only — Not Authorized for Implementation or Physical Testing)  
**Software Foundation (Preserved Immutable):** VEXBridge `v0.3.1` (`release/vexbridge-0.3.1/`, Slot 7 `brain_protocol.py`)  
**Hardware & Behavior Reference (Not a Runtime Dependency):** Original Robot `main.py` (`222` lines, IQ2 MicroPython) & `PHASE4_ROBOT_HARDWARE_INVENTORY.md`  
**Date:** 2026-12-24  

---

## Provenance Legend

Every technical statement in this package is categorized explicitly:
- **`[VEXBRIDGE TESTED]`** — Demonstrated by VEXBridge Phases 1–3F hardware bench runs or `v0.3.1` automated tests (`57/57 PASS`).
- **`[VEX DOCS]`** — Verified in official VEX IQ Gen 2 documentation or SDK `IQ2_1_0_0_21/vexiq2/stubs/vex.py`.
- **`[ENGINEERING PROPOSAL]`** — Proposed software design or proportionate safeguard for the new control program.
- **`[PHYSICAL UNVERIFIED]`** — Physical hardware property or VEXos runtime behavior that cannot be proven from code/docs alone and requires physical inspection or supervised testing.

---

## 1. Architectural Direction & Core Principle

This document specifies a **new standalone VEX IQ Gen 2 robot control program** built on **VEXBridge `v0.3.1`** as its software foundation, using the original robot `main.py` strictly as a **hardware port and behavior reference** — NOT as a codebase to merge into or depend on at runtime.

### Guiding Principles
1. **Preserve What Already Works:** Reuse `v0.3.1`'s proven Stadia HID mapping, host safety state machine, and established 4-command ASCII User Port wire protocol (`D`, `S`, `A`, `P`) without protocol churn.
2. **One Authority Per Motor:** Every physical Smart Motor has **exactly one** software writer inside a single-threaded Brain control loop. No background thread, event callback, or secondary VEX IQ wireless controller may concurrently command the same motor.
3. **Proportionate Engineering:** Retain safeguards that defeat real failure modes (controller unplug, host crash, USB disconnect, Brain reset, malformed/stale frames, E-stop/re-arm, wrong motor port/config, dual-thread races). Simplify or defer heavy ceremony that is unnecessary for a safe first working drivetrain (**Stage A**).
4. **Staged Growth:**
   - **Stage A (Drivetrain Foundation — Smallest Viable First Implementation):** Stadia → VEXBridge (`D`/`S`/`A`/`P`) → `PORT8` (left) & `PORT5` (right) drivetrain ONLY; `PORT1`, `PORT6`, `PORT9`, `PORT10` mechanically safed and unactuated.
   - **Stage B (Mechanism Architecture):** Clean-room, single-threaded integration design for conveyor (`PORT9`), L4 lift (`PORT10`), and catapult (`PORT1`/`PORT6`) once Stage A is proven.
   - **Stage C (Full Control Program):** Unified 6-motor control program with full regression and supervised integration verification.

---

## 2. Five-Layer Conceptual Architecture & Data Flow

```mermaid
flowchart LR
    subgraph L1["Layer 1: Host Controller Layer (macOS — Reused from v0.3.1)"]
        STADIA["Wired Google Stadia Controller rev. A<br/>(GUID 030068ba..., L-Stick Y + R-Stick X)"]
        MAP["stadia_input_mapper.py<br/>(Unchanged: deadband 0.08, Y-invert,<br/>split-arcade L=fwd+turn, R=fwd-turn)"]
        SAFE["stadia_safety.py<br/>(Startup SAFE_STOP, B/Stadia E-stop,<br/>disconnect stop, centered Menu re-arm)"]
    end

    subgraph L2["Layer 2: Communication Layer (Established v0.3.1 Wire Protocol)"]
        BRIDGE["Host Session Loop (30.0 Hz default)<br/>(300 ms ACK_TIMEOUT, SIGHUP/SIGTSTP,<br/>unexpected ERR NOT_ARMED -> SAFE_STOP)"]
        SER["Serial Transport (vexbridge_client.py)<br/>(ioreg VID/PID IQ2 User Port, IXON=0,<br/>bounded <=50 ms TX, '\\nS\\n' E-stop flush)"]
        USB["USB-C CDC-ACM User Port<br/>115200 8N1 · 64 B RX FIFO<br/>Unchanged protocol: D, S, A, P"]
    end

    subgraph L3["Layer 3: Brain Control Layer (NEW Standalone Brain Program)"]
        RX["rx_loop Thread (I/O Producer ONLY)<br/>Bounded readline(65) -> 8-slot SPSC ring.<br/>NEVER touches state, motors, or stdout."]
        MAIN["main() Single-Threaded Supervisor (Sole Owner)<br/>1. Fault checks (rx_fault, ring drop, installed())<br/>2. Wrap-safe 250 ms Watchdog<br/>3. Drain ring (immediate stop on 'S', FIFO up to 'S')<br/>4. Proportional scale + lightweight dt_ms slew<br/>5. Single-threaded stdout (OK/STAT/ERR/EVT)<br/>6. 5 Hz compact LCD"]
    end

    subgraph L4["Layer 4: Drivetrain Layer (Stage A Active)"]
        DRV["DrivetrainInterface<br/>Left: PORT8 (ref reversed=True)<br/>Right: PORT5 (ref reversed=False)<br/>Per-side zero stop(BRAKE), explicit PERCENT,<br/>torque cap applied on boot & every A <seq>"]
    end

    subgraph L5["Layer 5: Mechanism Layer (Deferred to Stage B/C)"]
        MECH["Stage A: UNREFERENCED & MECHANICALLY SAFED<br/>PORT9 Conveyor · PORT10 L4 Lift · PORT1/PORT6 Catapult<br/>(Stage B/C: single-threaded non-blocking handlers in main())"]
    end

    STADIA --> MAP --> SAFE --> BRIDGE --> SER --> USB --> RX
    RX -->|SPSC Ring| MAIN --> DRV
    MAIN -.->|Stage B/C Only| MECH
    MAIN -.->|OK / STAT / ERR / EVT| USB
```

---

## 3. Host vs. Brain Responsibility Partition

| Responsibility | Owner | Rationale & Provenance |
|---|---|---|
| Stadia USB HID polling, GUID lock (`030068ba...`), `0.08` deadband, split-arcade mixing (`L=fwd+turn`, `R=fwd-turn`) | **macOS Host** (`stadia_input_mapper.py`) | Already implemented and verified in `v0.3.1` `[VEXBRIDGE TESTED]`. |
| Operator E-stop (`B`, `Stadia`, keyboard `Space`/`s`/`e`/`Esc`), controller disconnect handling, centered rising-edge `Menu` re-arm | **macOS Host** (`stadia_safety.py`) | Already verified across `57/57` host tests in `v0.3.1` `[VEXBRIDGE TESTED]`. |
| `30.0 Hz` drive pacing (below `~44 Hz` IQ2 FIFO ceiling), non-blocking serial TX (`<= 50 ms`), `"\nS\n"` E-stop recovery framing, `300 ms` `ACK_TIMEOUT`, `SIGINT`/`SIGTERM`/`SIGHUP`/`SIGTSTP` shutdown | **macOS Host** (`vexbridge_client.py`, `stadia_vexbridge.py`) | Prevents host hangs, port mis-selection on multi-CDC Macs, and blind streaming if Brain goes silent `[ENGINEERING PROPOSAL]` grounded in `[VEXBRIDGE TESTED]` limits. |
| Independent `250 ms` wrap-safe watchdog, command parsing, monotonic sequence enforcement, boot disarm (`SAFE_STOP("BOOT")`) | **IQ2 Brain** (`main()`) | Must remain independent of macOS so `SIGKILL`, USB unplug, or laptop freeze halts the robot `[VEXBRIDGE TESTED]` + `[ENGINEERING PROPOSAL]`. |
| **ALL motor actuation & hardware conditioning:** `PORT8`/`PORT5` `Motor` objects, torque cap (`set_max_torque`), proportional speed scaling (`scale_speed_pct`), lightweight slew, per-side zero `stop(BRAKE)`, `Motor.installed()` check, top-level `try/finally: stop_all(COAST)` | **IQ2 Brain** (`main()` via `DrivetrainInterface`) | Keeps motor safety limits enforced on the Brain regardless of host bugs; single-threaded ownership eliminates dual-writer races `[ENGINEERING PROPOSAL]`. |
| **Independent physical stopping** | **Human Operator + Hardware** (Brain `X` button, battery eject, elevation blocks / containment arena) | Software E-stop alone never guarantees physical stopping `[VEX DOCS]` / `[PHYSICAL UNVERIFIED]`. |

---

## 4. Motor Ownership & Port Allocation Policy

Based on `PHASE4_ROBOT_HARDWARE_INVENTORY.md` (derived from reference `main.py:L20–L32`), the robot has **6 physical motors**. Ownership is partitioned with **zero dual-writer paths**:

| Port(s) | Physical Subsystem (Ref `main.py`) | Stage A Authority | Stage B/C Authority | Competing Writers Allowed? |
|---|---|---|---|---|
| **`PORT8`** | Left Drivetrain (`L20`, `reversed=True` ref) | `DrivetrainInterface` (inside Brain `main()` ONLY) | Same (`DrivetrainInterface` in `main()`) | **NO** (`main.py` does not run; VEX IQ Controller OFF) |
| **`PORT5`** | Right Drivetrain (`L21`, `reversed=False` ref) | `DrivetrainInterface` (inside Brain `main()` ONLY) | Same (`DrivetrainInterface` in `main()`) | **NO** |
| **`PORT1`, `PORT6`** | **Catapult** (`L27–L29`, `MotorGroup`, stored energy!) | **NONE (Forbidden in Stage A code; mechanically de-tensioned; recommended unplugged during bench/early floor)** | `CatapultController` (single-threaded non-blocking FSM inside `main()`, gated by `SAFE_STOP`) | **NO** |
| **`PORT9`** | Conveyor Belt (`L24`, `reversed=True` ref) | **NONE (Unreferenced in Stage A code; clear of obstructions)** | `ConveyorController` (inside `main()`, gated by `SAFE_STOP`) | **NO** |
| **`PORT10`** | L4 Lift (`L32`, `reversed=False` ref) | **NONE (Unreferenced in Stage A code; lowered to mechanical bottom rest stop)** | `LiftController` (inside `main()`, gated by `SAFE_STOP`) | **NO** |
| **`PORT2, 3, 4, 7, 11, 12`** | Unused in reference `main.py` | **Unreferenced** (physical status `[PHYSICAL UNVERIFIED]`) | Unreferenced unless explicitly added after physical inspection | **NO** |

> [!IMPORTANT]
> **Critical Safety Rule:** `PORT1` and `PORT6` are **CATAPULT** motors, NOT drivetrain motors. Stage A code MUST NEVER reference `PORT1`, `PORT6`, `PORT9`, `PORT10`, or `Controller()` — enforced by a static AST test in Stage 0!

---

## 5. Lifecycle & Safety Behavior (Startup, Shutdown, Disconnect, Reset, E-Stop, Re-Arm)

All behaviors reuse the **established `v0.3.1` 4-command ASCII protocol (`D`, `S`, `A`, `P`)** without adding wire commands in Stage A:

| Lifecycle Event | Host Behavior | Brain Behavior | Safety Guarantee |
|---|---|---|---|
| **Startup (Boot)** | Boots `SAFE_STOP("INIT_DISARMED")`; connects to IQ2 User Port (`ioreg` VID `0x2888`/PID `0x0200` higher callout node); sends `"\n"` flush + `P\n` (`STAT`) to sync `seq` `[VEXBRIDGE TESTED]` + `[ENGINEERING PROPOSAL]`. | Boots strictly into `STATE_SAFE_STOP("BOOT")` (unlike `brain_protocol.py`, which booted `READY`), applies `DrivetrainInterface.configure_all()` + `stop_all(COAST)` on `PORT8`/`PORT5`, sets `last_valid_seq = 0`. Rejects any `D` with `ERR NOT_ARMED`. | Zero motor motion at startup from either end `[ENGINEERING PROPOSAL]`. |
| **Deliberate Re-Arm** | Requires `SAFE_STOP`, no E-stop active, authorized Stadia connected, all 4 sticks `<= 0.08`, fresh rising edge on `Menu` → sends `P\n` (if resync needed) + `A <seq>\n` `[VEXBRIDGE TESTED]`. | Validates `seq > last_valid_seq` and `PORT8`/`PORT5` `installed() == True` (plus optional battery sanity check); calls `configure_all()` (re-applying torque cap & `BRAKE` mode after any cable replug); sets `STATE_READY (0, 0)`; replies `OK A <seq> READY ...`. If motor missing, stays `SAFE_STOP` and replies `ERR NOT_ARMED` / `ERR HW_FAULT`. | Cannot re-arm with deflected sticks, held `Menu`, or missing drive motor `[ENGINEERING PROPOSAL]`. |
| **Active Driving** | Streams `D <L> <R> <seq>\n` at **`30.0 Hz` default** (`<= 40.0 Hz` gated ceiling); monitors `300 ms` `ACK_TIMEOUT` initialized on `READY -> ACTIVE` `[ENGINEERING PROPOSAL]`. | `rx_loop` enqueues lines into 8-slot SPSC ring. `main()` validates `seq`, scales proportionally (`scale_speed_pct`), steps lightweight `dt_ms` slew, calls `apply_drive(out_l, out_r)` (per-side zero → `stop(BRAKE)`), refreshes `last_valid_drive_ms`, replies `OK D ...`. | Single-writer deterministic control; proportional turning preserved at low speed caps `[ENGINEERING PROPOSAL]`. |
| **E-Stop (`B`, `Stadia`, `Space`)** | Priority 1 immediately clears pending drives, latches `SAFE_STOP`, transmits `"\nS\n"` (`<= 50 ms` non-blocking write) `[VEXBRIDGE TESTED]` + `[ENGINEERING PROPOSAL]`. | Seeing `"S"` anywhere in drained ring batch IMMEDIATELY calls `stop_all(BRAKE)` & resets slew `(0, 0)` BEFORE parsing; processes FIFO up to `"S"`; rejects any post-`"S"` `D` (`ERR NOT_ARMED`) or `A` (`ERR ESTOP_PREEMPT`); latches `SAFE_STOP("ESTOP")`; replies `OK S`. | Immediate braking even after a partial write or same-batch `[A, S]` / `[D, S]` `[ENGINEERING PROPOSAL]`. |
| **Controller Disconnect** | `JOYDEVICEREMOVED` / HID error immediately zeros snapshot, resets `TriggerInitGuard`, sends `"\nS\n"`, latches `SAFE_STOP`; replug stays `SAFE_STOP` `[VEXBRIDGE TESTED]`. | Receives `"S"` → `stop_all(BRAKE)` + `SAFE_STOP("ESTOP")`. | Zero stuck throttle on controller unplug `[VEXBRIDGE TESTED]`. |
| **Host Crash / `SIGKILL` / USB Unplug** | `SIGINT`/`SIGTERM`/`SIGHUP`/`SIGTSTP` run clean `shutdown()` (`1` `"\nS\n"`). On `SIGKILL` or USB unplug, host goes silent `[VEXBRIDGE TESTED]` + `[ENGINEERING PROPOSAL]`. | Independent wrap-safe `250 ms` watchdog in `main()` calls `stop_all(BRAKE)` BEFORE writing `EVT WATCHDOG_STOP ...`, latches `SAFE_STOP("WATCHDOG")` (`250–275 ms` bound). | Independent Brain halt without relying on macOS `[VEXBRIDGE TESTED]` (placeholder) / `[PHYSICAL UNVERIFIED]` (motors). |
| **Brain Reset / Brownout** | Next `D` receives `ERR NOT_ARMED` (or `300 ms` `ACK_TIMEOUT` fires if silent) → host immediately latches `SAFE_STOP("BRAIN_NOT_ARMED" / "ACK_TIMEOUT")`, sends fire-and-forget `"\nS\n"`, halts `D` stream; next Menu re-arm runs `P\n` to resync `seq` before `A <seq>` `[ENGINEERING PROPOSAL]`. | Reboots strictly into `STATE_SAFE_STOP("BOOT")` with `stop_all(COAST)` and `last_valid_seq = 0`; rejects any in-flight `D` with `ERR NOT_ARMED`. | Zero unintended restart after Brain reset — **achieved with ZERO wire-protocol changes!** `[ENGINEERING PROPOSAL]`. |
| **Motor Unplug / Software Exception** | Next `D` receives `ERR NOT_ARMED` → host latches `SAFE_STOP`; operator sees exact `reason` (e.g., `MOTOR_FAULT`) via `P\n` (`STAT`) `[ENGINEERING PROPOSAL]`. | `main()` polls `PORT8`/`PORT5` `.installed()`; if `False`, immediately calls `stop_all(COAST)` and latches `SAFE_STOP("MOTOR_FAULT")`. `rx_loop` exception sets `rx_fault_flag` → `main()` `stop_all(COAST)`; `main()` `try/finally` calls `m.stop(COAST)` per motor. | Single-motor loss halts remaining drive wheel cleanly `[ENGINEERING PROPOSAL]` / `[PHYSICAL UNVERIFIED]` (VEXos unplug latency). |

---

## 6. Proportionate Engineering Audit: What Stage A Keeps vs. Simplifies From `Rev 2.1`

To keep Stage A clean, maintainable, and proportionate to a VEX IQ robot (not over-engineered like industrial machinery):

| Mechanism | Disposition in Stage A | Failure Mode Addressed | Verification Method |
|---|---|---|---|
| **Single-threaded `main()` + 8-slot SPSC ring + same-batch `"S"` rule** (`C-1`, `C3-01`) | **KEPT** (~30 LOC) | `_thread.allocate_lock()` deadlocks IQ2 `[VEXBRIDGE TESTED]`; dual-thread motor/`stdout` races & `[A, S]` reordering. | Mocked Brain unit tests + Stage 2 Brain-only concurrent `stdin`/`stdout` check. |
| **`30.0 Hz` default rate** (`C-2`) | **KEPT** (1 constant) | `40 Hz` sits `~3.5 ms` below `~44 Hz` IQ2 FIFO ceiling `[VEXBRIDGE TESTED]`; motors add CPU cost. | Brain-only & elevated 60 s endurance (`0` drops/errors). |
| **Non-blocking host TX (`IXON=0`, no `tcdrain()`, `<= 50 ms`) + `"\nS\n"` + `ioreg` port binding** (`C-3`, `C3-02`, `C3-10`) | **KEPT** (~35 LOC in `vexbridge_client.py`) | Stalled serial blocking E-stop, partial write swallowing `"S\n"`, unrelated USB CDC device picked by `ports[-1]`. | Host unit tests + Brain-only live serial test. |
| **`PORT8`/`PORT5` `DrivetrainInterface`: boot `SAFE_STOP`, `configure_all()` on boot & `A`, proportional scaling, per-side zero `stop(BRAKE)`, `installed()`, `try/finally: COAST`** | **KEPT** (~70 LOC) | Startup motion, replug torque-cap loss, steering distortion under speed cap, `spin(0)` buzz/creep, single-motor disconnect spin, uncaught crash. | Mocked Brain tests + single-motor & elevated chassis tests. |
| **Wrap-safe `250 ms` watchdog + `300 ms` `ACK_TIMEOUT` + `SIGHUP`/`SIGTSTP`** (`C-7`, `C-9`, `C-10`) | **KEPT** (~25 LOC) | Negative timer delta (`proc_us=-272` `[VEXBRIDGE TESTED]`), silent Brain blind driving, `Ctrl-Z` suspension. | Host & mocked Brain unit tests + live Brain silence test. |
| **New wire commands `C\n` (`CFG`), `M\n` (`MSTAT`), `EVT READY`, `EVT MOTOR_FAULT`, 32-bit `boot_id`** (`C-5`, `C3-04`) | **SIMPLIFIED / DEFERRED out of Stage A** | Reboot & fault safety are already achieved in Stage A using existing `v0.3.1` `SAFE_STOP("BOOT")` + `ERR NOT_ARMED` + `STAT.reason` + `300 ms` `ACK_TIMEOUT` — keeping the established `v0.3.1` wire protocol 100% untouched! | Verified in mocked Brain & live Brain reset tests; additive queries remain an optional Stage B/C enhancement if needed. |
| **Multi-tier debounced battery (`6600/6500/6000 mV`) & thermal hysteresis (`55/50 °C`)** (`C-6`, `C3-09`) | **SIMPLIFIED in Stage A** | VEX IQ Smart Motors already have internal MSP430 thermal/overcurrent protection `[VEX DOCS]`, and `6600/6000 mV` are uncalibrated `[PHYSICAL UNVERIFIED]`. Stage A logs `battery.voltage(MV)` & checks simple battery-present/sanity in Brain-only bench tests (deferring hard runtime cutoff tuning until empirical battery readings are measured). | Brain-only `battery.voltage(MV)` USB-only vs. battery measurement (`PHY` check). |
| **Asymmetric `dt_ms` slew limiter** (`C3-08`) | **KEPT LIGHTWEIGHT** (~15 LOC; configurable `0` = off or `200%/s` accel / `800%/s` decel) | Prevents sudden jerk/tip-over on high-CoG 6-motor chassis while allowing fast reversal decel and `0`-tick E-stop bypass. | Mocked Brain unit test + elevated & floor braking check. |
| **`brain.play_sound()` & `brain.buttonCheck`** (`C-12`) | **EXCLUDED** | `buttonCheck` crashed Phase 2 `[VEXBRIDGE TESTED]`; `play_sound()` blocking behavior unverified `[PHYSICAL UNVERIFIED]`. | Static AST audit. |

---

## 7. Definition of the Smallest Viable First Implementation (Stage A MVP)

When human approval is granted in the future, the **smallest viable first implementation** consists of just **four small, clean changes** (with `release/vexbridge-0.3.1/`, Slot 7 `brain_protocol.py`, and original `main.py` untouched):

1. **New Brain File (Deployed to Dedicated Empty Slot — ~220–260 lines total):**
   - `SpscLineRing` (8 slots) + `rx_loop` (`readline(65)` producer only).
   - `DrivetrainInterface` bound ONLY to physically verified **`PORT8` (left)** and **`PORT5` (right)** (zero `PORT1/6/9/10`, zero `Controller()`, zero `buttonCheck`, zero `play_sound()`).
   - Single-threaded `BrainController` + `main()` (`10–15 ms` tick, boots `SAFE_STOP("BOOT")`, exact `v0.3.1` `D`/`S`/`A`/`P` ASCII responses, `250 ms` wrap-safe watchdog, same-batch `"S"` stop, proportional scaling, per-side zero `stop(BRAKE)`, `configure_all()` on boot & `A`, `installed()` check, `5 Hz` 2-row LCD, `try/finally: stop_all(COAST)`).
2. **Targeted Host Updates (In New `v0.4.0` Working Directory — Keeping `v0.3.1` Frozen):**
   - `stadia_input_mapper.py`: Reused **unchanged**.
   - `vexbridge_client.py`: `ioreg` VID/PID IQ2 port binding, `IXON=0/IXOFF=0`, remove `tcdrain()`, `<= 50 ms` `select()` TX cap, `"\nS\n"` E-stop recovery flush.
   - `stadia_vexbridge.py`: `30.0 Hz` default rate, `300 ms` `ACK_TIMEOUT`, unexpected `ERR NOT_ARMED` → immediate `SAFE_STOP` + `P\n` resync on next Menu re-arm, `SIGHUP`/`SIGTSTP` clean shutdown.
3. **Automated Stage 0 Verification Tests:**
   - Ported `57`-case safety regression suite + new unit tests for `SpscLineRing`, `BrainController`, `DrivetrainInterface` mocks, non-blocking TX/`"\nS\n"`, `300 ms` `ACK_TIMEOUT`, and static AST forbidden-port audit (`PORT1, 6, 9, 10`, `Controller`, `buttonCheck`, `play_sound`).
4. **Physical Safing Pre-Condition (Before Energizing Any Motor):**
   - Unpowered physical cable trace confirming `PORT8`/`PORT5`, catapult (`PORT1`/`PORT6`) mechanically de-tensioned (and ideally unplugged), L4 lift (`PORT10`) lowered to bottom stop, VEX IQ wireless controller OFF.

---

*End of Robot Control Architecture (`VEXBRIDGE-P4-REF-ARCH-001`). Design and documentation only; zero code written, zero existing files modified, and zero hardware accessed.*
