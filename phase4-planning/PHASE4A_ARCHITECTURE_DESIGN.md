# VEXBridge Phase 4A — Drivetrain Integration Architecture Design

**Document ID:** `VEXBRIDGE-P4A-ARCH-001`  
**Revision:** **`Rev 2.1`** *(Consolidated Post-Audit & Third-Pass Review Architecture — Incorporating `C-1`..`C-12`, `AUD-R2-01`..`08`, and `C3-01`..`C3-10`)*  
**Status:** Consolidated Architecture Proposal (Planning Only — Pending Human Approval, Non-Actuating)  
**Baseline Release (Preserved Immutable):** VEXBridge `v0.3.1` (Host) + Phase 2/3B `brain_protocol.py` (Brain Slot 7, placeholder-only)  
**Target Platform:** Google Stadia Controller rev. A (wired USB) → macOS Host (Python 3.13.5 / `pygame 2.6.1`) → USB CDC-ACM User Port → VEX IQ 2nd Generation Brain (`VEXOS_IQ2_1_0_9_0`, Python VM `IQ2_1_0_0_21`) → VEX IQ Smart Motor Drivetrain  
**Date:** 2026-12-23  

---

## Revision History

| Revision | Date | Summary of Changes | Review Basis |
|---|---|---|---|
| `Rev 1.0` | 2026-12-23 | Initial Phase 4A architecture proposal (direct `Motor` HAL, `SAFE_STOP("BOOT")`, additive `CFG`/`MSTAT` protocol extensions). | Phase 4A Initial Planning |
| `Rev 2.0` | 2026-12-23 | Addressed Phase 4C Independent Review (`REV-01`..`REV-12` / `C-1`..`C-12`): SPSC ring buffer + single-threaded `main()`, `30.0 Hz` default rate, non-blocking host TX (`IXON=0`, no `tcdrain()`), symmetric proportional speed scaling, `EVT READY`/`EVT MOTOR_FAULT` + `CFG` gate, two-tier debounced battery policy (`6600/6000 mV`), wrap-safe timer & safe GC, fast `installed()` poll, `SIGHUP`/`SIGTSTP`, `300 ms` `ACK_TIMEOUT`, Smart Motor FW sync, `play_sound()` prohibition. | `PHASE4C_INDEPENDENT_REVIEW.md` |
| **`Rev 2.1`** | **2026-12-23** | **Consolidated all Audit-2 (`AUD-R2-01`..`08`) and Third-Pass Review (`R3-01`..`R3-11` / `C3-01`..`C3-10`) resolutions directly into the normative architecture:** (1) Fixed same-batch E-stop processing (`C3-01`: immediate `stop_all(BRAKE)` on `"S"`, wire FIFO up to `"S"`, reject post-`"S"` `A`/`D` — eliminating both `[A, S]` re-arm and `[D, S]` spurious `ERR NOT_ARMED`); (2) Added `"\nS\n"` E-stop recovery framing & init `"\n"` flush (`C3-02`); (3) Added `DrivetrainHAL.configure_all()` on every successful `A <seq>` re-arm (`C3-03`); (4) Defined explicit host `_cfg_verified` lifecycle and fire-and-forget `"\nS\n"` on `ACK_TIMEOUT` (`C3-04`); (5) Resolved per-side zero-speed stopping (`C3-05`: independent left/right `stop(BRAKE)` on zero); (6) Separated software `installed()` reaction from VEXos Smart Port disconnect latency (`C3-06`) & enforced edge-triggered `EVT MOTOR_FAULT` (`AUD-R2-04`); (7) Defined `v0.4.0` vs. immutable `v0.3.1` regression boundary (`C3-07`); (8) Specified asymmetric `dt_ms`-based slew limiting (`AUD-R2-02`, `C3-08`); (9) Locked `OK D` scaled echo baseline (`AUD-R2-03`), `low_batt_streak` reset, `ERR HW_FAULT` → auto `M\n` diagnostic query, and explicit `[HYPOTHESIS]` provenance on battery/temp thresholds (`C3-09`); (10) Hardened `find_iq2_user_port()` via `ioreg` VID/PID node binding and flagged IQ2 runtime hypotheses (`C3-10`). | `PHASE4_REVISION_AUDIT.md`, `PHASE4_THIRD_PASS_REVIEW.md` |

---

## Provenance & Verification Legend

Every technical claim in this document is explicitly tagged:

- **`[DOC]`** — **Verified Official Documentation:** Confirmed from official VEX Robotics documentation (`api.vex.com/iq2/home/python`, `kb.vex.com`, `vexrobotics.com`) or official SDK `IQ2_1_0_0_21/vexiq2/stubs/vex.py` & `manifest.json` (VEX Robotics Inc., product `228-6480`, `vexos 1.0.9`, `sdk 1.0.9.1`).
- **`[EVIDENCE]`** — **Verified Project Evidence:** Directly observed in VEXBridge Phases 1–3F source code, automated test suites, or hardware captures (`PHASE1_RESULTS.md`..`PHASE3F_RESULTS.md`, `brain_protocol.py`, `release/vexbridge-0.3.1/`).
- **`[HYPOTHESIS]`** — **Hypothesis Requiring Hardware Testing:** Unverified VEXos/IQ2 runtime behavior, proposed engineering threshold, or physical robot dynamics that MUST NOT be treated as established fact until empirically verified in Phase 4D.

---

## 1. Executive Summary & Architectural Principles

VEXBridge `v0.3.1` establishes a proven, non-actuating real-time teleoperation pipeline sustaining `40.000 Hz` (`24,000 / 24,000` frames over 10 minutes, `21.513 ms` mean RTT, `0` errors, `0` watchdog trips, `250–275 ms` Brain watchdog) between a wired Google Stadia Controller rev. A and a VEX IQ Gen 2 Brain over USB CDC-ACM User Port `[EVIDENCE]`.

Phase 4A (`Rev 2.1`) specifies the consolidated, contradiction-free architecture for connecting this pipeline to a physical VEX IQ Gen 2 differential drivetrain while preserving all 12 Phase 3E/3F safety invariants and closing every design defect identified across Phases 4C, Audit 2, and the Third-Pass Review.

### Core Normative Architectural Decisions

1. **Direct Left/Right `Motor` HAL — Not VEX `DriveTrain` / `SmartDrive`:**  
   Official `IQ2_1_0_0_21` SDK (`vex.py:4757-5050`) confirms `DriveTrain` only exposes uniform `drive()` and in-place `turn()` `[DOC]`. `DrivetrainHAL` commands individual `Motor` instances grouped in raw `left_motors` and `right_motors` lists so per-motor `.installed()`, `.temperature()`, `set_max_torque()`, and independent per-side zero-speed braking work identically on 2- or 4-motor builds.
2. **True Single-Threaded Brain State Ownership via Lock-Free SPSC Ring Buffer (`C-1`, `C3-01`):**  
   Because `_thread.allocate_lock()` deadlocks VEX IQ2 MicroPython `Thread`s `[EVIDENCE]`, `rx_loop` ONLY reads raw lines and enqueues them into an 8-slot (`7` usable) SPSC ring buffer. `main()` is the sole owner of command parsing, validation, watchdog evaluation, state transitions, `DrivetrainHAL`, and all `sys.stdout.write()` calls — structurally eliminating both dual-writer state races and `AUD-4` stdout interleaving (subject to Stage 1 empirical verification of concurrent `stdin`/`stdout` on VEXos `[HYPOTHESIS]`).
3. **Conservative `30.0 Hz` Default Control Rate with Gated `40.0 Hz` Unlock (`C-2`):**  
   Placeholder `40 Hz` operates only `~3.5 ms` below the empirical `~44 Hz` USB CDC RX FIFO ceiling `[EVIDENCE]`. Phase 4 defaults to **`30.0 Hz`** (`33.33 ms` period; `20.83 ms` mean RTT in Phase 2, `~12.5 ms` margin `[EVIDENCE]`). `40.0 Hz` is unlocked ONLY after Stage 1–3 API timing measurements and `>= 60 s` of zero-error live-motor endurance — without changing the wire protocol.
4. **Non-Blocking Host Serial TX & E-Stop Recovery Framing (`C-3`, `C3-02`):**  
   Host `vexbridge_client.py` disables `IXON`/`IXOFF`, removes unbounded blocking `termios.tcdrain()`, enforces a `<= 50 ms` `select()` write timeout, binds `VID 0x2888 / PID 0x0200` directly to its two `IOCalloutDevice` nodes (`C3-10`), and prefixes E-stops with a leading newline (`"\nS\n"`) so a partial prior frame can never concatenate onto and swallow an E-stop!
5. **Dual-End Disarmed Startup, Re-Arm Motor Re-Configuration, & Proportional Speed Scaling (`C-4`, `C-5`, `C3-03`, `C3-04`):**  
   Brain boots strictly into `STATE_SAFE_STOP("BOOT")`, re-applies `DrivetrainHAL.configure_all()` (`set_max_torque`, `set_stopping`, `stop`) on **every successful `A <seq>`** (protecting against replugged Smart Motors resetting to `100%` torque `[HYPOTHESIS]`), scales both channels symmetrically via `scale_speed_pct()`, and pairs with explicit host `_cfg_verified` tracking across startup, reboots, and faults.
6. **Backward-Compatible Core Wire Protocol (`1.1-motor`):**  
   The existing 4-command ASCII framing (`D`, `S`, `A`, `P` with 14-token `STAT`) remains wire-compatible `[EVIDENCE]`; additive startup/diagnostic queries (`C\n` → `CFG`, `M\n` → `MSTAT`) and edge-triggered `EVT` notifications (`EVT READY`, `EVT MOTOR_FAULT`) extend observability without bloating the 30 Hz drive fast path.

---

## 2. Verified VEX IQ Gen 2 Platform & API Baseline

### 2.1 Hardware Specifications & Platform Constraints

| Parameter | Specification / Measured Limit | Provenance |
|---|---|---|
| **Brain Platform** | VEX IQ 2nd Gen Brain (Cortex-M4, product `228-6480`, 12 universal Smart Ports `PORT1..PORT12`, 160×108 px LCD, USB-C) | `[DOC]` (`kb.vex.com`, `manifest.json`) & `[EVIDENCE]` (`PHASE1_RESULTS.md`) |
| **Firmware & Python VM** | `VEXOS_IQ2_1_0_9_0`, Python VM `IQ2_1_0_0_21` (`MicroPython v1.13`, `sdk 1.0.9.1`); all Smart Motors updated via VEXos "Update All Components" (`C-11`) | `[EVIDENCE]` & `[DOC]` (`manifest.json`, `vexforum.com`) |
| **Power Supply** | 7.2 V, 2,000 mAh Li-ion IQ Robot Battery (Gen 2); required to power Smart Motors (USB-C does not supply drive power) | `[DOC]` (`kb.vex.com`) & `[HYPOTHESIS]` (USB-only mV & VEXos brownout floor probed in `T4D-011`) |
| **VEX IQ Smart Motor** | Software-limited 120 RPM free speed, 0.414 Nm stall torque, 1.4 W continuous peak power, 960 ticks/rev encoder (0.375°), internal TI H-Bridge + MSP430 | `[DOC]` (`kb.vex.com`, `vexrobotics.com`) |
| **USB CDC User Port** | Higher-numbered IQ2 `IOCalloutDevice` (`VID 0x2888`, `PID 0x0200`), `115200 8N1`; **64-byte RX FIFO ceiling**; **~44 Hz ACKed placeholder ceiling** (`30.0 Hz` Phase 4 default) | `[EVIDENCE]` (`PHASE1–3C`) |
| **Brain Hardware `X` Button** | Stops any running VEXos user program and returns to Brain menu; holding `X` powers off Brain | `[DOC]` (`kb.vex.com`) |
| **Brain User Buttons (`buttonCheck`, etc.)** | Present in SDK stub (`vex.py:1319-1326`) & `python_vm.bin`, **BUT** `hasattr(brain, "buttonCheck") == False` crashed watchdog in Phase 2 | `[DOC]` vs `[EVIDENCE]` (`PHASE2_RESULTS.md` §4.3) — **Prohibited in MVP** |
| **MicroPython Threading Constraints** | `uselect.poll()` does not signal USB CDC `POLLIN`; `utime.sleep_ms()` does not yield VEX `Thread`s (must use `wait(ms, MSEC)`); `_thread.allocate_lock()` deadlocks VEX `Thread`s | `[EVIDENCE]` (`PHASE2_RESULTS.md` §4.3) |
| **Unverified IQ2 Runtime Behaviors** | (a) Concurrent `sys.stdin.readline(65)` + `sys.stdout.write()` across 2 threads; (b) whether idle `readline(65)` blocks or spins every `1 ms`; (c) VEXos Smart Port disconnect debounce latency `t_vexos_unplug_detect`; (d) `Motor.temperature()` sensor fidelity; (e) `Motor()` construction on empty port; (f) VEXos raw-crash motor stop without `finally`; (g) `brain.timer` modulus (`proc_us=-272` anomaly `[EVIDENCE]`) | **`[HYPOTHESIS]`** — Explicitly probed in Stage 1–2 (`T4D-007`..`T4D-020`) |

### 2.2 Official VEX IQ2 Python API Verification (`IQ2_1_0_0_21/vexiq2/stubs/vex.py`)

| API / Symbol | Exact Signature & Semantics | Normative Phase 4 Usage Rule | Provenance |
|---|---|---|---|
| `Motor(port, *args)` | `Motor(Ports.PORT1)`, `Motor(Ports.PORT1, True)`, or `Motor(Ports.PORT1, 1.0, True)` | **`GearSetting` is NOT used on IQ2** (`vex.py:242`). Empty-port constructor behavior is `[HYPOTHESIS]` (`T4D-007`). | `[DOC]` & `[HYPOTHESIS]` |
| `Motor.spin(dir, vel, units)` | `m.spin(DirectionType.FORWARD, pct, VelocityUnits.PERCENT)` or `REVERSE` | **Default `units` is `VelocityUnits.RPM`, NOT `PERCENT`** (`vex.py:2043`). Always pass `VelocityUnits.PERCENT` explicitly with `abs(pct) > 0`; never call `spin(..., 0, ...)`. | `[DOC]` (`vex.py:2037-2062`) |
| `Motor.stop(mode=None)` | `m.stop(BrakeType.BRAKE)` / `COAST` / `HOLD` | **`Motor.__init__` defaults to `BrakeType.COAST`** (`vex.py:1935`). Always pass explicit `BrakeType`; **NEVER use `HOLD` on drivetrain wheels**. | `[DOC]` (`vex.py:1935, 2153-2163`) |
| `Motor.set_max_torque(val, units)` | `m.set_max_torque(max_torque_pct, PERCENT)` | Called at `INIT` **AND re-applied on every successful `A <seq>`** (`C3-03`) because power-cycling a replugged Smart Motor resets volatile RAM `[HYPOTHESIS]`. | `[DOC]` (`vex.py:2165`) & `[HYPOTHESIS]` |
| `Motor.installed()` | Returns `True`/`False` on individual `Motor` (`MotorGroup` lacks `.installed()` `[DOC]`) | Iterated per individual `Motor`. Non-motor sensor return value (`T4D-010`) and VEXos disconnect debounce `t_vexos_unplug_detect` (`T4D-024`) are `[HYPOTHESIS]`. | `[DOC]` (`vex.py:1939`) & `[HYPOTHESIS]` |
| `Motor.velocity()` / `.current()` / `.temperature()` | Individual motor telemetry getters (`MotorGroup` reads only `_motors[0]` except `.current()` `[DOC]`) | Iterated per individual `Motor` at `5 Hz`. Execution µs (`T4D-007`) and `temperature()` Celsius fidelity (`T4D-019`/`T4D-026`) are `[HYPOTHESIS]`. | `[DOC]` (`vex.py:2208-2273, 4657-4730`) & `[HYPOTHESIS]` |
| `Brain.battery` | `.capacity()`, `.voltage(VoltageUnits.MV)`, `.current(CurrentUnits.AMP)` | `.temperature()` unavailable on IQ2 (`vex.py:1091`). USB-only mV and VEXos brownout floor are `[HYPOTHESIS]` (`T4D-011`). | `[DOC]` (`vex.py:1063-1128`) & `[HYPOTHESIS]` |
| `Brain.play_sound(sound)` | Audio output | **STRICTLY PROHIBITED in Phase 4 MVP (`C-12`).** Zero calls or `SoundType` imports in `brain_motor_bridge.py`. | `[DOC]` & `C-12` |
| `DriveTrain` / `SmartDrive` | Autonomous navigation wrapper | **NOT USED** — lacks independent differential `(left_pct, right_pct)` control (`vex.py:4757-5050`). | `[DOC]` |

---

## 3. System Architecture & Concurrency Design (`C-1`, `C-2`, `C-3`, `C3-01`..`C3-05`)

### 3.1 End-to-End Physical Drivetrain Control Architecture

```mermaid
flowchart LR
    subgraph MAC["macOS Host (Python 3.13.5 / pygame 2.6.1)"]
        CTRL["Google Stadia Controller rev. A<br/>(USB-C HID · GUID 030068ba...)"]
        MAP["stadia_input_mapper.py<br/>(GUID lock, deadband 0.08,<br/>Y-invert, split-arcade mix)"]
        SAFE["stadia_safety.py<br/>(SAFE_STOP / READY / ACTIVE,<br/>E-stop priority, centered Menu re-arm,<br/>300 ms ACK_TIMEOUT, reboot/fault stop)"]
        BRIDGE["stadia_vexbridge.py<br/>(30 Hz default / gated 40 Hz max,<br/>_cfg_verified gate, EVT READY/MOTOR_FAULT,<br/>SIGINT/SIGTERM/SIGHUP/SIGTSTP shutdown)"]
        SER["vexbridge_client.py<br/>(ioreg VID/PID port binding, IXON=0/IXOFF=0,<br/>bounded select() TX <=50 ms, NO tcdrain(),<br/>'\\nS\\n' E-stop flush, lsof lock guard)"]
    end

    USB["USB-C CDC-ACM User Port<br/>(IQ2 higher IOCalloutDevice)<br/>64 B RX FIFO · 115200 baud"]

    subgraph BRAIN["VEX IQ 2nd Gen Brain (VEXos 1.0.9.0 / IQ2_1_0_0_21)"]
        RX["rx_loop Thread (I/O Producer ONLY)<br/>Bounded readline(65) -> enqueue raw lines.<br/>NEVER touches state, Motor, LCD, or stdout.<br/>Sole writer of rx_head, rx_ring_drops, rx_fault_flag"]
        RING["Lock-Free SPSC Ring Buffer<br/>(RING_CAP = 8 slots, 7 usable)<br/>Zero dual-writer variables!"]
        MAIN["main() Single-Threaded Supervisor & Actuator<br/>(10 ms nominal tick; 10 vs 15 ms probed in Stage 1):<br/>1. Fault checks (rx_fault, drops, installed(), batt/temp)<br/>2. Wrap-safe 250 ms Watchdog (BEFORE draining D)<br/>3. Drain ring: immediate stop_all on 'S', FIFO up to 'S',<br/>   reject post-'S' A/D; single-threaded stdout<br/>4. Proportional scale + asymmetric dt_ms slew<br/>5. Per-side DrivetrainHAL (zero -> stop(BRAKE))<br/>6. Staggered 5 Hz telemetry + 5 Hz LCD + safe GC"]
        DRV["DrivetrainHAL<br/>(left_motors[], right_motors[],<br/>configure_all() on INIT & every A <seq>,<br/>per-side zero stop(BRAKE), explicit PERCENT)"]
    end

    subgraph HW["Physical Robot Hardware + Independent Safeguards"]
        MOT["VEX IQ Smart Motors (2 or 4)<br/>(120 RPM cap, MSP430 thermal/current limit)"]
        BAT["7.2 V Li-ion IQ Battery<br/>(Primary power & physical disconnect)"]
        XBTN["Brain Hardware X Button<br/>(VEXos OS-level program kill)"]
    end

    CTRL --> MAP --> SAFE --> BRIDGE --> SER --> USB --> RX
    RX -->|Enqueues raw line tuples| RING --> MAIN --> DRV --> MOT
    MAIN -.->|Single-threaded OK/STAT/CFG/MSTAT/ERR/EVT| USB
    BAT -.->|Drives motors| MOT
    XBTN -.->|OS-level halt| BRAIN
```

### 3.2 SPSC Ring Buffer & Single-Threaded Ownership Specification (`C-1`, `C3-01`, `AUD-R2-04`)

#### Ownership Partitioning (Zero Dual-Writer Variables)

| Shared Object | Sole Writer | Sole Reader | Semantics |
|---|---|---|---|
| `rx_ring[0..7]` | `rx_loop` (at `rx_head` BEFORE advancing `rx_head`) | `main()` (at `rx_tail` BEFORE advancing `rx_tail`) | Pre-allocated 8-slot list of `(raw_str, overflow_bool)` tuples (`7` usable slots). |
| `rx_head` | `rx_loop` | `main()` | `(rx_head + 1) & 7`, published strictly after slot write. |
| `rx_tail` | `main()` | `rx_loop` | `(rx_tail + 1) & 7`, published strictly after slot read. |
| `rx_ring_drops` | `rx_loop` | `main()` | Incremented if ring is full (`((rx_head + 1) & 7) == rx_tail`). |
| `rx_fault_flag` | `rx_loop` | `main()` | Set `True` only if `rx_loop` catches an unexpected exception and exits. |
| **ALL protocol, state, watchdog, battery, slew, motor, telemetry, and `sys.stdout` state** | **`main()` ONLY** | **`main()` ONLY** | **100% single-threaded.** Zero cross-thread state mutation; `AUD-4` dual-thread stdout race structurally eliminated in design (concurrent `stdin`/`stdout` across VEX `Thread`s verified in Stage 1 `T4D-008` `[HYPOTHESIS]`). |

#### Ring Capacity, Overflow, Oversized Input & Same-Batch E-Stop Rules (`C-1`, `C3-01`)

- **Capacity:** `RING_CAP = 8` (`RING_MASK = 7`, `7` usable slots — holds `~233 ms` of `30 Hz` frames; normal occupancy `0–1` slot).
- **Oversized line (`> MAX_LINE_LEN = 64` B):** `rx_loop` calls bounded `sys.stdin.readline(65)`. If `len(chunk) > 64 and not chunk.endswith("\n")`, `rx_loop` drains remainder until `\n` and enqueues `("", True)` → `main()` emits `ERR LINE_TOO_LONG` without refreshing `last_valid_drive_ms`.
- **Empty read behavior (`R3-10`):** If `readline(65)` returns `""` on idle port, `rx_loop` calls `wait(RX_IDLE_WAIT_MS, MSEC)` (baseline `1 ms`; Stage 1 `T4D-008` measures whether `readline(65)` blocks or spins and evaluates `2–5 ms` if spinning `[HYPOTHESIS]`).
- **Ring overflow (Fail-Safe):** If full, `rx_loop` never overwrites unread slots and never blocks; it drops the excess line, increments `rx_ring_drops`, and calls `wait(1, MSEC)`. `main()` detects `rx_ring_drops != last_seen_ring_drops` at Priority 1 and immediately latches **`SAFE_STOP("RX_OVERFLOW")`**, executes `stop_all(BRAKE)`, and emits edge-triggered `EVT MOTOR_FAULT RX_OVERFLOW ...`.
- **Same-Batch E-Stop Processing (`C3-01` — Resolves `AUD-R2-01` & `R3-01`):**
  When `main()` drains up to `7` queued lines into `batch`:
  1. **Immediate Braking Pre-Check:** Scan `batch` for the last index `last_s_idx` where `not overflow and raw.strip() == "S"`. If `last_s_idx >= 0`, **immediately invoke `DrivetrainHAL.stop_all(BrakeType.BRAKE)` and reset slew `(0, 0)` BEFORE parsing any entry** (zero motor-stop latency!).
  2. **FIFO Processing Up To `last_s_idx`:** Process `batch[0 .. last_s_idx]` in strict wire FIFO order:
     - Pre-`S` `D` frames (`[D 80 80 100, S]`) advance `last_valid_seq` and emit `OK D` cleanly (**zero spurious `ERR NOT_ARMED`**, and **zero motor actuation** because Priority 4 executes AFTER the batch!).
     - Pre-`S` `A` frames (`[A 50, S]`) execute `SAFE_STOP -> READY -> SAFE_STOP` (`0` motor spin; `S` deterministically wins!).
     - `"S"` transitions to `SAFE_STOP("ESTOP")`, resets `low_batt_streak = 0`, and emits `OK S ...`.
  3. **Post-`S` Preemption (`batch[last_s_idx + 1 :]`):** Any `D` arriving after `"S"` in the same tick is rejected with `ERR NOT_ARMED`; any `A` arriving after `"S"` in the same tick is rejected with **`ERR ESTOP_PREEMPT`** (never re-arming in the same tick as an E-stop!); read-only `P`/`C`/`M` queries remain allowed.

#### Strict Priority Order Inside Every `main()` Supervisor Tick

On every `main()` tick (`10 ms` nominal target; `10 ms` vs `15 ms` empirically benchmarked in Stage 1 `T4D-008` `[HYPOTHESIS]`):

1. **Priority 1 — Thread & Hardware Safety Faults (Edge-Triggered `EVT MOTOR_FAULT`):**
   - Check `rx_fault_flag` → `stop_all(COAST)` → `SAFE_STOP("RX_FAULT")`.
   - Check `rx_ring_drops != last_seen_ring_drops` → `stop_all(BRAKE)` → `SAFE_STOP("RX_OVERFLOW")`.
   - Check `DrivetrainHAL.all_installed()` (every tick if Stage 1 `T4D-007` measures total cost `<= 600 µs`, else `20 Hz` fallback, `C-8`): if any motor returns `False` while `state in (STATE_READY, STATE_ACTIVE)` → `stop_all(COAST)` → `SAFE_STOP("MOTOR_FAULT")`.
   - On `5 Hz` staggered schedule (`200 ms`): evaluate debounced battery (`3× < 6000 mV`, `C-6`) and max motor temperature (`> 55 °C`, `AUD-R2-05`) → `stop_all(COAST)` → `SAFE_STOP("BATT_LOW" / "OVER_TEMP")`.
   - **Edge-Triggered Event Rule (`AUD-R2-04`):** Execute `stop_all()` **STRICTLY BEFORE** `sys.stdout.write()`, and emit `EVT MOTOR_FAULT <reason> <fault_mask> <last_seq> <brain_ms>\n` ONLY on transition into fault or when a newly set bit appears in `fault_mask` — NEVER repeatedly at `66–100 Hz` while already latched in `SAFE_STOP`!
2. **Priority 2 — Wrap-Safe Watchdog Evaluation (BEFORE draining new `D` frames):**
   - Evaluate `elapsed_ms_safe(now_ms, last_valid_drive_ms)` (`C-7`). If `state == STATE_ACTIVE` and elapsed `>= 250 ms` (or invalid negative delta → `"TIMER_FAULT"`): invoke `stop_all(BRAKE)` **BEFORE** stdout, reset slew `(0, 0)`, reset `low_batt_streak = 0`, latch `SAFE_STOP("WATCHDOG" / "TIMER_FAULT")`, and emit `EVT WATCHDOG_STOP ...`.
3. **Priority 3 — Drain SPSC Ring Buffer (`C3-01` Two-Step Batch Rule):**
   - Drain `<= 7` items; execute `C3-01` immediate-stop + FIFO-up-to-`S` + post-`S` preemption.
   - Re-check watchdog before accepting any `D`. Blank lines (`""`, e.g., from `"\nS\n"` flush) are silently ignored (`brain_protocol.py:142` `[EVIDENCE]`).
   - On `A <seq>`: validate `seq`, `DRIVETRAIN_CONFIG`, `all_installed()`, `batt_mv >= 6600`, `max_temp_c <= 50` (clear hysteresis if previously `OVER_TEMP`, else `<= 55`), call **`DrivetrainHAL.configure_all()` (`C3-03`)**, reset `low_batt_streak = 0` (`C3-09`), set `state = STATE_READY`, targets `(0, 0)`, reply `OK A <seq> READY ...`. If any hardware check fails, stay `SAFE_STOP`, update `fault_mask`, reply `ERR HW_FAULT SAFE_STOP <seq> <proc_us> <brain_ms>\n`.
   - On valid `D <left_pct> <right_pct> <seq>`: compute proportional scaled `(scaled_l, scaled_r)` (`C-4`), update `target = (scaled_l, scaled_r)`, `last_valid_seq = seq`, `last_valid_drive_ms = now_ms`, `state = STATE_ACTIVE`, and reply **`OK D <seq> ACTIVE <scaled_l> <scaled_r> <proc_us> <brain_ms>\n`** (`AUD-R2-03` baseline — echoes proportionally scaled targets; flagged for human sign-off!).
4. **Priority 4 — Single-Writer Per-Side Actuator Dispatch (`C3-05`, `C3-08`):**
   - If `state != STATE_ACTIVE`: reset slew `(0, 0)`; assert `stop_all(mode)` on transition and re-assert at `5 Hz`.
   - If `state == STATE_ACTIVE`:
     - If `scaled_l == 0 and scaled_r == 0`: reset slew `(0, 0)` and immediately invoke `stop_all(BrakeType.BRAKE)`.
     - Else step asymmetric `dt_ms`-based slew limiter (`C3-08`) independently for left and right → `(out_l, out_r)`, then call **`DrivetrainHAL.apply_drive(out_l, out_r)`**, which invokes **`stop_side(..., BrakeType.BRAKE)` for ANY side where `out_side == 0`** (`C3-05`), and `spin_side(..., FORWARD/REVERSE, abs(out_side), VelocityUnits.PERCENT)` for any non-zero side (refreshing on change and at `>= 10 Hz`).
5. **Priority 5 — Low-Rate Housekeeping (`5 Hz` LCD & Safe GC):**
   - Staggered 2-row `FontType.MONO12` LCD update (`1 row / 100 ms`; tick-jitter impact measured in Stage 1 `T4D-008` `[HYPOTHESIS]`).
   - Explicit `gc.collect()` ONLY while `state in (STATE_SAFE_STOP, STATE_READY)` when `gc.mem_free() < 16384` bytes (`C-7`).

### 3.3 Single-Threaded Concurrency Sequence (`C-1`, `C3-01`, `C3-02`, `C3-05`)

```mermaid
sequenceDiagram
    participant Host as macOS Host (30.0 Hz default)
    participant RX as Brain rx_loop (Producer ONLY)
    participant Ring as SPSC Ring (8 slots)
    participant Main as Brain main() (10 ms tick, Sole Owner)
    participant Mot as IQ Smart Motors

    Host->>RX: D 100 0 101\n
    RX->>Ring: Enqueue ("D 100 0 101\n", False); advance rx_head
    Note over Main: Next 10 ms tick wakes up
    Main->>Main: 1. Fault checks (edge-triggered EVT) & 2. Wrap-safe Watchdog
    Main->>Ring: 3. Drain batch -> parse D 100 0 101 -> scale(30%)=(30, 0)
    Main-->>Host: OK D 101 ACTIVE 30 0 <proc_us> <brain_ms>\n
    Main->>Main: 4. Asymmetric dt_ms slew -> out=(out_L, 0)
    Main->>Mot: left.spin(FORWARD, out_L, PERCENT); right.stop(BRAKE)

    Note over Host,Mot: Emergency Stop '\nS\n' (even after partial write or same-batch D/A)
    Host->>RX: \nS\n
    RX->>Ring: Enqueue ("\n", False), ("S\n", False)
    Note over Main: Next tick (<=10 ms)
    Main->>Ring: Sees "S" in batch -> IMMEDIATELY calls stop_all(BRAKE) FIRST!
    Main->>Mot: left.stop(BRAKE); right.stop(BRAKE)
    Main->>Main: Process FIFO up to "S", reject any post-"S" D/A -> SAFE_STOP("ESTOP")
    Main-->>Host: OK S SAFE_STOP 0 0 <proc_us> <brain_ms>\n
```

### 3.4 Brain Safety & Actuation State Machine

```mermaid
stateDiagram-v2
    [*] --> INIT: Power-on / Slot start
    INIT --> SAFE_STOP: Validate DRIVETRAIN_CONFIG,<br/>configure_all() & stop_all(COAST),<br/>generate boot_id, emit EVT READY SAFE_STOP,<br/>stop_reason="BOOT"

    SAFE_STOP --> SAFE_STOP: Any D -> ERR NOT_ARMED<br/>Motor.stop() enforced on entry & 5 Hz<br/>EVT MOTOR_FAULT edge-triggered only
    SAFE_STOP --> SAFE_STOP: A <seq> with missing motor, batt <6600 mV,<br/>temp >50/55 C, or config fault -> ERR HW_FAULT
    SAFE_STOP --> READY: Fresh A <seq> passes ALL HW gates<br/>-> configure_all() (re-apply torque & stop!),<br/>reset low_batt_streak=0, stop_all(BRAKE)

    READY --> ACTIVE: Fresh D <L> <R> <seq><br/>-> proportional scale + asymmetric dt_ms slew<br/>-> per-side apply_drive() (zero -> stop(BRAKE))
    READY --> SAFE_STOP: S -> stop(BRAKE)<br/>Unplug / rx_fault / temp / 3x batt<6000mV -> stop(COAST)<br/>rx_overflow -> stop(BRAKE)

    ACTIVE --> ACTIVE: Fresh D within 250 ms<br/>-> refresh last_valid_drive_ms,<br/>per-side apply_drive()
    ACTIVE --> SAFE_STOP: S -> stop(BRAKE), reason="ESTOP"<br/>WD >=250 ms or timer fault -> stop(BRAKE)<br/>rx_overflow -> stop(BRAKE)<br/>Unplug / 3x batt<6000mV / temp>55C / rx_fault / sup_fault -> stop(COAST)
```

---

## 4. Mac Host Responsibilities, Serial Transport & Session Lifecycle

### 4.1 Host USB Port Binding & Non-Blocking Serial TX (`C-3`, `C3-02`, `C3-10`)

- **Hardened IQ2 Port Discovery (`C3-10`):** Instead of assuming `sorted(glob.glob("/dev/cu.usbmodem*"))[-1]` (`vexbridge_client.py:39, 64` `[EVIDENCE]`), `v0.4.0` `find_iq2_user_port()` parses `ioreg -p IOUSB -l -w 0` to locate the exact `Vex Robotics IQ Brain` node (`idVendor == 10376`, `idProduct == 512`) and extract its two child `IOCalloutDevice` paths — refusing to auto-connect if `!= 2` IQ2 callout nodes exist and explicitly refusing the lower-numbered Comm port! Other unrelated USB CDC devices plugged into the Mac can no longer cause port mis-selection.
- **Non-Blocking Serial Configuration (`C-3`):**
  - Open with `os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK`, `115200 8N1`, **`attrs[0] = termios.IGNPAR`** (`IXON = 0`, `IXOFF = 0`). Rely on native USB CDC-ACM bulk OUT NAK flow control `[DOC]` (empirically verified in Stage 1 `T4D-009` `[HYPOTHESIS]`).
  - **Zero `termios.tcdrain()` calls** in `send_raw()` or E-stop/shutdown paths. Write bytes in a non-blocking `select.select([], [fd], [], rem)` loop with a hard total deadline **`tx_timeout_s = 0.050 s`** (`50 ms`), raising `TimeoutError` cleanly on stall.
- **E-Stop Recovery Framing (`C3-02`):**
  - `client.estop()` and `ACK_TIMEOUT` fire-and-forget E-stop ALWAYS transmit **`"\nS\n"`** (3 bytes), flushing any partial prior line so a mid-frame `TimeoutError` or line glitch can NEVER concatenate onto and swallow `"S\n"`.
  - `initialize_session()` transmits `"\n"` before `P\n` / `C\n` on fresh open/reconnect.

### 4.2 Explicit Host `_cfg_verified` Lifecycle & `300 ms` `ACK_TIMEOUT` (`C-5`, `C-10`, `C3-04`)

- **Host Configuration Gate (`_cfg_verified: bool`):**
  - Initialized `False`. Verified during `initialize_session()` by sending `P\n` (sync `seq`) and `C\n` (checking `proto_ver == "1.1-motor"`, `mode == "MOTOR"`, recording `boot_id`). If `C\n` returns `ERR MALFORMED` (legacy `v0.3.1` Brain) or mismatches, `_cfg_verified` stays `False`, host locks `SAFE_STOP("PROTO_MISMATCH")`, and arming is refused (unless explicitly started with `--placeholder-mode`).
  - **Invalidation triggers:** Host unconditionally sets `_cfg_verified = False` on ANY of:
    1. Receipt of `EVT READY ...` (`SAFE_STOP("BRAIN_RESET")`),
    2. Receipt of `ERR NOT_ARMED` while host was not expecting it (`SAFE_STOP("BRAIN_NOT_ARMED")`),
    3. `300 ms` `ACK_TIMEOUT` trip (`SAFE_STOP("ACK_TIMEOUT")`),
    4. Any serial error or reconnect (`SAFE_STOP("SERIAL_ERROR")`).
  - **Re-verification on Menu Re-Arm:** When the operator presses fresh centered `Menu` (`dec.send_arm`) while `not self._cfg_verified`, host FIRST runs `P\n` (sync `seq`) + `C\n` (re-verify `proto_ver`/`mode`/`boot_id`). Only if `CFG` passes does host set `_cfg_verified = True` and send `A <seq>`.
  - **Diagnostic `M\n` on `ERR HW_FAULT` (`C3-09`):** If `A <seq>` replies `ERR HW_FAULT`, host (still in `SAFE_STOP`) automatically executes one `M\n` (`MSTAT`) query to display the exact `fault_mask` reason (`MOT_MISSING`, `BATT_LOW`, `OVER_TEMP`, `CFG_FAULT`) on the operator HUD.
- **Exact `300 ms` `ACK_TIMEOUT` Deadman (`C-10`, `C3-04`):**
  - `HOST_ACK_TIMEOUT_S = 0.300`.
  - `_active_ack_deadline_base` is `None` in `SAFE_STOP` and `READY`, initialized to `t_now` strictly on `READY -> ACTIVE`, reset to `t_rx` on every matched `OK D` pop from `_pending_drives`, and cleared to `None` on exiting `ACTIVE`.
  - If `(t_now - _active_ack_deadline_base) >= 0.300` while `ACTIVE`: host sets `_cfg_verified = False`, clears `_pending_drives`, clears `_active_ack_deadline_base = None`, forces `SAFE_STOP("ACK_TIMEOUT")`, sends **fire-and-forget** non-blocking `client.send_raw("\nS\n")` (`<= 50 ms` cap — never blocking `500 ms` waiting for `OK S` on a silent Brain!), and sends `0` subsequent `D` frames.

### 4.3 Host Signal & Operational Hygiene (`C-9`)
- `SIGINT`, `SIGTERM`, `SIGHUP`, and `SIGTSTP` (`Ctrl-Z`) all invoke clean idempotent `shutdown()` (`1` `"\nS\n"`, await `OK S` up to `300 ms`, close fd without duplicate `S`, save timestamped JSON).
- Operational sessions require VS Code closed (`lsof` verified clear) and `caffeinate -d -i`.

---

## 5. Protocol Specification (`PROTO_VER = "1.1-motor"`) & Timing Budget

### 5.1 Wire Commands & Responses (Zero Breaking Changes to `v0.3.1` Core)

| Direction | Wire Format | Purpose & Rate |
|---|---|---|
| **Host → Brain** | `D <left_pct> <right_pct> <seq>\n` | Drive setpoint `[-100, 100]`, `seq > last_valid_seq`. **`30.0 Hz` default** (gated `40.0 Hz` max, `C-2`). |
| **Brain → Host** | `OK D <seq> ACTIVE <scaled_l> <scaled_r> <proc_us> <brain_ms>\n` | Echoes proportionally scaled targets `(scaled_l, scaled_r)` (`AUD-R2-03` baseline; equals raw when `max_speed_pct==100`). |
| **Host → Brain** | `\nS\n` (parsed as blank line + `S`) | Immediate E-stop with partial-line recovery flush (`C3-02`) → `OK S SAFE_STOP 0 0 <proc_us> <brain_ms>\n`. |
| **Host → Brain** | `A <seq>\n` | Explicit re-arm (`seq > last_valid_seq`) → `OK A <seq> READY <proc_us> <brain_ms>\n`, `ERR HW_FAULT ...`, or `ERR ESTOP_PREEMPT ...`. |
| **Host → Brain** | `P\n` | Ping → unchanged 14-token `STAT ...` (`vexbridge_client.py:257` `[EVIDENCE]`; never refreshes watchdog). |
| **Host → Brain** | `C\n` *(additive)* | Startup / post-reboot config handshake → 11-token `CFG <proto_ver> <mode> <boot_id> <topology> <l_ports> <r_ports> <speed_cap> <torque_cap> <slew_pct_s> <brake_mode>\n` (e.g. `CFG 1.1-motor MOTOR A3F19C04 2M 1 6 30 40 200 BRAKE\n`). |
| **Host → Brain** | `M\n` *(additive)* | Low-rate (`<= 1 Hz` or on `ERR HW_FAULT`) health telemetry → 10-token `MSTAT <all_inst> <batt_mv> <batt_pct> <l_vel_rpm> <r_vel_rpm> <max_cur_ma> <max_temp_c> <fault_mask> <brain_ms>\n`. |
| **Brain → Host** | `EVT READY SAFE_STOP <boot_id> 0 <brain_ms>\n` | Emitted once at Brain boot (`boot_id` = 32-bit hex mix of `system_high_res`, `battery.voltage(MV)`, `system`). Unconditionally triggers host `SAFE_STOP("BRAIN_RESET")`. |
| **Brain → Host** | `EVT MOTOR_FAULT <reason> <fault_mask> <last_seq> <brain_ms>\n` | Edge-triggered hardware/ring/thread fault notification (`AUD-R2-04`). |
| **Brain → Host** | `EVT WATCHDOG_STOP <elapsed_ms> <last_seq> <brain_ms>\n` | Watchdog or `TIMER_FAULT` stop notification `[EVIDENCE]`. |

### 5.2 Rate Budget & `40.0 Hz` Unlock Gate (`C-2`)
- **Default Rate:** **`30.0 Hz`** (`33.33 ms` period). No wire-protocol changes (such as suppressing `OK D` ACKs) are permitted merely to chase a higher rate.
- **`40.0 Hz` Unlock Gate:** Remains disabled by default until Stage 1 (`T4D-007`, `T4D-008`) measures API/tick timings AND Stage 2 (`T4D-019`) + Stage 3 (`T4D-025`) achieve `>= 60 s` of `100.0%` ACK delivery, `0` errors, `0` RX FIFO drops, `0` `rx_ring_drops`, `0` WD trips, `P95 RTT < 25 ms`, `max_inflight <= 2` with **live spinning motors**.

---

## 6. Motor Conditioning, Asymmetric Slew, Battery & Timer Specifications

### 6.1 Brain Configuration Table (`DRIVETRAIN_CONFIG`)

```python
# Conceptual Brain configuration schema (Rev 2.1 — PLANNING ONLY, not implemented)
DRIVETRAIN_CONFIG = {
    "proto_ver": "1.1-motor",
    "mode": "MOTOR",
    "profile_name": "TBD_BY_HUMAN_HW_Q11",  # Locked upon human chassis spec input
    "left_motors": [
        {"port": Ports.PORT1, "reversed": False, "gear_ratio": 1.0},  # Placeholder template
    ],
    "right_motors": [
        {"port": Ports.PORT6, "reversed": True, "gear_ratio": 1.0},   # Placeholder template
    ],
    # Output conditioning (tightened for early stages, raised only per Stage 4->5 gates)
    "max_speed_pct": 30,            # Symmetric proportional scale ceiling (C-4)
    "max_torque_pct": 40,           # Applied at INIT and EVERY A <seq> (C3-03)
    "slew_accel_pct_per_sec": 200,  # Accel away from 0, computed via actual dt_ms (C3-08)
    "slew_decel_pct_per_sec": 800,  # Fast decel toward 0 (or immediate bypass to 0; C3-08)
    "estop_brake_mode": BrakeType.BRAKE,
    "zero_cmd_brake_mode": BrakeType.BRAKE,
    "fault_brake_mode": BrakeType.COAST,
    # Proposed two-tier debounced battery policy (C-6) — [HYPOTHESIS] pending T4D-011/026;
    # MUST NOT be altered silently without explicit human approval
    "arm_min_battery_mv": 6600,
    "warn_battery_mv": 6500,
    "run_min_battery_mv": 6000,
    "run_batt_debounce_count": 3,   # 3 consecutive 5 Hz (200 ms) samples = 600 ms
    # Proposed thermal cutoff — [HYPOTHESIS] pending Motor.temperature() fidelity check T4D-019
    "max_motor_temp_c": 55,
    "clear_motor_temp_c": 50,       # 5 C re-arm hysteresis
    "gc_low_watermark_bytes": 16384,# Explicit gc.collect() ONLY in SAFE_STOP / READY (C-7)
}
```

### 6.2 Symmetric Proportional Speed Scaling (`C-4`)

```python
def scale_speed_pct(pct, max_speed_pct):
    if pct == 0 or max_speed_pct <= 0:
        return 0
    mag = (abs(pct) * max_speed_pct + 50) // 100
    if mag > max_speed_pct:
        mag = max_speed_pct
    return mag if pct > 0 else -mag
```

| Maneuver | Host `(L, R)` | Input Ratio | Legacy Clamp *(Broken)* | `Rev 2.1` Scale (`cap=30`) | Output Ratio | Per-Side Dispatch (`C3-05`) |
|---|---|---|---|---|---|---|
| Straight forward | `(+100, +100)` | `1:1` | `(+30, +30)` | `(+30, +30)` | `1:1` | `L: spin(+30)`, `R: spin(+30)` |
| Straight reverse | `(-100, -100)` | `1:1` | `(-30, -30)` | `(-30, -30)` | `1:1` | `L: spin(-30)`, `R: spin(-30)` |
| Point turn right | `(+100, -100)` | `+1:-1` | `(+30, -30)` | `(+30, -30)` | `+1:-1` | `L: spin(+30)`, `R: spin(-30)` |
| Point turn left (half) | `(-50, +50)` | `-1:+1` | `(-30, +30)` | `(-15, +15)` | `-1:+1` | `L: spin(-15)`, `R: spin(+15)` |
| Mixed forward-right arc | `(+100, +40)` | `2.5:1` | `(+30, +30)` | **`(+30, +12)`** | **`2.5:1`** | `L: spin(+30)`, `R: spin(+12)` |
| Mixed reverse-left arc | `(-80, -40)` | `2.0:1` | `(-30, -30)` | **`(-24, -12)`** | **`2.0:1`** | `L: spin(-24)`, `R: spin(-12)` |
| Single-wheel pivot right | `(+100, 0)` | — | `(+30, 0)` | **`(+30, 0)`** | — | **`L: spin(+30)`, `R: stop(BRAKE)`** |
| Zero command | `(0, 0)` | — | `(0, 0)` | **`(0, 0)`** | — | **`stop_all(BRAKE)` (slew bypassed)** |

### 6.3 Asymmetric `dt_ms`-Based Slew Limiter (`AUD-R2-02`, `C3-08`)
- On every `ACTIVE` tick with actual wrap-safe tick elapsed `dt_ms` (clamped to `[1, 100] ms`):
  - **Accelerating away from zero** (`same sign` and `|target| > |current|`, or starting from `0`): limit step to `max_accel = max(1, (slew_accel_pct_per_sec * dt_ms) // 1000)` (`200%/s`).
  - **Moving toward zero** (`|target| < |current|` OR sign reversal `target * current < 0`): step toward `0` using `max_decel = max(1, (slew_decel_pct_per_sec * dt_ms) // 1000)` (`>= 800%/s`, bringing `+100%` to `0%` in `<= 125 ms` instead of `500 ms`!), clamping at `0` on sign crossing before ramping away from `0` at `slew_accel_pct_per_sec`.
  - **E-stop, Watchdog, `D 0 0`, and all hardware faults:** Bypass slew completely (`0` ticks) and invoke `stop_all()` immediately.

### 6.4 Two-Tier Debounced Battery Policy (`C-6`, `C3-09`)
- **Provenance Warning (`[HYPOTHESIS]`):** `6600 mV` / `6500 mV` / `6000 mV` are proposed engineering thresholds for a 2S 7.2 V Li-ion pack and have **not yet been calibrated against VEXos `1.0.9.0`'s internal brownout voltage** (`T4D-011`, `T4D-026`). They MUST NOT be silently modified; any proposed change requires empirical evidence and explicit human approval.
- **Exact Behavior:** Arm gate `>= 6600 mV`; warning `< 6500 mV`; runtime trip on `3` consecutive `5 Hz` samples `< 6000 mV` (`600 ms` sustained) → `stop_all(COAST)` + `SAFE_STOP("BATT_LOW")` + edge `EVT MOTOR_FAULT BATT_LOW`. Any sample `>= 6000 mV`, `enter_safe_stop()`, or successful `A <seq>` resets `low_batt_streak = 0`. Recovery requires resting `>= 6600 mV` + fresh `A <seq>`.

### 6.5 Wrap-Safe / Backward-Jump-Safe Timer & Safe GC (`C-7`)
- `elapsed_ms_safe(now_ms, prev_ms)`: if `now_ms >= prev_ms`, returns `now_ms - prev_ms`. If `now_ms < prev_ms`, accepts modular rollover ONLY within `5000 ms` of the Stage 1 empirically confirmed timer modulus (`T4D-013`); **any other backward jump returns `WATCHDOG_MS` and latches `SAFE_STOP("TIMER_FAULT")`** (a negative delta can NEVER suppress the watchdog!).
- Explicit `gc.collect()` runs ONLY in `SAFE_STOP` / `READY` when `gc.mem_free() < 16384` bytes.

---

## 7. Software Module Boundaries & `v0.3.1` Backward-Compatibility Boundary (`C3-07`)

- **Immutable Baselines:** `release/vexbridge-0.3.0-rc1/`, `release/vexbridge-0.3.1/` (including its `57/57` tests asserting `BRIDGE_VERSION == "0.3.1"`), and Slot 7 `brain_protocol.py` remain **100% unmodified**.
- **Phase 4 Host Modules (`release/vexbridge-0.4.0/host/`):**
  - `stadia_input_mapper.py`: Unchanged from `v0.3.1`.
  - `vexbridge_client.py`: `ioreg` VID/PID port binding (`C3-10`), `IXON=0/IXOFF=0`, no `tcdrain()`, `<= 50 ms` TX cap (`C-3`), `"\nS\n"` E-stop flush (`C3-02`), `query_config()` (`C\n`), `query_motor_stat()` (`M\n`).
  - `stadia_safety.py`: Preserves all 6 priority branches + `ACK_TIMEOUT`, `BRAIN_RESET`, `BRAIN_MOTOR_FAULT`, `PROTO_MISMATCH`.
  - `stadia_vexbridge.py`: `BRIDGE_VERSION = "0.4.0"`, default `rate_hz = 30.0` (CLI cap `30.0` unless `--allow-40hz`; constructor accepts `placeholder_mode=False` for legacy-compat testing), `_cfg_verified` gate (`C3-04`), `300 ms` `ACK_TIMEOUT` (`C-10`), `EVT READY`/`EVT MOTOR_FAULT`, auto `M\n` on `ERR HW_FAULT` (`C3-09`), `SIGINT`/`SIGTERM`/`SIGHUP`/`SIGTSTP` (`C-9`).
- **Phase 4 Brain Single-File Firmware (`release/vexbridge-0.4.0/brain/brain_motor_bridge.py`, Deployed to Dedicated Non-Slot-7 Test Slot):**
  1. `DRIVETRAIN_CONFIG` & Safety Constants (zero `play_sound` / `buttonCheck`).
  2. `DrivetrainHAL` (`configure_all()` at `INIT` & `A <seq>`, per-side `apply_drive()`, per-motor `installed()` & `temperature()`).
  3. `SpscLineRing` & `rx_loop()` (sole writer of `rx_ring[head]`, `rx_head`, `rx_ring_drops`, `rx_fault_flag`).
  4. `BrainController` (single-threaded parser, `C3-01` batch rule, wrap-safe watchdog, proportional scaler, asymmetric `dt_ms` slew, debounced battery/thermal state machine — directly unit-testable in Stage 0).
  5. `main()` Supervisor Loop (`10 ms` nominal tick, `try/except/finally` per-motor `stop(COAST)`, `5 Hz` telemetry/LCD, safe GC).

---

## 8. Unresolved Hardware-Dependent Questions (`HW-Q1`..`HW-Q11`)

All 11 unresolved questions from `PHASE4_THIRD_PASS_REVIEW.md` §5 remain `[HYPOTHESIS]` or require human input before implementation:
- **`HW-Q1`:** Concurrent `sys.stdin.readline(65)` (`rx_loop`) + `sys.stdout.write()` (`main()`) safety & idle `readline(65)` block vs. `1 ms` spin (`T4D-008`).
- **`HW-Q2`:** Exact µs costs of `Motor` APIs, `gc.collect()`, and 1-row LCD inside `main()` (`10 ms` vs `15 ms` tick at `30/40 Hz`, `T4D-007`, `T4D-008`, `T4D-019`).
- **`HW-Q3`:** VEXos Smart Port disconnect debounce latency `t_vexos_unplug_detect` (`T4D-024`).
- **`HW-Q4`:** `Motor(port).installed()` return value on a non-motor IQ Smart Sensor (`T4D-010`).
- **`HW-Q5`:** Smart Motor `set_max_torque()` / `set_stopping()` persistence across cable unplug/replug (`T4D-014`, `T4D-024` — defensively mitigated by `C3-03`).
- **`HW-Q6`:** `Motor.temperature()` Celsius sensor fidelity on IQ2 Smart Motors (`T4D-019`, `T4D-026`).
- **`HW-Q7`:** USB-only `battery.voltage(MV)`, rapid-reversal sag, and VEXos internal brownout voltage relative to `6600/6000 mV` (`T4D-011`, `T4D-026`).
- **`HW-Q8`:** Empirical USB CDC `IXON=0`/no-`tcdrain()` TX stability & `"\nS\n"` partial-line recovery (`T4D-009`).
- **`HW-Q9`:** VEXos `X` button halt, raw no-`finally` crash motor behavior, and `BRAKE` vs `COAST` pitch stability (`T4D-016`, `T4D-020`, `T4D-028`, `T4D-031`).
- **`HW-Q10`:** Exact `brain.timer` modulus & root cause of Phase 3D `proc_us = -272` (`T4D-013`).
- **`HW-Q11` *(Human Input Required)*:** Physical robot topology (2- vs 4-motor), Smart Port map, wheel diameter, gear-stage parity, tether length, and dedicated non-Slot-7 Brain test slot.

---

*End of Phase 4A Architecture Design (`VEXBRIDGE-P4A-ARCH-001 Rev 2.1`). Planning and design consolidation only; zero source code or hardware modified.*
