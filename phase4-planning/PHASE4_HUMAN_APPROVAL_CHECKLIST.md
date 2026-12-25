# VEXBridge Phase 4 — Human Approval & Hardware Specification Checklist (`Rev 2.1`)

**Document ID:** `VEXBRIDGE-P4-GATE-21`  
**Package Under Review:** VEXBridge Phase 4 Consolidated Design (`Rev 2.1`)  
**Current Authorization State:** **PLANNING ONLY — IMPLEMENTATION AND HARDWARE TESTING ARE NOT AUTHORIZED**  
**Date:** 2026-12-23  

---

## Purpose

Before ANY Phase 4 motor-control code is written, deployed to a Brain slot, or tested on hardware, a human engineer/operator MUST review and sign off on:
1. The six Phase 4C blocking corrections (`C-1`..`C-6`),
2. The ten Third-Pass design locks (`C3-01`..`C3-10`),
3. The explicit unresolved human decisions & target physical robot specification (`HW-Q11`), and
4. The staged scope of authorization (Stage 0/1 zero-motor probes vs. later Stages 2–5 physical motor testing).

---

## Section 1 — Approval of Blocking Phase 4C Corrections (`C-1` through `C-6`)

- [ ] **`C-1` (Brain Concurrency):** Approve 8-slot lock-free SPSC ring buffer where `rx_loop` only reads/enqueues raw lines and `main()` solely owns parsing, state machine, watchdog, `DrivetrainHAL`, and `sys.stdout.write()`. *(Unverified VEXos concurrent `stdin`/`stdout` safety `HW-Q1` gated in Stage 1 `T4D-008`.)*
- [ ] **`C-2` (Conservative Control Rate):** Approve **`30.0 Hz`** default bring-up & floor publishing rate, with `40.0 Hz` locked until Stage 1–3 API timings + `>= 60 s` zero-error live-motor endurance pass (zero wire-protocol hacks).
- [ ] **`C-3` (Host Non-Blocking Serial TX):** Approve disabling `IXON`/`IXOFF`, removing unbounded `termios.tcdrain()`, and enforcing `<= 50 ms` `select()` write timeouts. *(Empirically verified on IQ2 USB CDC in Stage 1 `T4D-009`.)*
- [ ] **`C-4` (Proportional Speed Scaling):** Approve replacing hard speed clamping with symmetric `scale_speed_pct()` preserving L:R differential steering ratios.
- [ ] **`C-5` (Reboot, Faults & `CFG` Gate):** Approve Brain booting strictly `SAFE_STOP("BOOT")`, 32-bit hex `boot_id`, unconditional host `SAFE_STOP("BRAIN_RESET")` on `EVT READY`, and mandatory `CFG` (`1.1-motor`/`MOTOR`) pre-arm handshake.
- [ ] **`C-6` (Two-Tier Debounced Battery Policy):** Approve retaining locked proposed thresholds (`>= 6600 mV` arm gate, `< 6500 mV` warning, `3×` consecutive `5 Hz` `< 6000 mV` runtime trip, `>= 6600 mV` recovery) as **`[HYPOTHESIS]`** pending Stage 1 (`T4D-011`) and Stage 3 (`T4D-026`) calibration — with zero silent threshold edits permitted.

---

## Section 2 — Approval of Audit-2 & Third-Pass Consolidated Locks (`C3-01`..`C3-10`)

- [ ] **`C3-01` (Same-Batch E-Stop Rule):** Approve immediate `stop_all(BRAKE)` on seeing `"S"`, FIFO up to `"S"` (preventing spurious `ERR NOT_ARMED` on `[D, S]`), and rejecting post-`"S"` `D` (`ERR NOT_ARMED`) & `A` (`ERR ESTOP_PREEMPT`).
- [ ] **`C3-02` (`"\nS\n"` Recovery Framing):** Approve transmitting `"\nS\n"` on host E-stop and `"\n"` on init/reconnect to flush any dangling partial frame.
- [ ] **`C3-03` (Re-Arm Motor Re-Configuration):** Approve calling `DrivetrainHAL.configure_all()` (`set_max_torque`, `set_stopping`, `stop(BRAKE)`) on **every successful `A <seq>`** in addition to `INIT`.
- [ ] **`C3-04` (Host `_cfg_verified` & `ACK_TIMEOUT` TX):** Approve invalidating `_cfg_verified = False` on `EVT READY`/`ERR NOT_ARMED`/`ACK_TIMEOUT`/reconnect (re-running `P\n`+`C\n` on Menu) and using fire-and-forget `"\nS\n"` (`<= 50 ms`) on `300 ms` `ACK_TIMEOUT`.
- [ ] **`C3-05` (Per-Side Zero Stopping):** Approve independent per-side `stop_side(..., BRAKE)` whenever `out_l == 0` or `out_r == 0` (never `spin(..., 0, PERCENT)`).
- [ ] **`C3-06` & `AUD-R2-04` (Split Unplug Latency & Edge `EVT`):** Approve splitting `SAC-07a` (SW reaction `<= 1` tick) from `SAC-07b` (physical unplug `<= 300 ms` bound pending `t_vexos_unplug_detect`) and edge-triggered `EVT MOTOR_FAULT`.
- [ ] **`C3-07` (Regression Suite Contract):** Approve preserving `release/vexbridge-0.3.1/` (`57/57`) immutable while porting the 57 legacy safety tests into `release/vexbridge-0.4.0/tests/` (`placeholder_mode=True`, `allow_40hz=True`, `BRIDGE_VERSION=="0.4.0"`, `_path_setup.py`).
- [ ] **`C3-08` (Asymmetric `dt_ms` Slew):** Approve `dt_ms`-based asymmetric slew (`200%/s` accel away from `0`, `>= 800%/s` fast decel toward `0`, `0`-tick stop bypass).
- [ ] **`C3-09` & `AUD-R2-05` (Battery Reset, Auto `M\n`, `OVER_TEMP`):** Approve resetting `low_batt_streak = 0` on stop/arm, auto `M\n` query on `ERR HW_FAULT`, and mocked `OVER_TEMP` (`55 °C` trip / `50 °C` clear, `[HYPOTHESIS]`).
- [ ] **`C3-10` (`ioreg` VID/PID Port Binding):** Approve binding `VID 0x2888/PID 0x0200` directly to its two `IOCalloutDevice` nodes rather than `ports[-1]`.

---

## Section 3 — Unresolved Human Decisions & Required Hardware Inputs

Please provide explicit decisions for each item below before implementation begins:

| Decision ID | Topic | Options / Required Input | Human Selection / Value |
|---|---|---|---|
| **HD-01** (`AUD-R2-03`) | **`OK D` Echo Semantics When `max_speed_pct < 100`** | **(A — Recommended Baseline):** `OK D` echoes proportionally scaled `(scaled_l, scaled_r)` (honest HUD + direct `T4D-023` observability; equals raw at `100%`).<br>**(B):** `OK D` echoes raw requested `(left_pct, right_pct)` and scaled output is reported only in `MSTAT`. | `[ ] Option A` / `[ ] Option B` |
| **HD-02** (`HW-Q11`) | **Target Drivetrain Topology & Smart Port Map** | Specify: `2-motor` vs `4-motor`, exact `Ports.PORTx` for each left & right motor, physical mounting orientation, and gear-stage parity (direct vs geared ratio). | `Topology: ___` `Left Ports: ___` `Right Ports: ___` `Gearing: ___` |
| **HD-03** (`HW-Q11`) | **Target Wheel & Tether Geometry** | Specify wheel circumference (e.g., `200 mm`), usable USB-C tether length (`>= 2.0 m` for floor stages), and floor containment arena radius (`<= 0.75 × tether`). | `Wheel: ___ mm` `Tether: ___ m` `Arena radius: ___ m` |
| **HD-04** (`HW-Q11`) | **Dedicated Non-Slot-7 Brain Test Slot** | Confirm an empty Brain slot (e.g., Slot 3) for Phase 4 firmware so **Slot 7 (`brain_protocol.py`)** and pre-existing Slots `1, 2, 4, 5, 6, 8` remain untouched. | `Authorized Test Slot: ___` |
| **HD-05** (`C-6`, `HW-Q7`) | **Battery / Thermal Threshold Revision Policy** | Confirm that if Stage 1 (`T4D-011`) or Stage 3 (`T4D-026`) reveals VEXos brownout > `6000 mV` or non-Celsius `Motor.temperature()`, implementation will pause and request explicit human approval before altering thresholds. | `[ ] Confirmed` |
| **HD-06** (`Tier 4`) | **Physical Safeguards & Two-Person Supervision Commitment** | Confirm availability of bare-shaft tape flag (Stage 2), non-slip elevation blocks (Stage 3), flat-floor soft containment arena + tether strain relief + dedicated Safety Spotter (Stages 4–5), and VEXos Utility for Smart Motor firmware sync (`C-11`). | `[ ] Confirmed` |

---

## Section 4 — Staged Authorization Gate (Human Sign-Off Only)

*Check ONLY the exact next stage authorized; do NOT authorize physical motor driving until Stages 0–1 empirical results have been reviewed.*

- [ ] **GATE A — Authorize Implementation + Stage 0 (`Host-Only` / `Mocked Brain`) ONLY** *(zero hardware access; zero Brain slot writes)*
- [ ] **GATE B — Authorize Stage 1 (`Physical Brain — Zero Motors Connected`)** *(after Gate A passes `T4D-001`..`T4D-006`; resolves `HW-Q1, Q2, Q4, Q7, Q8, Q10`)*
- [ ] **GATE C — HOLD Stages 2–5 (`Physical Motor / Robot Testing`) Pending Separate Post-Stage-1 Human Review** *(Recommended default)*

**Human Reviewer / Approver:** `___________________________`  
**Date & Decision (`APPROVED` / `REVISE` / `HOLD`):** `___________________________`
