# VEXBridge Phase 4B — Safety Engineering Requirements & FMEA

**Document ID:** `VEXBRIDGE-P4B-SAFE-001`  
**Revision:** **`Rev 2.1`** *(Consolidated Post-Audit & Third-Pass Review Safety Specification — Incorporating `C-1`..`C-12`, `AUD-R2-01`..`08`, and `C3-01`..`C3-10`)*  
**Status:** Consolidated Safety Specification (Planning Only — Pending Human Approval, Non-Actuating)  
**Scope:** Physical VEX IQ Gen 2 drivetrain actuation via wired Stadia Controller + macOS Host + USB CDC-ACM User Port  
**Baseline Safety Model (Preserved Immutable):** `VEXBRIDGE_SAFETY_MODEL.md` (`v0.3.1`, 12 verified non-actuating safety invariants)  
**Date:** 2026-12-23  

---

## Revision History

| Revision | Date | Summary of Changes | Review Basis |
|---|---|---|---|
| `Rev 1.0` | 2026-12-23 | Initial Phase 4B safety requirements, 13 hazard analyses, 14-item FMEA, 16 SACs, and 6-item risk register. | Phase 4B Initial Planning |
| `Rev 2.0` | 2026-12-23 | Addressed Phase 4C Independent Review (`REV-01`..`REV-12` / `C-1`..`C-12`): SPSC single-threaded ownership, `30.0 Hz` default, non-blocking host TX (`FMEA-15`, `SAC-17`), proportional speed scaling (`SAC-18`), `EVT READY`/`CFG` gate, two-tier debounced battery (`6600/6000 mV`), wrap-safe timer/GC, fast `installed()`, `SIGHUP`/`SIGTSTP` (`FMEA-16`), `300 ms` `ACK_TIMEOUT`, Smart Motor FW sync, `play_sound()` prohibition. | `PHASE4C_INDEPENDENT_REVIEW.md` |
| **`Rev 2.1`** | **2026-12-23** | **Consolidated all Audit-2 (`AUD-R2-01`..`08`) and Third-Pass Review (`R3-01`..`R3-11` / `C3-01`..`C3-10`) fixes directly into requirements, FMEA, and SACs:** (1) Updated same-batch E-stop rule (`C3-01`: immediate `stop_all(BRAKE)`, FIFO up to `"S"`, reject post-`"S"` `A`/`D`); (2) Mandated `"\nS\n"` E-stop recovery framing (`C3-02`, updated `FMEA-15`, `SAC-04`, `SAC-17`); (3) Added `FMEA-17` & `SAC-05` requirement for `DrivetrainHAL.configure_all()` on every `A <seq>` re-arm (`C3-03`); (4) Specified host `_cfg_verified` invalidation/re-verification and fire-and-forget `"\nS\n"` on `ACK_TIMEOUT` (`C3-04`, `SAC-06`, `SAC-10`); (5) Unified per-side zero-speed `stop(BRAKE)` across 4A & 4B (`C3-05`, `SAC-08`); (6) Split `SAC-07` into `SAC-07a` (software reaction `<= 1` tick / `<= 15 ms` or `50 ms` fallback) and `SAC-07b` (physical unplug `<= 300 ms` pending empirical `t_vexos_unplug_detect`, `C3-06`) + edge-triggered `EVT MOTOR_FAULT` (`AUD-R2-04`); (7) Reconciled `SAC-16` ported `v0.4.0` regression suite vs. immutable `v0.3.1` (`C3-07`); (8) Specified asymmetric `dt_ms`-based slew (`C3-08`, `SAC-09`); (9) Explicitly tagged battery/thermal thresholds as `[HYPOTHESIS]`, added `low_batt_streak = 0` resets, auto `M\n` on `ERR HW_FAULT`, and mocked `OVER_TEMP` (`55 °C`/`50 °C` hysteresis) (`C3-09`, `AUD-R2-05`, `SAC-18`); (10) Added `ioreg` VID/PID port binding (`C3-10`) & explicit Stage 5 quantitative stopping-distance criterion (`SAC-15`). | `PHASE4_REVISION_AUDIT.md`, `PHASE4_THIRD_PASS_REVIEW.md` |

---

## Provenance & Verification Legend

- **`[DOC]`** — **Verified Official Documentation:** Official VEX Robotics documentation (`api.vex.com/iq2/home/python`, `kb.vex.com`, `vexrobotics.com`) or `IQ2_1_0_0_21/vexiq2/stubs/vex.py` / `manifest.json`.
- **`[EVIDENCE]`** — **Verified Project Evidence:** Directly observed in VEXBridge Phases 1–3F source code, automated test suites, or hardware captures.
- **`[HYPOTHESIS]`** — **Hypothesis Requiring Hardware Testing:** Unverified VEXos/IQ2 runtime behavior, proposed engineering threshold, or physical robot dynamics that MUST NOT be treated as established fact until empirically verified in Phase 4D.

---

## 1. Safety Philosophy & Boundary Between Software and Physical Safeguards

### 1.1 Fundamental Safety Principle

**A software E-stop is NEVER sufficient on its own for physical robotics.**

Software on macOS (non-real-time OS, Python GC, USB/SDL2 stacks) and MicroPython on VEXos (`IQ2_1_0_0_21`, single-core Cortex-M4, no user-accessible hardware WDT) can fail, stall, or brown out `[EVIDENCE]`. VEXBridge Phase 4 enforces a **four-tier defense-in-depth architecture** separating software safeguards from independent physical safeguards:

| Tier | Category | Mechanism | Independence Guarantee | Provenance |
|---|---|---|---|---|
| **Tier 1** | **Software (Host)** | Stadia `B` / `Stadia` & keyboard E-stop (`"\nS\n"` flush, `C3-02`), GUID lock, disconnect stop, centered fresh Menu re-arm, `30.0 Hz` default (`C-2`), `ioreg` VID/PID port binding (`C3-10`), `IXON=0` / no `tcdrain()` / `<= 50 ms` TX cap (`C-3`), `300 ms` `ACK_TIMEOUT` (`C-10`, `C3-04`), `_cfg_verified` gate (`C-5`, `C3-04`), `SIGHUP`/`SIGTSTP` shutdown (`C-9`) | Fails if Mac freezes, sleeps, or receives `SIGKILL` | `[EVIDENCE]` (`v0.3.1`) + `[HYPOTHESIS]` (Phase 4 extensions) |
| **Tier 2** | **Software (Brain)** | Single-threaded `main()` state machine + 8-slot SPSC ring (`C-1`, `C3-01`), boots `SAFE_STOP("BOOT")`, wrap-safe `250 ms` watchdog (`250–265 ms` nominal, `<= 275 ms` bound, `C-7`), `configure_all()` on `INIT` & every `A <seq>` (`C3-03`), proportional speed scale (`C-4`), asymmetric `dt_ms` slew (`C3-08`), per-side zero `stop(BRAKE)` (`C3-05`), fast `installed()` (`C-8`, `C3-06`), edge-triggered `EVT MOTOR_FAULT` (`AUD-R2-04`), debounced battery & thermal latching (`C-6`, `C3-09`), top-level `try/finally: stop_all(COAST)` | Independent of Mac & USB; fails ONLY on Brain VM lockup or hardware fault | `[EVIDENCE]` (`brain_protocol.py`) + `[HYPOTHESIS]` (Phase 4 HAL & VEXos behavior) |
| **Tier 3** | **Firmware / Hardware (VEXos & Smart Motor)** | Brain hardware `X` button (VEXos OS-level immediate program kill), Smart Motor internal MSP430 thermal/overcurrent shutdown & 120 RPM cap | Independent of Python user code and Mac host | `[DOC]` (`kb.vex.com`, `vexrobotics.com`) |
| **Tier 4** | **Independent Physical / Operational Safeguards** | Bare shaft tape flag (Stage 2), non-slip elevation blocks (Stage 3), flat-floor soft-walled containment arena (`<= 0.75 × tether`, Stages 4–5), chassis USB-C strain relief + weighted cable anchor, physical battery pull, two-person operator + spotter discipline, `>= 15 cm` pinch/hair clearance | Independent of ALL software, firmware, USB, and Brain electronics | Standard Robotics Safety Engineering |

### 1.2 Kinetic Energy & Stopping-Distance Estimate (`[HYPOTHESIS]`)

- IQ Smart Motor free speed = `120 RPM` (`2.0 rev/s`) `[DOC]` → `~0.40 m/s` on `200 mm` wheels at `1:1` gearing, `~0.80 m/s` at `2:1` speed gearing `[HYPOTHESIS]`.
- Worst-case `275 ms` watchdog bound + `~30–80 ms` mechanical braking (`~305–355 ms`) yields `~12–14 cm` (`1:1`) to `~25–28 cm` (`2:1`) unrestrained travel at `100%` speed `[HYPOTHESIS]`.
- Therefore: NEVER drive on an elevated table without elevation blocks; floor arenas MUST maintain `>= 0.50 m` stopping buffer from walls and radius `<= 0.75 × usable USB-C tether length`.

---

## 2. Detailed Safety Analysis of All 13 Mandatory Failure & Hazard Scenarios

### 2.1 Host Process Termination, Suspension & OS Sleep (`C-9`)
- `SIGINT`, `SIGTERM`, `SIGHUP`, and `SIGTSTP` (`Ctrl-Z`) invoke idempotent `shutdown()` (`1` `"\nS\n"`, `<= 50 ms` TX, await `OK S` up to `300 ms`, close fd cleanly).
- Sessions require `caffeinate -d -i` and VS Code closed (`lsof` clear).
- `SIGKILL` / macOS freeze falls back to independent Brain `250 ms` watchdog (`<= 275 ms` bound) + arena stopping buffer + Brain `X` button.

### 2.2 USB Disconnection, Multi-Device Contention & Serial TX Stalls (`C-3`, `C3-02`, `C3-10`)
- `find_iq2_user_port()` binds `VID 0x2888 / PID 0x0200` via `ioreg` to its exact two `IOCalloutDevice` paths (eliminating `ports[-1]` mis-selection on multi-CDC Macs) and actively refuses the lower Comm port (`C3-10`).
- `IXON=0, IXOFF=0`, zero `termios.tcdrain()`, `<= 50 ms` `select()` write deadline (`C-3`, verified in `T4D-009` `[HYPOTHESIS]`).
- Any partial-write `TimeoutError`, `OSError`, or `ConnectionError` triggers `_handle_serial_failure()` (forces `SAFE_STOP("SERIAL_ERROR")`, clears `_pending_drives`, invalidates `_cfg_verified = False`, closes dead fd).
- `"\nS\n"` E-stop recovery framing guarantees a partial prior frame cannot swallow `"S\n"` (`C3-02`).
- Physical fallback: Brain `<= 275 ms` watchdog + chassis tether strain relief + arena `<= 0.75 × tether`.

### 2.3 Controller Disconnection & Unauthorized Devices
- Preserved from `v0.3.1` `[EVIDENCE]`: GUID allowlist (`030068ba...`), `_detach()` zeroing & `TriggerInitGuard` reset on `JOYDEVICEREMOVED`/HID fault → immediate `"\nS\n"` → `SAFE_STOP`; reconnect stays strictly `SAFE_STOP`; keyboard E-stop remains active.

### 2.4 Brain Reset / Mid-Session Brownout (`C-5`, `C3-04`)
- Brain boots strictly into `STATE_SAFE_STOP("BOOT")`, calls `configure_all()` + `stop_all(COAST)`, generates higher-entropy 32-bit hex `boot_id`, and emits `EVT READY SAFE_STOP <boot_id> 0 <brain_ms>\n`.
- Any post-reboot `D` frame is rejected (`ERR NOT_ARMED`).
- Host unconditionally invalidates `_cfg_verified = False`, clears `_pending_drives`, and forces `SAFE_STOP("BRAIN_RESET")` on `EVT READY` (and `SAFE_STOP("BRAIN_NOT_ARMED")` on `ERR NOT_ARMED`). Fresh Menu re-arm runs `P\n` + `C\n` (`CFG`) verification before `A <seq>` (`C3-04`).

### 2.5 Watchdog Expiration & Timer Safety (`C-1`, `C-7`)
- Single-threaded `main()` checks wrap-safe & backward-jump-safe `elapsed_ms_safe(now_ms, last_valid_drive_ms)` at Priority 2 **BEFORE** draining new `D` frames.
- Any invalid negative delta latches `SAFE_STOP("TIMER_FAULT")` (a negative elapsed time can NEVER suppress the watchdog).
- On trip: `stop_all(BRAKE)` executes **STRICTLY BEFORE** `sys.stdout.write("EVT WATCHDOG_STOP ...")`, slew resets `(0, 0)`, `low_batt_streak` resets `0`, and `stop_all()` is re-asserted at `5 Hz` while `state != STATE_ACTIVE`.

### 2.6 Stale, Malformed, Oversized Messages & SPSC Ring Overflow (`C-1`, `C-2`)
- `rx_loop` enforces `readline(65)` (`> 64 B` drained and enqueued as `("", True)` → `ERR LINE_TOO_LONG`).
- 8-slot (`7` usable) SPSC ring never overwrites unread slots; overflow increments sole-writer `rx_ring_drops` → `main()` immediately calls `stop_all(BRAKE)`, latches `SAFE_STOP("RX_OVERFLOW")`, and emits edge-triggered `EVT MOTOR_FAULT RX_OVERFLOW`.
- Host defaults to **`30.0 Hz`** (`C-2`); strict base-10 int parsing, `[-100, 100]` bounds, and `seq > last_valid_seq` preserved from `v0.3.1` `[EVIDENCE]`.

### 2.7 E-Stop During Active Commands & Same-Batch Preemption (`C3-01`, `C3-02`)
- Host Priority 1 immediately clears `_pending_drives` and transmits `"\nS\n"` (`<= 50 ms` non-blocking TX).
- Brain `main()` executes the **`C3-01` two-step batch rule**:
  1. Seeing `"S"` anywhere in the drained batch invokes `DrivetrainHAL.stop_all(BRAKE)` & slew reset `(0, 0)` **BEFORE** parsing.
  2. Processes batch FIFO up to `"S"` (`[D 100, S]` causes zero motor motion AND zero spurious `ERR NOT_ARMED`; `[A 50, S]` ends in `SAFE_STOP`), then rejects any post-`"S"` `D` (`ERR NOT_ARMED`) or `A` (`ERR ESTOP_PREEMPT`).
- Nominal operator-to-brake latency budget: `~10–31 ms` serial + `0–15 ms` tick = `<= 46 ms` nominal (`<= 60 ms` `SAC-04` gate) `[HYPOTHESIS]`.

### 2.8 Re-Arm Preconditions, Motor Re-Configuration & Diagnostic Clarity (`C-5`, `C-6`, `C3-03`, `C3-04`, `C3-09`)
ALL of the following must hold simultaneously for `SAFE_STOP -> READY`:
1. Host in `SAFE_STOP`, no E-stop active, authorized Stadia rev. A connected, fresh rising edge on `Menu` with all 4 sticks `<= 0.08` `[EVIDENCE]`.
2. If `not _cfg_verified`: host first runs `P\n` + `C\n` confirming `proto_ver == "1.1-motor"` and `mode == "MOTOR"` (`C3-04`).
3. Brain receives fresh `A <seq>` (`seq > last_valid_seq`) AND passes ALL hardware gates: valid `DRIVETRAIN_CONFIG`, `all_installed() == True`, resting `batt_mv >= 6600 mV` (`[HYPOTHESIS]`), and `max_temp_c <= 50 °C` (if recovering from `OVER_TEMP`, else `<= 55 °C`, `[HYPOTHESIS]`).
4. On pass: Brain executes **`DrivetrainHAL.configure_all()` (`C3-03`)** (re-applying `set_max_torque`, `set_stopping`, `stop(BRAKE)` so any replugged motor retains safety caps!), resets `low_batt_streak = 0` (`C3-09`), transitions to `STATE_READY (0, 0)`, replies `OK A <seq> READY`.
5. On fail: Brain stays `SAFE_STOP`, updates `fault_mask`, replies `ERR HW_FAULT ...`; host automatically queries `M\n` (`MSTAT`) once to display exact fault cause (`MOT_MISSING`, `BATT_LOW`, `OVER_TEMP`, `CFG_FAULT`) (`C3-09`).

### 2.9 Unexpected Motor Configuration, Steering Preservation, Firmware Sync & Disconnect Detection (`C-4`, `C-8`, `C-11`, `C3-03`, `C3-06`)
- Boot config validation catches duplicate ports / empty sides (`SAFE_STOP("CONFIG_ERROR")`).
- Symmetric proportional scaling (`scale_speed_pct`, `C-4`) preserves differential L:R curvature at every speed cap; `OK D` echoes scaled `(scaled_l, scaled_r)` (`AUD-R2-03` baseline).
- Per-motor `m.installed()` polled every `main()` tick if `N * t_inst_us <= 600 µs` (`20 Hz` fallback), triggering `stop_all(COAST)` + `SAFE_STOP("MOTOR_FAULT")` + edge-triggered `EVT MOTOR_FAULT` (`AUD-R2-04`) within `<= 1` tick (`SAC-07a`), while physical unplug latency (`t_vexos_unplug_detect + t_sw`) is tracked honestly under `SAC-07b` (`<= 300 ms` `[HYPOTHESIS]`, `C3-06`).
- Pre-test checklist enforces VEXos "Update All Components" (`C-11`) and elevated-block polarity verification (`T4D-022`).

### 2.10 Motor Stopping Behavior, Per-Side Zero Dispatch, Asymmetric Slew & `play_sound()` Prohibition (`C-12`, `C3-05`, `C3-08`)
- **NEVER use `BrakeType.HOLD` on drivetrain wheels.**
- **`D 0 0`, per-side zero (`(+30, 0)`), `READY`, E-stop, Watchdog, `TIMER_FAULT`, `RX_OVERFLOW`:** Explicit `BrakeType.BRAKE` (per-side `stop_side()` whenever `out_side == 0`, NEVER `spin(FORWARD, 0, PERCENT)`, `C3-05`).
- **Boot (`INIT`), Hardware Fault (`MOTOR_FAULT`, `BATT_LOW`, `OVER_TEMP`), Exception (`RX_FAULT`, `SUP_FAULT`):** Explicit `BrakeType.COAST`.
- **Asymmetric `dt_ms` Slew (`C3-08`):** Acceleration away from `0` limited to `200%/s` via actual `dt_ms`; deceleration toward `0` (including braking half of reversals) runs at `>= 800%/s` (`<= 125 ms` from `100%` to `0%`) so stick reversals never suffer `500 ms` forward run-on; stops/faults bypass slew completely (`0` ticks).
- **`brain.play_sound()` / `play_note()`:** Strictly prohibited in Phase 4 MVP (`C-12`).

### 2.11 Software Exceptions & Safe Garbage Collection (`C-1`, `C-7`)
- Host `try/finally` restores TTY and runs idempotent `shutdown()`.
- Brain `rx_loop` `try/except` sets sole-writer `rx_fault_flag = True` → `main()` stops motors (`COAST`) at Priority 1 (`<= 15 ms`).
- Brain `main()` `try/except/finally` loops per-motor inside nested `try/except` calling `m.stop(BrakeType.COAST)`.
- Explicit `gc.collect()` permitted ONLY in `SAFE_STOP`/`READY` below `16384 B` free RAM.

### 2.12 Loss of Telemetry & `300 ms` Host `ACK_TIMEOUT` (`C-1`, `C-10`, `C3-04`)
- Single-threaded `main()` stdout eliminates `AUD-4` dual-thread interleaving (concurrent `stdin`/`stdout` across VEX `Thread`s verified in Stage 1 `T4D-008` `[HYPOTHESIS]`).
- `HOST_ACK_TIMEOUT_S = 0.300` initialized strictly on `READY -> ACTIVE`, reset on matched `OK D`, cleared on leaving `ACTIVE`. On timeout: forces `SAFE_STOP("ACK_TIMEOUT")`, invalidates `_cfg_verified = False`, clears `_pending_drives`, transmits fire-and-forget non-blocking `"\nS\n"` (`<= 50 ms`), halts all `D` TX (`C3-04`).

### 2.13 Race Condition Elimination Summary (`C-1`, `C3-01`)
- Dual-writer `state` / `last_valid_drive_ms`, dual-thread `Motor` TOCTOU, and dual-thread `stdout` (`AUD-4`): **eliminated by single-threaded `main()` + SPSC ring**.
- Same-batch `[A, S]` re-arm & `[D, S]` spurious `ERR`: **eliminated by `C3-01` immediate `stop_all(BRAKE)` + FIFO-up-to-`S` + post-`S` `A`/`D` rejection**.
- Watchdog vs. late `D`: **eliminated by Priority 2 watchdog check BEFORE Priority 3 ring drain**.

---

## 3. Failure Mode and Effects Analysis (FMEA — Rev 2.1)

Scoring (1–5): `S` = Severity, `O` = Occurrence, `D` = Detection, `RPN = S × O × D`.

| ID | Component | Failure Mode | Effect | S | O | D | Initial RPN | Consolidated `Rev 2.1` Software Controls | Independent Physical Safeguards | Residual Risk |
|---|---|---|---|---:|---:|---:|---:|---|---|---|
| **FMEA-01** | Brain Concurrency | Dual-thread race on `state`/`Motor`/`stdout` OR same-batch `[A, S]`/`[D, S]` (`REV-01`, `R3-01`) | Motor restarts after `SAFE_STOP` or spurious `ERR` | 5 | 3 | 4 | **60** | **`C-1`, `C3-01`:** 8-slot SPSC ring (`rx_loop` reads/enqueues only); `main()` sole owner; overflow → `RX_OVERFLOW`; immediate `stop_all` on `"S"` + FIFO-up-to-`"S"` + reject post-`"S"` `A`/`D` | Elevated blocks, arena barrier, Brain `X` button, battery pull | **Low** *(pending `T4D-008` `HW-Q1`)* |
| **FMEA-02** | Brain Boot / Reset | Mid-session Brain reset while host `READY`/`ACTIVE` (`REV-05`, `R3-04`) | Stale host `D` spins motors or skips `CFG` re-check | 5 | 3 | 3 | **45** | **`C-5`, `C3-04`:** Brain boots `SAFE_STOP("BOOT")`, 32-bit hex `boot_id`, `EVT READY`; host clears `_cfg_verified=False` on `EVT READY`/`ERR NOT_ARMED`/`ACK_TIMEOUT` & re-runs `P\n`+`C\n` on Menu | Containment arena, battery check, spotter `X` button | **Low** |
| **FMEA-03** | Mac Host | `SIGKILL`, crash, or freeze during `ACTIVE` | No `S\n` sent; robot continues until WD | 4 | 3 | 2 | **24** | Independent Brain `250 ms` wrap-safe WD (`<= 275 ms`) → `stop_all(BRAKE)` | Arena margin `>= 0.5 m`; Brain `X` button | **Low** |
| **FMEA-04** | USB Tether | Robot exceeds cable slack & yanks laptop/port | USB unplug, port shear, falling MacBook | 4 | 4 | 3 | **48** | Host `OSError`/`EOF` → `SAFE_STOP`; Brain `<= 275 ms` WD | **PRIMARY:** Floor arena `<= 0.75 × tether`, strain relief, weighted anchor, spotter | **Low–Med** *(operational)* |
| **FMEA-05** | Motor Config / Scaling / Slew | Swapped L/R, wrong polarity, hard clamp breaking steering, or `500 ms` reversal run-on (`REV-04`, `R3-05`, `R3-08`) | Drives wrong way, straight into wall, or runs forward during reversal | 4 | 4 | 5 | **80** | **`C-4`, `C3-05`, `C3-08`:** Brain `DRIVETRAIN_CONFIG`, symmetric `scale_speed_pct()`, per-side zero `stop(BRAKE)`, asymmetric `dt_ms` slew (`800%/s` decel, `200%/s` accel) | **PRIMARY:** Stage 2–3 polarity & elevated ratio check before floor | **Low** *(caught pre-floor)* |
| **FMEA-06** | Motor Hardware | Single motor cable unplugs mid-drive (`REV-08`, `R3-06`, `AUD-R2-04`) | Uncommanded single-side spin or `100 Hz` `EVT` flood | 4 | 3 | 2 | **24** | **`C-8`, `C3-06`, `AUD-R2-04`:** Per-tick `installed()` (`<= 1` tick SW reaction `SAC-07a`; `<= 300 ms` physical bound `SAC-07b`) → `stop_all(COAST)` + edge-triggered `EVT MOTOR_FAULT` | Click-lock cable inspection; containment arena | **Low–Med** *(pending `HW-Q3`)* |
| **FMEA-07** | Motor API / FW | Wrong `spin()` units (`RPM`), default `COAST`, or Smart Motor FW mismatch (`REV-11`) | Wrong speed, coasting, erratic stops | 3 | 3 | 3 | **27** | `DrivetrainHAL` enforces explicit `PERCENT` & `BrakeType`; **`C-11`:** Pre-test VEXos "Update All Components" | Low-speed Stage 4 cap; arena | **Low** |
| **FMEA-08** | IQ2 CPU / FIFO | Motor I/O + SPSC polling overflows `64 B` RX FIFO (`REV-02`, `R3-10`) | Corrupted frames, delayed E-stop | 4 | 3 | 2 | **24** | **`C-2`:** **`30.0 Hz`** default (`~12.5 ms` margin); `40.0 Hz` locked behind `>= 60 s` live-motor gate; Stage 1 checks `readline(65)` idle spin & LCD jitter | Brain WD halts on drops; Stage 1–3 gate pre-floor | **Low** *(pending `HW-Q2`)* |
| **FMEA-09** | Brain Timer / GC | Negative delta (`proc_us=-272`), rollover, or GC stall (`REV-07`) | Missed WD or jitter spike | 5 | 2 | 4 | **40** | **`C-7`:** `elapsed_ms_safe()` (invalid negative delta → `TIMER_FAULT`); safe GC only in `SAFE_STOP`/`READY`; `max_tick_ms` & `gc_min_free_bytes` logged | Host `300 ms` `ACK_TIMEOUT`; Brain `X` button | **Low** *(verify `T4D-005`/`013`)* |
| **FMEA-10** | Telemetry / RX Link | Brain stops ACKing while USB TX succeeds (`REV-10`, `R3-04`) | Blind host driving or `500 ms` `estop()` hang | 4 | 2 | 3 | **24** | **`C-10`, `C3-04`:** Exact `300 ms` `ACK_TIMEOUT` initialized on `READY->ACTIVE` → fire-and-forget `"\nS\n"` (`<= 50 ms`), `_cfg_verified=False`, `0` further `D` | Brain `<= 275 ms` WD; Brain `X` button | **Low** |
| **FMEA-11** | Brain `main()` Crash | Unhandled exception kills `main()` (`Q-4A-4`) | WD stops; risk if VEXos leaves motor spinning | 5 | 2 | 3 | **30** | Top-level `try/except/finally` per-motor `stop(COAST)`; Stage 2 `T4D-020` throwaway no-`finally` crash test | Brain `X` button; battery pull; arena | **Med** *(pending `HW-Q9`)* |
| **FMEA-12** | Stadia Controller | Unplug, HID fault, or wrong gamepad | Stuck setpoint or unauthorized control | 4 | 3 | 1 | **12** | GUID allowlist, `_detach()` zeroing, immediate `"\nS\n"`, no auto-rearm (`v0.3.1` verified `[EVIDENCE]`) | Keyboard E-stop; Brain WD; `X` button | **Very Low** |
| **FMEA-13** | Power / Thermal | Battery sag, USB-only power, VEXos brownout, or motor overheat (`REV-06`, `R3-09`, `R3-10`) | Nuisance trips, brownout reset, or thermal damage | 4 | 3 | 2 | **24** | **`C-6`, `C3-09`:** `>= 6600 mV` arm gate, `3× < 6000 mV` runtime trip (`low_batt_streak` reset on stop/arm), `55 °C`/`50 °C` thermal cutoff (`[HYPOTHESIS]`), auto `M\n` on `ERR HW_FAULT` | Pre-test battery `>= 80%` / `>= 7.4 V`; touch-temp checks | **Low–Med** *(pending `HW-Q6`/`Q7`)* |
| **FMEA-14** | Brain Button / Audio | Unverified `buttonCheck` or blocking `play_sound()` (`REV-12`) | Crashes or blocks supervisor/WD | 4 | 3 | 2 | **24** | **`C-12`:** Strictly prohibit `buttonCheck` & `play_sound()` in Phase 4 MVP (AST verified) | Brain hardware `X` button + battery pull | **Low** |
| **FMEA-15** | Host Serial TX / Framing | `tcdrain()`/`IXON` hang, partial-write swallowing `"S\n"`, or multi-CDC wrong port (`REV-03`, `R3-02`, `R3-10`) | Frozen host E-stop, swallowed `S\n`, or wrong port opened | 5 | 2 | 3 | **30** | **`C-3`, `C3-02`, `C3-10`:** `ioreg` VID/PID port binding, `IXON=0/IXOFF=0`, no `tcdrain()`, `<= 50 ms` TX cap, `"\nS\n"` E-stop flush | Brain `<= 275 ms` WD; Brain `X` button | **Low** *(pending `T4D-009`)* |
| **FMEA-16** | Host OS / Operator | `SIGTSTP`, `SIGHUP`, App Nap/sleep, VS Code port capture (`REV-09`) | Host suspends mid-drive or port contention | 4 | 3 | 2 | **24** | **`C-9`:** Trap `SIGHUP`/`SIGTSTP` → clean `shutdown()`; `lsof` guard; checklist mandates `caffeinate -d -i` & VS Code closed | Brain `<= 275 ms` WD; Brain `X` button | **Low** |
| **FMEA-17** | Smart Motor Power-Cycle *(NEW)* | Unplugging & replugging a Smart Motor resets its MSP430 to `100%` torque / `COAST` (`R3-03`) | Replugged motor silently exceeds Stage 4 `40%` torque cap | 4 | 3 | 4 | **48** | **`C3-03`:** Re-apply `DrivetrainHAL.configure_all()` (`set_max_torque`, `set_stopping`, `stop(BRAKE)`) on **every successful `A <seq>` re-arm** | Stage 4 speed cap `<= 30%`; arena; spotter | **Low** *(pending `HW-Q5`)* |

---

## 4. Safety Acceptance Criteria (SAC-01 through SAC-18 — Rev 2.1)

Every safety requirement maps to a measurable acceptance criterion and explicit verification test(s) in `PHASE4D Rev 2.1`:

| Criterion ID | Requirement | Quantitative Pass Threshold | Verification Tests (`PHASE4D Rev 2.1`) |
|---|---|---|---|
| **SAC-01** | **Dual-End Disarmed Startup** | Host (`INIT_DISARMED`) AND Brain (`BOOT`) boot in `SAFE_STOP`; `0` motor rotation; `D` rejected (`ERR NOT_ARMED`) before `A <seq>`. | `T4D-005`, `T4D-013`, `T4D-014` |
| **SAC-02** | **Single-Threaded Ownership & `C3-01` Batch Rule** | Zero `Motor`/`state`/`watchdog`/`stdout` access in `rx_loop`; ring overflow → `SAFE_STOP("RX_OVERFLOW")`; batch `"S"` triggers immediate `stop_all(BRAKE)` before parsing, FIFO up to `"S"` (`0` spurious `ERR` on `[D, S]`), rejects post-`"S"` `A`/`D` (`[A, S]` & `[S, A]` end in `SAFE_STOP`). | `T4D-005` (incl. AST), `T4D-008` |
| **SAC-03** | **Watchdog Motor Stop Latency & Timer Safety (`C-7`)** | On `SIGKILL`, USB unplug, malformed flood, or invalid negative timer delta, motors command `stop(BRAKE)` within **`250–275 ms`** (`250–265 ms` nominal at `10–15 ms` tick); invalid negative delta trips `TIMER_FAULT`. | `T4D-005`, `T4D-013`, `T4D-018`, `T4D-025`, `T4D-029`, `T4D-032` |
| **SAC-04** | **E-Stop Latency & Recovery Framing (`C-3`, `C3-02`)** | Stadia `B`, `Stadia`, or keyboard E-stop sends `"\nS\n"` (`<= 50 ms` TX, no `tcdrain()`) and halts spinning motors (`BRAKE`) within **`<= 60 ms`** end-to-end (JSON RTT `<= 60 ms` + 60 fps video halt confirmation), even immediately after a partial prior frame. | `T4D-002b`, `T4D-009`, `T4D-017`, `T4D-028`, `T4D-032` |
| **SAC-05** | **Explicit Re-Arm, `_cfg_verified`, & Motor Re-Config (`C-5`, `C-6`, `C3-03`, `C3-04`)** | Re-arm rejected if sticks `> 0.08`, held `Menu`, controller disconnected, `_cfg_verified` fails `1.1-motor`/`MOTOR`, any motor `installed()==False`, `batt_mv < 6600 mV`, or `temp > 50/55 °C` (host auto-queries `M\n` on `ERR HW_FAULT`). Every successful `A <seq>` re-applies `configure_all()` (`set_max_torque`, `set_stopping`) & resets `low_batt_streak = 0`. | `T4D-003`, `T4D-004`, `T4D-005`, `T4D-011`, `T4D-014`, `T4D-024`, `T4D-030` |
| **SAC-06** | **Mid-Session Brain Reset Containment (`C-5`, `C3-04`)** | Brain restart mid-`READY` or mid-`ACTIVE` causes `0` motor rotation; Brain boots `SAFE_STOP("BOOT")` emitting `EVT READY`; host forces `SAFE_STOP("BRAIN_RESET")`, sets `_cfg_verified = False`, and requires fresh `P\n` + `C\n` + Menu `A <seq>`. | `T4D-003`, `T4D-021` |
| **SAC-07a** | **Software Motor-Disconnect Reaction (`C-8`, `C3-06`, `AUD-R2-04`)** | From first supervisor tick where `m.installed() == False` to `stop_all(COAST)` execution: **`<= 1` supervisor tick** (`<= 15 ms` per-tick if `N * t_inst_us <= 600 µs`; `<= 50 ms` at `20 Hz` fallback), measured via Brain timestamps, with edge-triggered `EVT MOTOR_FAULT` (`0` stdout flood in `SAFE_STOP`). | `T4D-005`, `T4D-007`, `T4D-024` |
| **SAC-07b** | **Physical Motor-Disconnect Containment (`C3-06`, `[HYPOTHESIS]`)** | Total time from physical motor-cable unplug to `stop_all(COAST)` (`t_vexos_unplug_detect + t_sw`): **`<= 300 ms`** upper bound (recording empirical `t_vexos_unplug_detect`), with 60 fps video confirming remaining wheel stops without sustained single-side spin. | `T4D-024` |
| **SAC-08** | **Per-Side Zero-Command Stopping (`C3-05`)** | Both `(0, 0)` AND single-side zero (`(+30, 0)`, `(0, -30)`) invoke `stop_side(..., BRAKE)` (NEVER `spin(..., 0, PERCENT)`), halting zeroed wheel(s) cleanly with zero creep/buzz. | `T4D-005`, `T4D-016`, `T4D-023` |
| **SAC-09** | **Asymmetric `dt_ms` Slew & Stop Bypass (`AUD-R2-02`, `C3-08`)** | Acceleration away from `0` uses `dt_ms`-based `200%/s`; deceleration toward `0` (including braking half of reversals) runs at `>= 800%/s` (`<= 125 ms` from `100%` to `0%`); E-stop, WD, `D 0 0`, and faults bypass slew with **`0` extra ticks**. | `T4D-005`, `T4D-017`, `T4D-023`, `T4D-031` |
| **SAC-10** | **Exact `300 ms` Host `ACK_TIMEOUT` (`C-10`, `C3-04`)** | Initialized on `READY -> ACTIVE` (`0` false trip after `10 s` `READY` hold); reset by `< 300 ms` matched `OK D`; `>= 300 ms` silence in `ACTIVE` forces `SAFE_STOP("ACK_TIMEOUT")`, sets `_cfg_verified = False`, sends fire-and-forget `"\nS\n"` (`<= 50 ms`), and sends `0` further `D` frames; verified in Stage 0 AND live Stage 1. | `T4D-002`, `T4D-009b` |
| **SAC-11** | **Real-Time `30.0 Hz` (Gated `40.0 Hz`) Headroom & Memory Stability (`C-2`, `C-7`)** | Default `30.0 Hz` achieves `100.0%` ACK delivery, `0` errors, `0` RX FIFO drops, `0` `rx_ring_drops`, `0` unintended WD trips, bounded `max_tick_ms`, and stable `gc_min_free_bytes` over `>= 60 s` (Stages 1–3) and `5 min` (Stage 5). `40.0 Hz` unlocked ONLY after passing identical `>= 60 s` live-motor gate (`P95 RTT < 25 ms`, `max_inflight <= 2`). | `T4D-008`, `T4D-019`, `T4D-025`, `T4D-033` |
| **SAC-12** | **Exception Fail-Safe Verification (`C-1`, `AUD-R2-08`)** | Injected `rx_loop` exception (`rx_fault_flag`) and `main()` exception (`finally: stop_all(COAST)`) halt spinning motor (`0` continued spin); separate Stage 2 no-`finally` throwaway probe records raw VEXos post-crash motor behavior (`HW-Q9`). | `T4D-005`, `T4D-020` |
| **SAC-13** | **Independent Physical Stop (`Brain X` Button)** | Pressing Brain hardware `X` button while motor spins at `50%` halts motor immediately and terminates Brain program cleanly. | `T4D-020` |
| **SAC-14** | **Polarity, Velocity Units & Channel Mapping (`R3-11`)** | Single motor at `25%` spins `30 ± 5 RPM` (`MSTAT` & 60 fps flag count `25–35 RPM`); elevated chassis forward/reverse/left/right directions match canonical sign convention. | `T4D-015`, `T4D-022`, `T4D-027` |
| **SAC-15** | **Quantitative Floor Stopping Distance & Stability (`R3-11`)** | Stage 4 (`<= 30%` speed, `<= 40%` torque): E-stop & WD stopping distance `<= 15 cm`, `>= 0.50 m` wall clearance, `0` tip-over. Stage 5 (`50%`/`75%`/`100%`): `d_stop <= d_arena_radius - 0.50 m`, `0` chassis tip-over/wheel-lift. | `T4D-028`, `T4D-029`, `T4D-031`, `T4D-032` |
| **SAC-16** | **Legacy Safety Invariants & Signal Safety (`C-9`, `C3-07`)** | Immutable `v0.3.1` passes `57/57` (`18/18` SHA-256); ported `v0.4.0` regression suite preserves all 57 safety scenarios (`0` regressions); `SIGINT`/`SIGTERM`/`SIGHUP`/`SIGTSTP` invoke clean single-`"\nS\n"` `shutdown()`. | `T4D-001`, `T4D-006`, `T4D-030`, `T4D-034` |
| **SAC-17** | **Non-Blocking Host Serial TX & `ioreg` Port Binding (`C-3`, `C3-02`, `C3-10`)** | `find_iq2_user_port()` binds `VID 0x2888/PID 0x0200` `IOCalloutDevice` nodes (ignores unrelated USB CDC devices); `IXON=0/IXOFF=0`; zero `tcdrain()`; `<= 50 ms` TX timeout; `0` hang on `0x13`; `"\nS\n"` recovers after partial frame; `100%` TX & shutdown integrity over `60 s`. | `T4D-002b`, `T4D-009` |
| **SAC-18** | **Proportional Speed Scaling, Debounced Battery & Thermal Cutoff (`C-4`, `C-6`, `AUD-R2-05`, `C3-09`)** | `scale_speed_pct()` preserves L:R ratios symmetrically (`OK D` echoes scaled values); runtime `BATT_LOW` trips only on `3×` consecutive `5 Hz` `< 6000 mV` (`low_batt_streak` resets on `>= 6000 mV`, stop, and arm) and requires `>= 6600 mV` + `A <seq>`; mocked `OVER_TEMP` (`56 °C`) trips `COAST` and requires `<= 50 °C` + `A <seq>`; zero `play_sound()` calls (`C-12`). | `T4D-005`, `T4D-011`, `T4D-012`, `T4D-023`, `T4D-026`, `T4D-027` |

---

## 5. Outstanding Safety Risks Register (Rev 2.1)

| Risk ID | Description | Likelihood | Impact | Current Disposition / Verification Gate |
|---|---|---|---|---|
| **RISK-01** | **USB-C Tether Snag / Laptop Pull:** Tethered floor driving couples moving robot to MacBook. | Medium | High | Mitigated operationally by floor arena (`<= 0.75 × tether`), chassis strain relief, weighted anchor, spotter tether handler, and stepped speed caps. |
| **RISK-02** | **No Hardware WDT Exposed to IQ2 MicroPython:** Unrecoverable C-level VM lockup in `main()` bypasses software watchdog. | Low | High | Mitigated by Brain hardware `X` button, battery pull, arena barriers, and Stage 1–3 endurance/jitter verification. |
| **RISK-03** | **Unverified IQ2 Concurrency & API Timing (`HW-Q1`, `HW-Q2`):** Concurrent `stdin`/`stdout` across 2 VEX `Thread`s, `readline(65)` idle spin, `Motor` µs costs, and `~6.3 ms` LCD jitter are `[HYPOTHESIS]`. | Medium | High | Mitigated in design by `30.0 Hz` default (`C-2`); empirically gated in Stage 1 (`T4D-007`, `T4D-008`) & Stage 2 (`T4D-019`) before chassis tests. |
| **RISK-04** | **VEXos Raw-Crash Motor Behavior (`HW-Q9`):** Unverified whether VEXos cuts motor power if Python exits without `finally`. | Low | High | Mandatory Stage 2 throwaway no-`finally` single-motor probe (`T4D-020c`). |
| **RISK-05** | **Non-Motor Sensor on Motor Port (`HW-Q4`) & VEXos Disconnect Latency (`HW-Q3`):** Both `installed()` behaviors are `[HYPOTHESIS]`. | Low | Medium | Mandatory Stage 1 probe (`T4D-010`), Stage 3 unplug measurement (`T4D-024`), and pre-test physical wiring trace. |
| **RISK-06** | **Uncalibrated Battery/Thermal Thresholds (`HW-Q6`, `HW-Q7`):** `6600/6000 mV` vs. VEXos brownout floor and `Motor.temperature()` Celsius fidelity are `[HYPOTHESIS]`. | Low–Med | Medium | Mandatory Stage 1 (`T4D-011`), Stage 2 (`T4D-019`), and Stage 3 (`T4D-026`) empirical measurements; thresholds never altered silently without human approval. |

---

*End of Phase 4B Safety Requirements & FMEA (`VEXBRIDGE-P4B-SAFE-001 Rev 2.1`). Planning and design consolidation only; zero source code or hardware modified.*
