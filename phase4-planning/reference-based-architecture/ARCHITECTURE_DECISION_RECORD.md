# VEXBridge Phase 4 — Architecture Decision Record (ADR)

**Document ID:** `VEXBRIDGE-P4-REF-ADR-001`  
**Status:** Design Decisions & Trade-Off Analysis (Planning Only — Awaiting Human Review & Sign-Off)  
**Date:** 2026-12-24  

---

## ADR-01: Standalone New Brain Program (Separate Slot) vs. Modifying Original `main.py` vs. Full 6-Motor Day-1 Rewrite

- **Context:** We have a working 6-motor competition robot program (`main.py`) using VEX IQ wireless `Controller()`, 4 threads, and 5 event callbacks, plus a frozen VEXBridge `v0.3.1` host/protocol foundation.
- **Options Considered:**
  1. **Option 1 (Recommended — Reference-Based Standalone Brain Program in Dedicated Empty Slot):** Build a clean new Brain program on VEXBridge's architecture using `main.py` purely as a hardware/behavior reference. Stage A drives ONLY `PORT8`/`PORT5`; original `main.py` stays intact in its own Brain slot; Slot 7 `brain_protocol.py` stays intact.
  2. **Option 2 (Rejected — Splice VEXBridge Into `main.py`):** Replace `drive()` inside `main.py` while leaving `conveyor_thread`, `lift_thread`, `screen_thread`, `Controller()`, and catapult callbacks active.
  3. **Option 3 (Deferred — Implement All 6 Motors on Day 1):** Build a brand-new 6-motor Brain+Host program (drivetrain + conveyor + lift + catapult) before testing `PORT8`/`PORT5` alone.
- **Decision:** **Option 1** (staged A → B → C).
- **Trade-Offs:**
  - *Gained:* Zero dual-writer motor conflicts, zero risk of breaking working competition `main.py`, zero exposure to `main.py`'s pre-existing runtime bugs (`l4_lift()` zero-yield loop at `L137–L142`, `50 Hz` `clear_screen()` at `L168–L202`, `print()` stdout corruption at `L117, L160, L164`, `brain.buttonCheck` crash risk at `L222`), and safe isolation of the stored-energy catapult (`PORT1`/`PORT6`) during initial drivetrain bring-up.
  - *Cost:* Stage A does not operate the conveyor, lift, or catapult via Stadia; full robot parity requires Stage B/C follow-on work (though the user can switch back to the original `main.py` Brain slot anytime in seconds).

---

## ADR-02: Preserve Established `v0.3.1` 4-Command Wire Protocol (`D`, `S`, `A`, `P`) Unchanged in Stage A vs. Expanding to `1.1-motor` (`C`/`M`/`EVT`) Upfront

- **Context:** Phase 4 `Rev 2.1` proposed adding `C\n` (`CFG`), `M\n` (`MSTAT`), `EVT READY`, `EVT MOTOR_FAULT`, and a 32-bit `boot_id`. Meanwhile, `v0.3.1` already implements `D`, `S`, `A`, `P` → `OK D/S/A`, `STAT` (14 tokens including `state` and `reason`), `ERR`, and `EVT WATCHDOG_STOP` — and this assignment explicitly directs reusing the established protocol without casual changes.
- **Options Considered:**
  1. **Option 1 (Recommended for Stage A — Zero Wire Protocol Change):** Keep the exact `v0.3.1` 4-command ASCII protocol untouched in Stage A. Handle Brain reboot via `SAFE_STOP("BOOT")` → immediate `ERR NOT_ARMED` on next `D` (plus `300 ms` `ACK_TIMEOUT`), and inspect fault cause (`BOOT`, `MOTOR_FAULT`, `WATCHDOG`, `ESTOP`, `RX_OVERFLOW`) via existing `P\n` → `STAT.reason`!
  2. **Option 2 (Deferred — Full `Rev 2.1` Protocol Extension `C`/`M`/`EVT READY`/`EVT MOTOR_FAULT`):** Add 4 new message types and `_cfg_verified` handshake before running a single motor.
- **Decision:** **Option 1** for Stage A (re-evaluating additive commands ONLY in Stage B when mechanisms actually need new actions).
- **Trade-Offs:**
  - *Gained:* Zero protocol churn; existing `vexbridge_client.py` parser (`BrainStat`, `DriveAck`, `ping`, `arm`, `send_drive`) works cleanly; Brain code stays ~220–260 lines; Brain reboot & motor-disconnect safety remain fully fail-safe (`0` motor motion after reboot; host stops within 1 frame on `ERR NOT_ARMED` or `300 ms` `ACK_TIMEOUT`).
  - *Cost:* Host cannot automatically distinguish placeholder Slot 7 (`brain_protocol.py`) from motor firmware via a `CFG` string at startup — mitigated operationally by explicit slot selection & operator HUD showing `STAT.reason == "BOOT"` (Slot 7 boots `READY`, Stage A motor firmware boots `SAFE_STOP("BOOT")`!). *(Note: If the human prefers an automated startup guard against accidentally running Slot 7, checking `stat.state == "SAFE_STOP" and stat.reason == "BOOT"` on the existing `P\n` response detects it with ZERO protocol change!)*

---

## ADR-03: Single-Threaded `main()` + 8-Slot SPSC Ring (`C-1`) vs. `brain_protocol.py`'s `rx_loop`-Driven Dispatch

- **Context:** Placeholder `brain_protocol.py` mutated `state` and `last_valid_drive_ms` from `rx_loop` while `main()` read them and ran the watchdog, because placeholder variables had no physical actuators. With real motors on `PORT8`/`PORT5`, `_thread.allocate_lock()` deadlocks IQ2 `[VEXBRIDGE TESTED]`.
- **Options Considered:**
  1. **Option 1 (Recommended — Lock-Free 8-Slot SPSC Ring + Single-Threaded `main()`):** `rx_loop` ONLY reads `readline(65)` and enqueues raw lines; `main()` solely owns parsing, watchdog, state machine, `DrivetrainInterface`, and `sys.stdout.write()`.
  2. **Option 2 (Rejected — Keep `rx_loop` Calling `Motor.spin()` Directly):** Causes dual-thread `Motor` and `stdout` races between `rx_loop` (`D` frames) and `main()` (watchdog `stop_all()`).
- **Decision:** **Option 1**.
- **Trade-Offs:**
  - *Gained:* Structurally eliminates dual-writer motor and `stdout` races in ~30 lines of Python with zero locks.
  - *Cost:* Adds `<= 1` `main()` tick (`~5–15 ms`) average queueing latency, and depends on VEXos `IQ2_1_0_0_21` supporting `stdin.readline()` on `rx_loop` concurrently with `stdout.write()` on `main()` (`[PHYSICAL UNVERIFIED]` — verified first in Brain-only bench test before connecting motors!).

---

## ADR-04: Direct `PORT8`/`PORT5` `Motor` Control vs. VEX `DriveTrain` Class vs. Calling `main.py`'s `drive()`

- **Context:** VEX IQ2 Python exposes both individual `Motor` objects and a `DriveTrain` wrapper (`vex.py:4757–5050` `[VEX DOCS]`).
- **Options Considered:**
  1. **Option 1 (Recommended — Direct `Motor` Instances in `DrivetrainInterface`):** Manage `PORT8` (left) and `PORT5` (right) `Motor` objects directly.
  2. **Option 2 (Rejected — VEX `DriveTrain`):** Only supports uniform `drive()` / in-place `turn()`, not independent differential `(left_pct, right_pct)` arcade streaming `[VEX DOCS]`.
  3. **Option 3 (Rejected — Reuse `main.py`'s `drive()`):** Coupled to VEX `Controller()`, uses unclamped `±200%` math, and calls `spin(FORWARD)` at `0%` instead of `stop(BRAKE)`.
- **Decision:** **Option 1**.

---

## ADR-05: Proportionate Simplification of Phase 4 `Rev 2.1` Safeguards

- **Context:** Phase 4 `Rev 2.1` was engineered to an industrial safety-spec level (19 SAC rows, 36 tests, `CFG`/`MSTAT`/`boot_id` protocol extensions, multi-tier battery debounce + thermal hysteresis). This robot is a 1.4 W/motor VEX IQ Gen 2 educational/competition robot with built-in MSP430 motor thermal/current limits `[VEX DOCS]`.
- **Decision:** Retain every safeguard addressing a **concrete, real failure mode** (`C-1` SPSC ownership, `C3-01` same-batch `"S"`, `C-2` `30 Hz` default, `C-3`/`C3-02`/`C3-10` non-blocking TX/`"\nS\n"`/`ioreg` binding, `C-4` proportional scale, `C3-03` `configure_all()` on boot & `A`, `C3-05` per-side zero `stop(BRAKE)`, `C-7` wrap-safe timer, `C-8` `installed()`, `C-9` `SIGHUP`/`SIGTSTP`, `C-10` `300 ms` `ACK_TIMEOUT`, `C-12` no `play_sound`/`buttonCheck`, plus forbidden-port AST guard for `PORT1, 6, 9, 10`). Simplify/defer uncalibrated battery/thermal runtime cutoffs and new wire commands (`C`/`M`/`EVT`) until physical data or Stage B actually warrants them.

---

## ADR-06: Stage A Auxiliary Mechanism Safing & Stage B Inclusion Order

- **Decision:**
  - **Stage A:** Mechanically safe all 3 auxiliary subsystems (unload/de-tension `PORT1`/`PORT6` catapult, lower `PORT10` lift to bottom stop, clear `PORT9` conveyor, power OFF VEX IQ Controller) and forbid `PORT1, 6, 9, 10` in Stage A code via static AST test.
  - **Stage B Order:** **B1 Conveyor (`PORT9`) → B2 L4 Lift (`PORT10`) → B3 Catapult (`PORT1`/`PORT6`)**, progressing from lowest hazard/complexity to highest stored energy.

---

## Open Decisions & Unresolved Physical/API Assumptions (Require Human Input Before Coding)

| ID | Open Decision / Assumption | Options / What Must Be Resolved | Status |
|---|---|---|---|
| **`OD-01`** | **`OK D` Echo Semantics When `max_speed_pct < 100`** | **(A — Recommended):** Echo Brain-applied scaled `(scaled_l, scaled_r)` so HUD & logs are honest (equals raw at `100%`). **(B):** Echo raw requested `(L, R)`. | Awaiting Human Decision |
| **`OD-02`** | **Stage A Starting Slot & Original `main.py` Slot** | Confirm which Brain slot holds original `main.py` and confirm an **empty dedicated Brain slot** for Stage A (preserving both `main.py` and Slot 7 `brain_protocol.py`). | Awaiting Physical Check & Human Confirmation |
| **`OD-03`** | **Stage A Electrical Isolation of `PORT1, 6, 9, 10`** | **(A — Recommended for bench/low-speed floor):** Physically unplug `PORT1, 6, 9, 10` cables (plus mechanical safing). **(B):** Keep plugged in, mechanically safed, unreferenced in code. | Awaiting Human Decision |
| **`OD-04`** | **Stage B Mechanism Controls (Future)** | Confirm Stadia button preference for Conveyor reverse (`A` vs `R2`), Lift (`D-Pad Up/Down` vs `Y` toggle), Catapult fire (`X` vs `L2`), and whether Catapult auto-reloads after firing. | Deferred to Stage B Gate |
| **`ASM-01`** | **Physical Port Map, Orientation, Gear Ratio, Wheel Circumference & CoG** | Must physically trace `PORT8`/`PORT5` vs `PORT1/6/9/10`, inspect gear meshes, measure wheel circumference, inspect catapult elastics & lift bottom stop (`[PHYSICAL UNVERIFIED]`). | Unpowered Bench Inspection |
| **`ASM-02`** | **IQ2 Runtime & VEXos Behavior (`IQ2_1_0_0_21`)** | Concurrent `stdin.readline(65)` + `stdout.write()`, `Motor` API µs costs, `IXON=0`/no-`tcdrain()` stability, `Motor.installed()` disconnect latency, USB-only `battery.voltage(MV)`, timer bit-width, and VEXos raw-crash motor stop (`[PHYSICAL UNVERIFIED]`). | Brain-Only & Single-Motor Bench Probes |

---

*End of Architecture Decision Record (`VEXBRIDGE-P4-REF-ADR-001`). Design and documentation only; zero code written and zero hardware accessed.*
