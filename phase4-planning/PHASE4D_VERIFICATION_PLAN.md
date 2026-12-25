# VEXBridge Phase 4D — Staged Physical Verification Plan

**Document ID:** `VEXBRIDGE-P4D-VER-001`  
**Revision:** **`Rev 2.1`** *(Consolidated Post-Audit & Third-Pass Review Verification Plan — Incorporating `C-1`..`C-12`, `AUD-R2-01`..`08`, and `C3-01`..`C3-10`)*  
**Status:** Consolidated Verification Plan Only (NO tests executed; implementation and testing require explicit human approval)  
**Target Release Candidate:** VEXBridge `v0.4.0-rc1` (Default `30.0 Hz`, Gated `40.0 Hz`)  
**Baseline Preserved Unmodified:** `release/vexbridge-0.3.0-rc1/` (`16/16` SHA-256), `release/vexbridge-0.3.1/` (`18/18` SHA-256), Slot 7 `brain_protocol.py`  
**Date:** 2026-12-23  

---

## Revision History

| Revision | Date | Summary of Changes | Review Basis |
|---|---|---|---|
| `Rev 1.0` | 2026-12-23 | Initial 6-stage verification plan (`T4D-001`..`T4D-034`), hardware inventory, physical safeguards, abort criteria, rollback plan. | Phase 4D Initial Planning |
| `Rev 2.0` | 2026-12-23 | Integrated Phase 4C corrections (`C-1`..`C-12`), `30.0 Hz` default rate, Stage 0 `T4D-002b`, `18/18` SAC exit gates. | `PHASE4C_INDEPENDENT_REVIEW.md` |
| **`Rev 2.1`** | **2026-12-23** | **Consolidated all Audit-2 (`AUD-R2-01`..`08`) and Third-Pass (`R3-01`..`R3-11` / `C3-01`..`C3-10`) verification updates:** (1) Tagged every single test explicitly by **Execution Domain** (`Host-Only`, `Mocked Brain`, `Physical Brain (Zero Motors)`, `Physical Robot (Supervised)`) and added §1.1 explicitly listing tests requiring supervised physical hardware; (2) Resolved `T4D-001` legacy compatibility (`v0.3.1` immutable `57/57` + ported `v0.4.0` 57-case suite with `placeholder_mode=True` / `PYTHONPATH=host`, `C3-07`); (3) Added `"\nS\n"` partial-write recovery & `ioreg` multi-CDC tests (`T4D-002b`, `T4D-009`, `C3-02`, `C3-10`); (4) Added live Stage 1 `ACK_TIMEOUT` test (`T4D-009b`, `R3-11`); (5) Expanded `T4D-005` for `C3-01` batch `[D,S]`/`[A,S]`/`[S,A]`, `C3-03` `configure_all()`, `C3-05` per-side zero, `C3-08` asymmetric `dt_ms` slew, `AUD-R2-04` edge-triggered `EVT`, and `AUD-R2-05` mocked `OVER_TEMP` (`56 °C`/`50 °C`); (6) Added `readline(65)` spin & concurrent `stdin`/`stdout` check (`T4D-008`), empty-port `Motor()` check (`T4D-007`), `Motor.temperature()` fidelity check (`T4D-019`); (7) Clarified observability boundaries for `T4D-013` (`AUD-R2-07`), `T4D-020a/b/c` throwaway crash script (`AUD-R2-08`), and `T4D-024` split `SAC-07a`/`SAC-07b` (`AUD-R2-06`, `C3-06`); (8) Added quantitative pass tolerances on `T4D-015` (`30 ± 5 RPM`) and Stage 5 `T4D-031`/`T4D-032` (`d_stop <= d_arena_radius - 0.50 m`, `R3-11`). | `PHASE4_REVISION_AUDIT.md`, `PHASE4_THIRD_PASS_REVIEW.md` |

---

## Provenance & Verification Legend

- **`[DOC]`** — Official VEX Robotics documentation (`api.vex.com/iq2/home/python`, `kb.vex.com`) and `IQ2_1_0_0_21/vexiq2/stubs/vex.py`.
- **`[EVIDENCE]`** — Verified project results from VEXBridge Phases 1–3F.
- **`[HYPOTHESIS]`** — Unverified VEXos/IQ2 runtime behavior, proposed threshold, or physical robot dynamics that this plan is specifically designed to empirically measure.

---

## 1. Staged Verification Strategy & Execution Domains

Verification progresses through **six strictly gated stages** spanning four explicitly labeled **Execution Domains**:

1. **`Host-Only`** — Pure macOS Python tests against host modules with zero Brain/controller hardware.
2. **`Mocked Brain`** — Host-executed unit tests exercising Brain `BrainController`, `SpscLineRing`, and mocked `DrivetrainHAL` logic (zero hardware).
3. **`Physical Brain (Zero Motors)`** — Real VEX IQ Gen 2 Brain connected via USB-C + battery on a bench with **ZERO Smart Motors connected** (resolves `[HYPOTHESIS]` IQ2 runtime/API/serial/battery questions before energizing any actuator).
4. **`Physical Robot (Supervised)`** — Live Smart Motor / chassis testing under mandatory Tier 4 physical safeguards (tape flag / elevation blocks / floor containment arena + spotter).

```mermaid
flowchart TD
    S0["Stage 0: Host-Only & Mocked Brain<br/>(Zero Hardware — Mac Only)<br/>T4D-001..T4D-006"]
    S1["Stage 1: Physical Brain (Zero Motors)<br/>(IQ2 Brain Only — Dedicated Test Slot)<br/>T4D-007..T4D-013 + T4D-009b"]
    S2["Stage 2: Single-Motor Bench (Supervised)<br/>(1 Unloaded Motor, Bare Shaft Tape Flag, 30 Hz)<br/>T4D-014..T4D-021"]
    S3["Stage 3: Elevated Drivetrain (Supervised)<br/>(Chassis on Non-Slip Blocks — Wheels Off Surface)<br/>T4D-022..T4D-026"]
    S4["Stage 4: Constrained Floor (Supervised)<br/>(Arena <=0.75x Tether, 30 Hz, Speed<=30%, Torque<=40%)<br/>T4D-027..T4D-030"]
    S5["Stage 5: Full-Envelope Floor (Supervised)<br/>(Stepped 50% -> 75% -> 100%, 5-min Endurance)<br/>T4D-031..T4D-034"]

    S0 -->|Gate G0->G1| S1
    S1 -->|Gate G1->G2| S2
    S2 -->|Gate G2->G3| S3
    S3 -->|Gate G3->G4| S4
    S4 -->|Gate G4->G5| S5
```

### 1.1 Tests Requiring Supervised Physical Hardware Setup (Cannot Be Safely or Meaningfully Simulated)

The following verification objectives **cannot be proven by Stage 0 software mocks** and **cannot be executed safely without the mandatory supervised physical safeguards in §3**:

- **Stage 1 (`T4D-007`..`T4D-013`, `T4D-009b` — Bench Hardware Required, Zero Motors):** Actual `IQ2_1_0_0_21` concurrent `stdin`/`stdout` behavior, `readline(65)` idle spin, `Motor` API µs latency, `IXON=0`/no-`tcdrain()` USB CDC integrity, non-motor sensor `installed()`, USB-only vs. battery `voltage(MV)`, and Brain timer bit-width.
- **Stage 2 (`T4D-014`..`T4D-021` — Supervised Bench with Unloaded Single Motor & Tape Flag):** Real `PERCENT` vs `RPM` rotation speed, `BRAKE` vs `COAST` shaft halt, Smart Motor replug `set_max_torque()` persistence, `Motor.temperature()` fidelity, `Brain X` button hardware stop, and VEXos raw uncaught-crash (`T4D-020c`) motor behavior.
- **Stage 3 (`T4D-022`..`T4D-026` — Supervised Elevated Chassis on Non-Slip Blocks):** Physical L/R wiring polarity, proportional wheel RPM ratios, physical Smart Port disconnect latency (`t_vexos_unplug_detect`), live multi-motor `30/40 Hz` transport headroom, and rapid-reversal battery voltage sag.
- **Stages 4–5 (`T4D-027`..`T4D-034` — Two-Person Supervised Flat-Floor Containment Arena):** Real floor stopping distances, chassis pitch/tip-over stability under `BRAKE`, USB-C tether slack management, and sustained thermal/endurance behavior under real drivetrain load.

---

## 2. Required Hardware Inventory

| Item | Exact Requirement / Verified Spec | Stage Needed | Notes |
|---|---|---|---|
| **Host Computer** | macOS (Apple Silicon / arm64), Python `3.13.5`, clean venv with `pygame==2.6.1` (`SDL 2.28.4`) `[EVIDENCE]` | Stage 0–5 | AC power or `>50%`; launch via `caffeinate -d -i` (`C-9`). |
| **Game Controller** | Wired `Google LLC — Stadia Controller rev. A` (`VID 0x18D1 / PID 0x9400`, GUID `030068bad11800000094000000016800`) + USB-C data cable `[EVIDENCE]` | Stage 2–5 | Bluetooth strictly prohibited. |
| **Robot Brain** | VEX IQ 2nd Gen Brain (`VEXOS_IQ2_1_0_9_0`, Python VM `IQ2_1_0_0_21`) `[EVIDENCE]` | Stage 1–5 | Deploy Phase 4 firmware to a **dedicated empty non-Slot-7 slot**; preserve Slot 7 `brain_protocol.py` as instant rollback! |
| **USB-C Serial Tether** | Known-good USB-C data cable (`>= 2.0–3.0 m` flexible for Stages 4–5; short bench cable for Stages 1–3) | Stage 1–5 | Chassis strain-relief tie + weighted desk cable anchor for Stages 4–5. |
| **IQ Robot Battery (Gen 2)** | 7.2 V, 2,000 mAh Li-ion IQ2 Battery `[DOC]`, charged `>= 80%` (`>= 7.4 V`) before floor tests (optional partially discharged pack for `T4D-011` calibration) | Stage 1–5 | Required for motor power `[DOC]` and USB-unplug watchdog tests `[EVIDENCE]`. |
| **VEX IQ Smart Motors** | 1 spare unloaded Smart Motor (Stage 2) + target 2- or 4-motor chassis (Stages 3–5) `[DOC]` | Stage 2–5 | Updated via VEXos Utility "Update All Components" (`C-11`). |
| **Optional Test IQ Sensor** | 1 non-motor IQ Smart Sensor (e.g., Distance / Optical / Bumper) | Stage 1 | Used ONLY in `T4D-010` (`HW-Q4`). |
| **Physical Safeguard Kit** | Bright tape flag on bare shaft (Stage 2); rigid non-slip elevation blocks (Stage 3); flat-floor soft-walled containment arena (`<= 0.75 × tether`); ruler (`1 cm` resolution); 60 fps camera | Stage 2–5 | Mandatory prior to energizing any motor. |

---

## 3. Required Physical Safeguards & Operational Roles

1. **Two-Person Supervision (Recommended Stage 3; Mandatory Stages 4–5):**
   - **Operator:** Holds Stadia Controller, watches robot + Mac HUD, keeps finger ready on `B` and keyboard `Space`.
   - **Safety Spotter:** Manages USB-C tether slack outside robot path, maintains clear reach to Brain hardware **`X` (Stop Program) button** `[DOC]` and **battery eject latch**, holds unconditional authority to call **"STOP / ABORT"**.
2. **Mechanical Isolation (Stages 2–3):** Bare motor shaft with tape flag only (Stage 2); chassis secured on non-slip elevation blocks with wheels `>= 2 cm` clear of workbench (Stage 3).
3. **Containment Arena & Tether Discipline (Stages 4–5):** Flat level **floor** (never tabletop), soft barrier perimeter with radius **`<= 0.75 × usable tether length`**, chassis strain relief + weighted desk anchor, and `>= 0.50 m` stopping buffer from walls.
4. **Pinch, Hair & Clothing Clearance:** `>= 15 cm` clearance whenever Brain is `READY` or `ACTIVE`; never touch wheels until Brain LCD reads `SAFE_STOP` AND wheels are stationary (or Brain `X` button pressed).

---

## 4. Pre-Test Inspection Checklist (Mandatory Before Every Physical Session)

- [ ] **Immutable Baselines Intact:** `shasum -a 256 -c VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256` (`16/16 OK`), `VEXBRIDGE_v0.3.1_MANIFEST.sha256` (`18/18 OK`), Slot 7 `brain_protocol.py` unmodified.
- [ ] **VS Code Closed & Port Uncontested (`C-9`):** Close VS Code completely (`PHASE1_RESULTS.md` §5.1 `[EVIDENCE]`). Verify `lsof /dev/tty.usbmodem* /dev/cu.usbmodem*` returns empty.
- [ ] **macOS Power/Sleep Guard (`C-9`):** Mac on AC or `>50%`, launched under `caffeinate -d -i`, screen saver disabled, terminal foregrounded.
- [ ] **Brain & Smart Motor Firmware Alignment (`C-11`):** Brain on `VEXOS_IQ2_1_0_9_0` / `IQ2_1_0_0_21`; VEXos Utility **"Update All Components"** executed with all drivetrain motors connected.
- [ ] **Battery Charge & Seating (`C-6`):** Battery `>= 80%` / `>= 7.4 V` on Brain dashboard; latch fully seated.
- [ ] **Physical Wiring & Config Audit:** Physically trace every Smart Cable to exact `Ports.PORTx`; verify click-lock seating; confirm `DRIVETRAIN_CONFIG` matches target chassis (`HW-Q11`) and stage caps.
- [ ] **Physical Safeguards & Stadia Verified:** Tape flag / elevation blocks / floor arena + tether + spotter ready; wired Stadia Controller (`GUID 030068ba...`) smooth and centered.

---

## 5. Test Environment & Instrumentation

- **Host Telemetry Capture:** Every run writes a unique timestamped JSON (`vexbridge_<UTC>_<8hex>.json`, `AUD-5` `[EVIDENCE]`) containing `CFG`, `MSTAT`, `tx_ms`, `rtt_ms`, `brain_proc_us`, `max_inflight_depth`, `transitions`, `estop_rtt_ms`, `arm_rtt_ms`, and `bench_checks`.
- **Brain-Side Instrumentation (Stages 1–3):** Logs `t_spin_us`, `t_stop_us`, `t_inst_us`, `t_telem_us`, `t_batt_us`, `t_lcd_us`, `max_tick_ms`, `rx_ring_max_depth`, `rx_ring_drops`, `gc_min_free_bytes`, `gc_pause_max_us`, `t_sw_fault_react_ms`, `last_wd_ms`, `batt_mv`, `max_cur_ma`, and `max_temp_c`.
- **External Physical Instrumentation (Stages 2–5):** 60 fps camera framing both motor/robot and Brain LCD/operator E-stop/cable pull (`±16.7 ms` quantization — used for visual halt & physical unplug confirmation, NOT sub-16 ms timing!), plus floor tape markers & `1 cm` ruler.

---

## 6. Master Verification Test Matrix (`T4D-001`..`T4D-034` + `T4D-002b`, `T4D-009b`)

### Stage 0 — Automated Software Verification (Zero Hardware)

| Test ID | Execution Domain | Supervised HW Needed? | Test Case | Linked SAC / Ref | Measurable Pass Criteria & Evidence |
|---|---|---|---|---|---|
| **T4D-001** | `Host-Only` | No | (a) Verify immutable `release/vexbridge-0.3.1/` passes `57/57` in clean venv; (b) Run ported `v0.4.0` 57-case regression suite (`PYTHONPATH=host`, legacy mocks using `placeholder_mode=True` / `allow_40hz=True`) from `/tmp` | `SAC-16`, `C3-07` | (a) `57/57 PASS` & `18/18` SHA-256 OK on `v0.3.1`; (b) `57/57 PASS` (`0` regressions) on ported `v0.4.0` suite |
| **T4D-002** | `Host-Only` | No | Exact `300 ms` host `ACK_TIMEOUT` matrix: (a) `10 s` `READY` hold → `READY->ACTIVE` Tick 1; (b) delayed ACKs (`150 ms < 300 ms`); (c) missing ACKs (`>= 300 ms`); (d) re-entry into `ACTIVE` after E-stop + re-arm | `SAC-10`, `C-10`, `C3-04` | (a) `0` false trips on Tick 1; (b) `150 ms` ACK resets timer; (c) `>= 300 ms` forces `SAFE_STOP("ACK_TIMEOUT")`, sets `_cfg_verified=False`, sends fire-and-forget `"\nS\n"` (`<= 50 ms`, no `500 ms` wait), `0` further `D`; (d) re-entry resets deadline cleanly |
| **T4D-002b** | `Host-Only` | No | Non-blocking serial TX, `"\nS\n"` recovery framing, & `ioreg` port binding: (a) `IXON=0/IXOFF=0` & zero `tcdrain()`; (b) `BlockingIOError` stall raises `TimeoutError` within `<= 60 ms`; (c) `0x13` RX byte causes `0` stall; (d) `estop()` emits `"\nS\n"`; (e) `find_iq2_user_port()` ignores unrelated `/dev/cu.usbmodem*` device & refuses IQ2 Comm port | `SAC-04`, `SAC-17`, `C-3`, `C3-02`, `C3-10` | `100%` sub-cases PASS in `test_phase4_host.py` JSON |
| **T4D-003** | `Host-Only` | No | Host reboot/fault handling (`EVT READY SAFE_STOP <boot_id>`, `EVT MOTOR_FAULT <reason>`, `ERR NOT_ARMED`, `ERR HW_FAULT`) in both `READY` & `ACTIVE` | `SAC-05`, `SAC-06`, `C-5`, `C3-04`, `C3-09` | Immediately forces `SAFE_STOP`, clears `_pending_drives`, sets `_cfg_verified=False` (on `EVT READY`/`ERR NOT_ARMED`), `0` `D` sent; fresh Menu re-runs `P\n`+`C\n` before `A <seq>`; `ERR HW_FAULT` triggers `1` auto `M\n` query |
| **T4D-004** | `Host-Only` | No | Host `_cfg_verified` pre-arm gate (`ERR MALFORMED`, wrong `proto_ver`, `mode=PLACEHOLDER`, valid `1.1-motor/MOTOR`) | `SAC-05`, `C-5`, `C3-04` | Refuses arming (`SAFE_STOP("PROTO_MISMATCH")`) on all mismatched/legacy replies; sets `_cfg_verified=True` & arms only on exact `1.1-motor` + `MOTOR` |
| **T4D-005** | `Mocked Brain` | No | Complete mocked `BrainController` + `SpscLineRing` + `DrivetrainHAL` unit suite: (a) boots `SAFE_STOP("BOOT")`; (b) ring overflow → `RX_OVERFLOW`; (c) `C3-01` batch `[D 80 80 100, S]` (`0` motor spin, `0` spurious `ERR`), `[A 50, S]` → `SAFE_STOP`, `[S, A 50]` → `ERR ESTOP_PREEMPT`; (d) `rx_fault_flag` → `RX_FAULT`; (e) `C3-03` `configure_all()` invoked on `INIT` & every `A <seq>`; (f) `C-4` proportional scaling (`(+100,+100)`, `(-100,-100)`, `(+100,-100)`, `(+100,+40)->(+30,+12)`, `(-80,-40)->(-24,-12)`) & `OK D` scaled echo (`AUD-R2-03`); (g) `C3-05` per-side zero `(+30, 0)` → `right.stop(BRAKE)`; (h) `C3-08` asymmetric `dt_ms` slew (`200%/s` accel, `>=800%/s` decel, `0`-tick stop bypass); (i) `C-6` battery `6600 mV` arm gate, `3× < 6000 mV` debounce, `low_batt_streak` reset on `>=6000 mV`/stop/arm, `>=6600 mV` recovery; (j) `AUD-R2-05` mocked `OVER_TEMP` (`56 °C` trip → `COAST`, rejected until `<= 50 °C` + `A <seq>`); (k) `AUD-R2-04` edge-triggered `EVT MOTOR_FAULT` (`1` line per edge, `0` `100 Hz` spam); (l) `C-7` synthetic timer wraparound & invalid negative delta (`-1`, `-272`, `-10000 ms`) → `TIMER_FAULT`; (m) static AST audit: zero `Motor`/`state`/`watchdog`/`stdout` in `rx_loop`, zero `play_sound`/`buttonCheck`, explicit `PERCENT` & `BRAKE`/`COAST` | `SAC-01`, `02`, `03`, `05`, `07a`, `08`, `09`, `12`, `18` | `100%` sub-cases PASS in `test_phase4_host.py` JSON |
| **T4D-006** | `Host-Only` | No | Host POSIX signals (`SIGINT`, `SIGTERM`, `SIGHUP`, `SIGTSTP`) | `SAC-16`, `C-9` | All 4 signals trigger clean idempotent `shutdown()` sending exactly `1` `"\nS\n"` without suspending process |

### Stage 1 — Physical Brain-Only Probes (IQ2 Brain on USB+Battery, ZERO Motors Connected)

| Test ID | Execution Domain | Supervised HW Needed? | Test Case | Linked SAC / HW-Q | Measurable Pass Criteria & Evidence |
|---|---|---|---|---|---|
| **T4D-007** | `Physical Brain (Zero Motors)` | Bench only (no motors) | Empty-port `Motor()` constructor & µs timing probe (`Motor()`, `spin`, `stop`, `installed`, `current`, `temperature`, `velocity`, `set_max_torque`, `battery.voltage`, 1-row `screen.print`) | `SAC-07a`, `HW-Q2`, `C-2`, `C-8`, `C3-10` | Record exact µs per API call; confirm empty-port `Motor()` does not crash; select per-tick `installed()` if `N * t_inst_us <= 600 µs` (else `20 Hz` fallback) |
| **T4D-008** | `Physical Brain (Zero Motors)` | Bench only (no motors) | SPSC ring + single-threaded `main()` (`10 ms` vs `15 ms` tick) + concurrent `stdin`/`stdout` + `readline(65)` idle spin check (`60 s` each at `30.0 Hz` & `40.0 Hz`) | `SAC-02`, `SAC-11`, `HW-Q1`, `HW-Q2`, `C-1`, `C-7` | `100.0%` ACK delivery, `0` deadlocks/stalls, `0` RX FIFO drops, `0` `rx_ring_drops`, `0` errors; log mean/P95/max RTT, `max_tick_ms` (incl. LCD ticks), `gc_min_free_bytes`, `gc_pause_max_us`, and whether idle `readline(65)` blocks or spins; lock optimal `main()` tick |
| **T4D-009** | `Physical Brain (Zero Motors)` | Bench only (no motors) | Live USB CDC `IXON=0/IXOFF=0` & no-`tcdrain()` integrity (`60 s` at `30/40 Hz`), Brain-echoed `0x13` non-hang, partial frame `"D 80 "` + `"\nS\n"` recovery, & `shutdown()` `OK S` | `SAC-04`, `SAC-17`, `HW-Q8`, `C-3`, `C3-02` | `100.0%` intact frames, `0` hang on `0x13`, partial `"D 80 "` + `"\nS\n"` yields `OK S SAFE_STOP`, `100%` `shutdown()` `OK S` |
| **T4D-009b** *(NEW)* | `Physical Brain (Zero Motors)` | Bench only (no motors) | Live USB CDC `300 ms` `ACK_TIMEOUT` test (Stage 1 diagnostic Brain suppresses `OK D` replies for `400 ms` during `ACTIVE`) | `SAC-10`, `R3-11`, `C3-04` | Host trips `SAFE_STOP("ACK_TIMEOUT")` at `300–340 ms`, clears `_cfg_verified=False`, sends fire-and-forget `"\nS\n"` (`<= 50 ms`), `0` further `D` frames; Brain independently enters `SAFE_STOP` |
| **T4D-010** | `Physical Brain (Zero Motors)` | Bench only (no motors) | `Motor.installed()` probe on empty port AND port with non-motor IQ Smart Sensor plugged in | `HW-Q4`, `RISK-05` | Empty port returns `False`; empirically document sensor-port return value (`True` vs `False`) |
| **T4D-011** | `Physical Brain (Zero Motors)` | Bench only (no motors) | Empirical `Brain.battery.voltage(MV)`, `capacity()`, and `Motor.installed()` on **USB-only (no battery)** vs. **charged battery** (and partially depleted pack if available), vs. `6600 mV` arm gate | `SAC-05`, `SAC-18`, `HW-Q7`, `C-6` | Document exact mV readings vs. Brain dashboard/multimeter; confirm `< 6600 mV` rejects `A <seq>` (`ERR HW_FAULT`) without silently editing thresholds |
| **T4D-012** | `Physical Brain (Zero Motors)` | Bench only (no motors) | Read-only standalone diagnostic inspection of `dir(brain)`, `buttonCheck`, & `play_sound()` µs latency (outside MVP) | `SAC-18`, `C-12` | Document findings for future `v0.5.0+`; confirm Phase 4 MVP contains zero `buttonCheck` or `play_sound()` calls |
| **T4D-013** | `Physical Brain (Zero Motors)` | Bench only (no motors) | Empirical timer bit-width & monotonicity probe (`brain.timer.system()`, `system_high_res()`), `SAFE_STOP("BOOT")` `D` rejection, & `ERR HW_FAULT` on missing motors | `SAC-01`, `SAC-03`, `HW-Q10`, `AUD-R2-07` | Document exact timer bit-width/monotonicity over `60 s+` (synthetic rollover tested in `T4D-005`); `D` rejected (`ERR NOT_ARMED`); `A <seq>` rejected (`ERR HW_FAULT`) |

### Stage 2 — Single-Motor Unloaded Bench Test (1 Smart Motor, Bare Shaft + Tape Flag, Default `30.0 Hz`)

| Test ID | Execution Domain | Supervised HW Needed? | Test Case | Linked SAC / HW-Q | Measurable Pass Criteria & Evidence |
|---|---|---|---|---|---|
| **T4D-014** | `Physical Robot (Supervised)` | **Yes** (bare shaft flag) | Boot disarm, `installed()`/`6600 mV` arm gate, & unplug → replug → `A <seq>` `configure_all()` torque-cap re-application | `SAC-01`, `SAC-05`, `HW-Q5`, `C3-03` | `0` shaft twitch on boot or `A <seq>`; `ERR HW_FAULT` + auto `M\n` when unplugged; after replug + `A <seq>`, torque cap remains enforced (`40%`) |
| **T4D-015** | `Physical Robot (Supervised)` | **Yes** (bare shaft flag) | Explicit `VelocityUnits.PERCENT` scaling & polarity (`reversed=False` vs `True`) at `25%` | `SAC-14`, `R3-11` | `MSTAT velocity(RPM)` within **`30 ± 5 RPM`** AND 60 fps tape-flag count **`25–35 RPM`**; `reversed=True` inverts shaft direction |
| **T4D-016** | `Physical Robot (Supervised)` | **Yes** (bare shaft flag) | `D 0 0` `stop(BRAKE)` vs `spin(0)` & `BRAKE` vs `COAST` shaft halt comparison | `SAC-08`, `HW-Q9` | `D 0 0` invokes `stop(BRAKE)`; shaft stops cleanly with zero creep/buzz |
| **T4D-017** | `Physical Robot (Supervised)` | **Yes** (bare shaft flag) | E-stop (`B`, `Stadia`, keyboard `Space`) during `50%` spin at `30.0 Hz` | `SAC-04`, `SAC-09` | Host JSON `estop_rtt_ms <= 60 ms` (proving Brain executed `stop_all(BRAKE)` before writing `OK S`); 60 fps video confirms immediate shaft halt with `0`-tick slew bypass |
| **T4D-018** | `Physical Robot (Supervised)` | **Yes** (bare shaft flag) | Watchdog stop on `SIGKILL`, physical USB unplug (battery installed), and malformed flood during `50%` spin | `SAC-03`, `SAC-09` | Brain `last_wd_ms` in **`250–275 ms`** (`250–265 ms` nominal); 60 fps video confirms prompt halt; stays `SAFE_STOP` on reconnect |
| **T4D-019** | `Physical Robot (Supervised)` | **Yes** (bare shaft flag) | Live spinning-motor API µs timing, `Motor.temperature()` fidelity check, & `60 s` endurance at **`30.0 Hz`** (plus optional `40.0 Hz` unlock check ONLY if `30.0 Hz` passes) | `SAC-11`, `HW-Q2`, `HW-Q6`, `C-2` | `30.0 Hz`: `100.0%` ACK, `0` errors/drops/WD; log live `Motor.temperature()` values; `40.0 Hz` eligible ONLY if `>= 60 s` live run passes with `0` errors & `P95 RTT < 25 ms` |
| **T4D-020** | `Physical Robot (Supervised)` | **Yes** (bare shaft flag) | Three sub-tests (`AUD-R2-08`): **(20a)** `Brain X` button during `50%` spin; **(20b)** injected `rx_loop` & `main()` exceptions in production firmware; **(20c)** separate throwaway no-`finally` script (`1 // 0`) during `50%` spin | `SAC-12`, `SAC-13`, `HW-Q9` | (20a) `X` halts motor immediately; (20b) `rx_fault_flag` & `finally: stop(COAST)` halt motor (`0` continued spin); (20c) empirically document VEXos raw-crash motor stop behavior on 60 fps video |
| **T4D-021** | `Physical Robot (Supervised)` | **Yes** (bare shaft flag) | Mid-session Brain program restart while host is `READY` and while host streams `ACTIVE` `D` frames | `SAC-06`, `C3-04` | `0` shaft rotation after restart; Brain boots `SAFE_STOP("BOOT")` emitting `EVT READY`; host forces `SAFE_STOP("BRAIN_RESET")`, clears `_cfg_verified=False` |

### Stage 3 — Elevated Drivetrain Bench Test (Full 2- or 4-Motor Chassis on Non-Slip Blocks, Wheels Off Surface, `30.0 Hz` Default)

| Test ID | Execution Domain | Supervised HW Needed? | Test Case | Linked SAC / HW-Q | Measurable Pass Criteria & Evidence |
|---|---|---|---|---|---|
| **T4D-022** | `Physical Robot (Supervised)` | **Yes** (elevation blocks) | Full channel & polarity mapping (`+fwd`, `-rev`, `+right`, `-left`) at `max_speed_pct = 30%` | `SAC-14` | 60 fps video confirms all wheels match canonical sign convention |
| **T4D-023** | `Physical Robot (Supervised)` | **Yes** (elevation blocks) | Proportional scaling (`OK D` scaled echo + RPM ratio), per-side zero pivot `(+100, 0) -> (+30, 0)`, & asymmetric `dt_ms` slew check (`(+100,+40)->(+30,+12)`, `(-80,-40)->(-24,-12)`, reversal decel) | `SAC-08`, `SAC-09`, `SAC-18`, `C-4`, `C3-05`, `C3-08` | `OK D` echoes scaled targets; measured RPM ratios within `±10%` of `2.5:1` & `2:1`; pivot zero wheel stops (`BRAKE`, `0` RPM); reversal decel reaches `0` within `<= 150 ms`; E-stop bypasses slew (`0` ticks) |
| **T4D-024** | `Physical Robot (Supervised)` | **Yes** (elevation blocks) | Mid-drive single-motor cable unplug fault injection + replug `configure_all()` recovery | `SAC-05`, `SAC-07a`, `SAC-07b`, `HW-Q3`, `HW-Q5`, `AUD-R2-04`, `AUD-R2-06` | **`SAC-07a`:** Brain timestamp `t_sw_fault_react <= 1` tick (`<= 15 ms` per-tick / `<= 50 ms` fallback) + single edge `EVT MOTOR_FAULT` (`0` flood in `SAFE_STOP`). **`SAC-07b`:** Total physical unplug-to-`stop_all(COAST)` `<= 300 ms` (logging `t_vexos_unplug_detect`); 60 fps video confirms remaining wheel stops cleanly; replug + `A <seq>` restores torque cap |
| **T4D-025** | `Physical Robot (Supervised)` | **Yes** (elevation blocks) | `60 s` elevated endurance at `30.0 Hz` (plus optional `60 s` `40.0 Hz` unlock check) + Stadia unplug/replug + `SIGKILL` + USB unplug | `SAC-03`, `SAC-11`, `C-2`, `C-7` | `100.0%` ACK, `0` errors/gaps/`rx_ring_drops`/unintended WD trips, bounded `max_tick_ms`, stable `gc_min_free_bytes`; all faults stop wheels with no auto-rearm |
| **T4D-026** | `Physical Robot (Supervised)` | **Yes** (elevation blocks) | Rapid stick-reversal battery sag & `Motor.current()`/`temperature()` telemetry check | `SAC-18`, `HW-Q6`, `HW-Q7`, `C-6` | Log peak `max_cur_ma`, min `batt_mv` sag, `max_temp_c` progression; verify `< 600 ms` transient dips reset `low_batt_streak` (`0` nuisance `BATT_LOW` trips) |

### Stage 4 — Constrained Low-Speed Floor Driving (Two-Person Supervised Arena `<= 0.75 × Tether`, `30.0 Hz`, `max_speed_pct <= 30%`, `max_torque_pct <= 40%`)

| Test ID | Execution Domain | Supervised HW Needed? | Test Case | Linked SAC | Measurable Pass Criteria & Evidence |
|---|---|---|---|---|---|
| **T4D-027** | `Physical Robot (Supervised)` | **Yes (Mandatory 2-Person Arena)** | Straight, reverse, point-turn, & mixed-arc low-speed floor driving | `SAC-14`, `SAC-18` | Accurate proportional curving, zero tether tension, spotter maintains slack (overhead 60 fps video + JSON) |
| **T4D-028** | `Physical Robot (Supervised)` | **Yes (Mandatory 2-Person Arena)** | Floor E-stop (`B`, `Stadia`, keyboard `Space`) from full capped (`30%`) speed | `SAC-04`, `SAC-15` | Ruler stopping distance **`<= 15 cm`**, `0` tip-over, `>= 0.50 m` remaining wall margin, JSON `estop_rtt_ms <= 60 ms` |
| **T4D-029** | `Physical Robot (Supervised)` | **Yes (Mandatory 2-Person Arena)** | Floor watchdog stop (`SIGKILL` & physical USB unplug) from full capped (`30%`) speed | `SAC-03`, `SAC-15` | Brain `last_wd_ms` in `250–275 ms`, ruler stopping distance **`<= 15 cm`**, `>= 0.50 m` wall margin, stays `SAFE_STOP` on reconnect |
| **T4D-030** | `Physical Robot (Supervised)` | **Yes (Mandatory 2-Person Arena)** | Floor Stadia controller unplug & replug while driving | `SAC-05`, `SAC-16` | Immediate `"\nS\n"` halts robot; replug stays `SAFE_STOP` until centered fresh Menu press |

### Stage 5 — Supervised Full-Envelope Floor Verification (Stepped `50%` → `75%` → `100%` Speed)

| Test ID | Execution Domain | Supervised HW Needed? | Test Case | Linked SAC | Measurable Pass Criteria & Evidence |
|---|---|---|---|---|---|
| **T4D-031** | `Physical Robot (Supervised)` | **Yes (Mandatory 2-Person Arena)** | Stepped speed-envelope expansion (`50%`, `75%`, `100%`; `BRAKE` vs `COAST` pitch check & rapid reversal decel check) | `SAC-09`, `SAC-15`, `R3-11` | At every step: measured ruler stopping distance **`d_stop <= d_arena_radius - 0.50 m`**, **`0` chassis tip-over / wheel-lift**, `0` tether pull |
| **T4D-032** | `Physical Robot (Supervised)` | **Yes (Mandatory 2-Person Arena)** | Full-speed (`100%`) E-stop & `SIGKILL` watchdog from arena center | `SAC-03`, `SAC-04`, `SAC-15`, `R3-11` | `d_stop <= d_arena_radius - 0.50 m`, E-stop JSON `<= 60 ms`, Brain WD `250–275 ms`, `0` barrier contact |
| **T4D-033** | `Physical Robot (Supervised)` | **Yes (Mandatory 2-Person Arena)** | `5-minute` supervised mixed teleoperation floor endurance (at verified rate: `30.0 Hz` default, or `40.0 Hz` only if Stages 2–3 unlocked) | `SAC-11` | `100.0%` ACK, `0` errors, `0` `rx_ring_drops`, `0` unintended WD trips, `max_temp_c < 55 °C`, healthy `batt_mv`, stable `gc_min_free_bytes`, `0` RTT drift |
| **T4D-034** | `Physical Robot (Supervised)` | **Yes (Mandatory 2-Person Arena)** | Clean session shutdown (`q`, `Ctrl-C`) & rollback verification to `v0.3.1` + Slot 7 | `SAC-16` | Single `"\nS\n"` halts robot in `SAFE_STOP`, unique JSON saved; Slot 7 `v0.3.1` rollback confirmed intact |

---

## 7. Explicit Abort Conditions (Immediate Test Halt)

Operator or Safety Spotter MUST immediately trigger E-stop (`B` / `Space` / Brain `X` button / battery pull) and **ABORT** if ANY occur:
1. Any wheel/shaft motion while host or Brain is `INIT`, `SAFE_STOP`, or `READY`.
2. Wrong direction, uncontrolled spin, or straight-line steering lock on mixed stick input.
3. E-stop lag `> 100 ms` or host TX stall `> 50 ms`.
4. Watchdog failure (motor continues spinning `> 300 ms` after `SIGKILL` or USB unplug).
5. USB-C tether becomes taut, snags, or pulls toward MacBook.
6. Gear grinding, burning odor, motor `> 55 °C`, loose cable, or unexpected Brain reboot.
7. Any `ERR MALFORMED`, `ERR LINE_TOO_LONG`, `RX_OVERFLOW`, `TIMER_FAULT`, `ACK_TIMEOUT`, or unexplained RX drop during normal streaming.

**Post-Abort Rule:** Preserve JSON + video, diagnose root cause, fix, and re-run from Stage 0 (software) or Stage 2/3 (hardware/config).

---

## 8. Stage Entry & Exit Gate Criteria

| Transition | Mandatory Exit Criteria |
|---|---|
| **Stage 0 → Stage 1** | `T4D-001`..`T4D-006` (`T4D-002b` incl.) `100%` PASS in clean venv from `/tmp`; static AST audit confirms `C-1`, `C-3`, `C-12`, `C3-01`..`C3-10`. |
| **Stage 1 → Stage 2** | `T4D-007`..`T4D-013` + `T4D-009b` `100%` PASS; `HW-Q1`, `HW-Q2`, `HW-Q4`, `HW-Q7` (USB-only), `HW-Q8`, `HW-Q10` resolved; optimal `main()` tick (`10/15 ms`) & `installed()` cadence locked. |
| **Stage 2 → Stage 3** | `T4D-014`..`T4D-021` `100%` PASS with JSON + 60 fps video; `30.0 Hz` `60 s` live endurance PASS; `HW-Q5`, `HW-Q6`, `HW-Q9` (`X` button & throwaway crash `20c`) resolved. |
| **Stage 3 → Stage 4** | `T4D-022`..`T4D-026` `100%` PASS; polarity, proportional ratios, `SAC-07a`/`SAC-07b` (`HW-Q3`), `60 s` elevated endurance, and sag check PASS; 2-person floor arena ready. |
| **Stage 4 → Stage 5** | `T4D-027`..`T4D-030` `100%` PASS; `d_stop <= 15 cm`, `0` tip-over, `0` tether incidents. |
| **Stage 5 → Phase 4E Audit** | `T4D-031`..`T4D-034` `100%` PASS; **all `18/18` SACs (`SAC-01`..`SAC-18`, incl. `SAC-07a`/`07b`)** signed off with archived JSON + video + ruler logs. |

---

## 9. Rollback Plan

1. **Immediate Physical Safe State:** Press Brain `X` button, eject IQ2 battery, unplug USB-C tether.
2. **Instant Brain Rollback:** Switch IQ2 Brain back to untouched **Slot 7 (`vexbridge_poc` / `brain_protocol.py`)**.
3. **Instant Host Rollback:** Verify `shasum -a 256 -c VEXBRIDGE_v0.3.1_MANIFEST.sha256` (`18/18 OK`) and execute from immutable `release/vexbridge-0.3.1/`.
4. **Incident Preservation:** Archive all failed captures and video before modifying test code.

---

*End of Phase 4D Staged Physical Verification Plan (`VEXBRIDGE-P4D-VER-001 Rev 2.1`). Planning only; zero tests executed.*
