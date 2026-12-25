# VEXBridge Phase 4 — Staged Implementation & Verification Roadmap

**Document ID:** `VEXBRIDGE-P4-REF-ROAD-001`  
**Status:** Planning Roadmap Only — **NO STAGE IS AUTHORIZED FOR EXECUTION**  
**Immutable Baselines Preserved:** `release/vexbridge-0.3.0-rc1/`, `release/vexbridge-0.3.1/`, Slot 7 `brain_protocol.py`, Original Robot `main.py`  
**Date:** 2026-12-24  

---

## 1. High-Level Three-Stage Program Roadmap

```mermaid
flowchart TD
    G0["HUMAN APPROVAL GATE 0<br/>Approve Reference-Based Architecture +<br/>Complete Unpowered Physical Inspection"]
    A1["Stage A — Phase 1: Host-Only & Mocked Brain Tests<br/>(Zero Hardware; Smallest Viable Drivetrain Impl)"]
    A2["Stage A — Phase 2: Brain-Only Bench Verification<br/>(IQ2 Brain in Dedicated Empty Slot, ZERO Motors)"]
    A3["Stage A — Phase 3: Supervised Physical Drivetrain<br/>(3a Single Motor -> 3b Elevated Chassis -> 3c Low-Speed Floor -> 3d Full Speed)"]
    GA["HUMAN REVIEW GATE A -> B<br/>Review Stage A Empirical Data & Approve Mechanism Design"]
    B1["Stage B1: Conveyor Belt (PORT9)<br/>(Single-threaded in main(), SAFE_STOP interlocked)"]
    B2["Stage B2: L4 Lift (PORT10)<br/>(Non-blocking spin_to_position, safe calibration)"]
    B3["Stage B3: Dual-Motor Catapult (PORT1 & PORT6)<br/>(Non-blocking FSM, hard timeout, fire interlock)"]
    C["Stage C: Unified Full Control Program & Release<br/>(6-Motor Regression, Endurance & Rollback Verification)"]

    G0 --> A1 --> A2 --> A3 --> GA --> B1 --> B2 --> B3 --> C
```

---

## 2. Stage A — Drivetrain Foundation (Smallest Viable First Implementation)

**Goal:** Deliver clean, deterministic, fail-safe Stadia teleoperation of the **`PORT8` (left) / `PORT5` (right)** drivetrain using VEXBridge `v0.3.1`'s unchanged `D`/`S`/`A`/`P` protocol, with zero auxiliary mechanism actuation.

### Phase A0 — Unpowered Physical Inspection (Zero Power / Zero Code)
*Must be completed by a human before Stage A code locks port/polarity constants:*
- Trace Smart Cables end-to-end confirming `PORT8` = Left Drive, `PORT5` = Right Drive, `PORT1`/`PORT6` = Catapult, `PORT9` = Conveyor, `PORT10` = L4 Lift, and check `PORT2, 3, 4, 7, 11, 12`.
- Inspect drivetrain mounting orientation, gear ratio / mesh parity, wheel diameter (`mm`), and chassis CoG.
- Mechanically safe auxiliary subsystems: de-tension/unload catapult elastics, lower L4 lift to mechanical bottom rest stop, clear conveyor, power **OFF** VEX IQ Wireless Controller.
- Record which Brain slot holds original `main.py` and select an **empty dedicated slot** (preserving both `main.py` and Slot 7 `brain_protocol.py`).
- Sync Brain (`VEXOS_IQ2_1_0_9_0`) and Smart Motor firmware via VEXos Utility "Update All Components".

### Phase A1 — Implementation & Automated Host-Only / Mocked Brain Verification (Zero Hardware)
- **Execution Domain:** `Host-Only` + `Mocked Brain` (macOS only; no Brain connection).
- **Smallest Viable Implementation Scope:**
  1. New Brain program (~220–260 LOC): 8-slot `SpscLineRing` + `rx_loop`, single-threaded `BrainController` (`D`/`S`/`A`/`P`, `SAFE_STOP("BOOT")`, wrap-safe `250 ms` watchdog, same-batch `"S"` stop, proportional scaling, lightweight `dt_ms` slew), and `DrivetrainInterface` (`PORT8`, `PORT5` only).
  2. Targeted host updates in a new `v0.4.0` working directory (leaving `release/vexbridge-0.3.1/` untouched): `vexbridge_client.py` (`ioreg` VID/PID binding, `IXON=0`, no `tcdrain()`, `<= 50 ms` TX cap, `"\nS\n"`), `stadia_vexbridge.py` (`30.0 Hz` default, `300 ms` `ACK_TIMEOUT`, unexpected `ERR NOT_ARMED` → `SAFE_STOP` + `P\n` resync, `SIGHUP`/`SIGTSTP`).
- **Acceptance Criteria (Gate A1 → A2):**
  - Immutable `release/vexbridge-0.3.1/` passes `18/18` SHA-256 and `57/57` tests untouched.
  - Ported `57`-case safety regression suite passes `57/57` (`0` regressions).
  - New mocked Brain & host tests pass `100%`: boot `SAFE_STOP("BOOT")`, `[D, S]` (`0` motor spin, `0` spurious `ERR`), `[A, S]` / `[S, A]` → `SAFE_STOP`, `"\nS\n"` partial-write recovery, `configure_all()` on boot & `A <seq>`, proportional scaling ratios, per-side zero `stop(BRAKE)`, `installed() == False` → `COAST` + `SAFE_STOP("MOTOR_FAULT")`, wrap-safe timer & negative-delta `TIMER_FAULT`, `300 ms` `ACK_TIMEOUT`, `SIGHUP`/`SIGTSTP`, `ioreg` port binding.
  - **Static AST Audit Passes:** Zero references to `PORT1`, `PORT6`, `PORT9`, `PORT10`, `Controller`, `buttonCheck`, or `play_sound` in Brain firmware; zero `Motor`/`state`/`stdout` access inside `rx_loop`.

### Phase A2 — Brain-Only Bench Verification (Physical IQ2 Brain, ZERO Motors Connected)
- **Execution Domain:** `Physical Brain (Zero Motors)` (bench USB-C + battery, dedicated empty slot; VS Code closed, `lsof` clear, `caffeinate -d -i`).
- **Tests & Empirical Unknowns Resolved:**
  1. **API & Concurrency Probe:** Verify concurrent `stdin.readline(65)` (`rx_loop`) + `stdout.write()` (`main()`), measure `Motor` API & LCD µs timings, confirm `10 ms` vs `15 ms` tick jitter, verify `readline(65)` idle behavior (`ASM-02`).
  2. **Live Serial Integrity (`60 s` at `30.0 Hz`):** Verify `IXON=0`/no-`tcdrain()` (`100.0%` ACK, `0` drops/errors), `0x13` non-hang, partial `"D 80 "` + `"\nS\n"` → `OK S SAFE_STOP`, clean `shutdown()`.
  3. **Live `300 ms` `ACK_TIMEOUT` & Boot Disarm:** Confirm Brain boots `SAFE_STOP("BOOT")`, rejects `D` (`ERR NOT_ARMED`), rejects `A` when motors are missing, and host trips `ACK_TIMEOUT` within `300–340 ms` on Brain silence.
  4. **Battery & Timer Measurements:** Log `brain.battery.voltage(MV)` on USB-only vs. charged battery and verify `brain.timer` monotonicity over `60 s+`.
- **Acceptance Criteria (Gate A2 → A3):** `100.0%` ACK delivery, `0` errors/drops/deadlocks over `60 s` at `30.0 Hz`, all serial & timer checks passed, optimal `main()` tick & `installed()` cadence locked.

### Phase A3 — Supervised Physical Drivetrain Verification (Mandatory Physical Safeguards)
*Requires explicit human sign-off on Phase A2 results before energizing any motor!*

| Sub-Stage | Physical Setup & Safeguards | Core Verification Tests | Exit Criteria |
|---|---|---|---|
| **A3a: Single-Motor Bench** | 1 unloaded Smart Motor (bare shaft + tape flag); no chassis motion; `30.0 Hz`, `max_torque=40%` | Boot disarm (`0` twitch); `25%` `VelocityUnits.PERCENT` speed (`~30 ± 5 RPM`) & polarity; `D 0 0` `stop(BRAKE)`; E-stop (`<= 60 ms` RTT + visual halt); `SIGKILL`/USB-unplug watchdog (`250–275 ms`); Brain `X` button stop; replug + `A <seq>` torque-cap retention; Brain restart mid-drive (`0` spin, host `SAFE_STOP`). | `100%` pass on JSON + 60 fps video; zero unplanned shaft motion. |
| **A3b: Elevated Chassis Bench** | Full robot securely on non-slip elevation blocks (wheels `>= 2 cm` off surface); catapult de-tensioned, lift lowered, VEX IQ Controller OFF (`PORT1, 6, 9, 10` unplugged or verified unactuated per `OD-03`) | Verify `PORT8` (left) & `PORT5` (right) direction (`+fwd`, `-rev`, `+right`, `-left`); proportional curved turning (`(+100, +40) -> (+30, +12)`); single-wheel zero pivot `(+30, 0)` brakes zeroed wheel; mid-drive single-motor cable unplug stops remaining wheel (`SAC-07a` SW `<= 1` tick; log physical unplug latency); `60 s` endurance at `30.0 Hz` (`0` errors/drops); Stadia unplug/replug & `SIGKILL`. | `100%` pass; polarity locked; `0` auxiliary motion; `60 s` zero-error endurance (`40.0 Hz` optional only if `>= 60 s` live check also passes cleanly). |
| **A3c: Constrained Low-Speed Floor** | **2-person supervised** flat-floor soft-walled containment arena (`radius <= 0.75 × tether`, `>= 0.50 m` wall margin); tether strain relief + spotter; **`max_speed <= 30%`, `max_torque <= 40%`** | Straight, reverse, point-turn, mixed-arc floor driving; E-stop (`B`/`Stadia`/`Space`) stopping distance & pitch stability; `SIGKILL`/USB-unplug watchdog stopping distance; Stadia unplug/replug; clean `q`/`Ctrl-C` shutdown. | Ruler `d_stop <= 15 cm`, `>= 0.50 m` wall clearance, `0` chassis tip-over/wheel-lift, `0` tether pull, `0` auxiliary motion. |
| **A3d: Stepped Speed Expansion** *(Optional)* | Same 2-person floor arena; step `max_speed_pct` `50% -> 75% -> 100%` only if A3c passes cleanly | Braking stability (`BRAKE` pitch check with high-CoG chassis) & reversal decel at each step; `5 min` supervised mixed floor endurance; rollback verification to Slot 7 `v0.3.1` and original `main.py` slot. | `d_stop <= d_arena_radius - 0.50 m`, `0` tip-over, `100.0%` ACK / `0` errors over `5 min`, instant rollback verified. |

---

## 3. Stage B — Mechanism Architecture Rollout (Post-Stage A Only)

*Not authorized until Stage A passes Gate A3 and human approves Stage B design + additive protocol/button map:*

1. **Stage B1 — Conveyor Belt (`PORT9`):**
   - Implement `ConveyorController` inside `main()` (single-threaded, `SAFE_STOP` clears latch + `stop(COAST)`).
   - Verify: Stage 0 mocked tests → elevated bench toggle (`R1`) / momentary reverse (`A` or `R2`) / E-stop halt / watchdog halt / `PORT9` unplug handling.
2. **Stage B2 — L4 Lift (`PORT10`):**
   - Measure physical degree travel and unpowered `COAST` vs `BRAKE` drop behavior first.
   - Implement non-blocking `LiftController` inside `main()` (`spin_to_position(..., wait=False)` + `1 s` wall-clock timeout; zero busy-loop; no `brain.buttonCheck`).
   - Verify: Stage 0 mocked tests → elevated bench calibration/up/down/jam-timeout/E-stop/watchdog behavior while confirming `30 Hz` drivetrain RTT stays unaffected.
3. **Stage B3 — Dual-Motor Catapult (`PORT1`, `PORT6`):**
   - Measure physical catapult mechanism (unloaded first, then elastics installed in clear safety zone), signed `velocity(RPM)` polarity, and peak battery sag under load.
   - Implement non-blocking `CatapultController` FSM inside `main()` (`IDLE -> LOADING -> LOADED -> FIRING`) with per-motor `installed()` on BOTH `PORT1` and `PORT6`, hard loading timeout, zero auto-fire on boot/reconnect, and clean E-stop abort.
   - Verify: Stage 0 mocked FSM tests → unloaded bench test → supervised low-tension test → full-tension test alongside drivetrain driving.

---

## 4. Stage C — Unified Full Control Program & Release Gate (Planning Only)

Once Stage A and all desired Stage B subsystems are individually verified:
- **Unified Regression Suite:** All 57 legacy host safety tests + Stage A drivetrain unit tests + Stage B mechanism FSM tests + static AST single-writer ownership check.
- **Integrated 6-Motor Bench & Floor Endurance:** Verify combined driving + conveyor + lift + catapult operation causes `0` USB CDC FIFO drops, `0` unintended watchdog trips, `0` brownout resets, and `< 60 ms` all-motor E-stop response.
- **Release Packaging & Rollback:** Freeze new release directory with SHA-256 manifest while keeping `release/vexbridge-0.3.1/`, Slot 7 `brain_protocol.py`, and original `main.py` slot preserved as verified rollbacks.

---

## 5. Rollback Strategy (Available at Every Stage)

1. **Immediate Physical Safe State:** Press Brain hardware **`X`** button, eject IQ2 battery, unplug USB-C cable.
2. **Rollback to Original VEX IQ Robot Operation:** Select the untouched original `main.py` Brain slot and power on VEX IQ Wireless Controller.
3. **Rollback to Non-Actuating VEXBridge `v0.3.1`:** Select untouched Brain **Slot 7 (`brain_protocol.py`)** and run from immutable `release/vexbridge-0.3.1/` (`18/18` SHA-256 verified).

---

*End of Implementation Roadmap (`VEXBRIDGE-P4-REF-ROAD-001`). Planning only — zero code implemented, zero hardware accessed, and NO stage authorized for execution.*
