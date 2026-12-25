# VEXBridge Phase 4 — Third-Pass Adversarial Design Review

**Document ID:** `VEXBRIDGE-P4-REV3-001`  
**Review Type:** Strictly Read-Only, Adversarial Systems, Safety & Verification Review  
**Reviewed Baseline (All Existing Files Preserved Unmodified):**
- `PHASE4A_ARCHITECTURE_DESIGN.md` (`VEXBRIDGE-P4A-ARCH-001 Rev 2.0`)
- `PHASE4B_SAFETY_REQUIREMENTS.md` (`VEXBRIDGE-P4B-SAFE-001 Rev 2.0`)
- `PHASE4C_INDEPENDENT_REVIEW.md` (`VEXBRIDGE-P4C-REV-001`, immutable historical record)
- `PHASE4D_VERIFICATION_PLAN.md` (`VEXBRIDGE-P4D-VER-001 Rev 2.0`)
- `PHASE4E_RELEASE_PLAN.md` (`VEXBRIDGE-P4E-REL-001 Rev 2.0`)
- `PHASE4_REVISION_TRACEABILITY.md` (`VEXBRIDGE-P4-RTM-001 Rev 1.0`)
- `PHASE4_REVISION_AUDIT.md` (`VEXBRIDGE-P4-AUDIT-002`)
- Reference Source & SDK: `brain_protocol.py`, `release/vexbridge-0.3.1/*`, `IQ2_1_0_0_21/vexiq2/stubs/vex.py`  
**Date:** 2026-12-23  

---

## 1. Executive Verdict

**VERDICT: NO-GO FOR IMPLEMENTATION — REQUIRES TARGETED `Rev 2.1` DESIGN CONSOLIDATION BEFORE HUMAN APPROVAL GATE**

While `Rev 2.0` successfully closed the original twelve Phase 4C findings (`REV-01`..`REV-12`) at the architectural level, this third-pass adversarial review demonstrates that **`Rev 2.0` is NOT yet implementation-ready**:

1. **Five Audit-2 findings (`AUD-R2-01`..`05`) remain unmerged** into `PHASE4A`/`4B`/`4D`/`4E` and absent from `PHASE4_REVISION_TRACEABILITY.md`, leaving a known HIGH-severity safety bug (`[A 50, S]` batch reordering) inside the normative `PHASE4A Rev 2.0` specification.
2. **Seven new HIGH-severity and four MEDIUM-severity engineering defects (`R3-01`..`R3-11`)** were uncovered by tracing interactions across the SPSC ring buffer, bounded non-blocking host TX (`C-3`), Smart Motor power-cycle persistence, VEXos Smart Port disconnect latency, per-side zero-command braking, host `CFG` reboot re-verification, and legacy regression test compatibility.
3. **Several proposed thresholds and runtime assumptions** (`6600/6500/6000 mV` vs. VEXos brownout cutoff, `<= 30 ms` physical unplug detection, `Motor.temperature()` fidelity, `sys.stdin.readline(65)` empty-return wake rate, and concurrent `stdin`/`stdout` across two VEX `Thread`s) remain **unverified hypotheses** and must not be treated as established facts.

**Authorization Status:** This review **DOES NOT authorize implementation or hardware testing**. All existing documents, `v0.3.0-rc1`, `v0.3.1`, and `brain_protocol.py` remain untouched.

---

## 2. Re-Examination & Cross-Document Trace of `AUD-R2-01` through `AUD-R2-05`

| Audit-2 ID | Cross-Document Trace (`4A` / `4B` / `4D` / `4E` / `RTM`) | Third-Pass Adversarial Re-Assessment |
|---|---|---|
| **`AUD-R2-01`** *(Same-batch `[A, S]` reordering)* | Present as a live defect in `4A` §3.2 (Priority 3), `4B` §2.7 & §2.13, `RTM` `REV-01`; unmerged into `4D` `T4D-005` & `4E` §11. | **ESCALATED (`R3-01`):** Re-examination proves out-of-order `"S"`-first scanning ALSO causes spurious `ERR NOT_ARMED` (`brain_errors += 1`) on legitimate pre-E-stop `D` frames (`[D 100, S]`), violating `4D` §7 Abort #7. Fix must separate immediate `stop_all(BRAKE)` from FIFO wire-order processing! |
| **`AUD-R2-02`** *(Hardcoded `10 ms` slew step)* | Present in `4A` §6.1 (`2%/10ms tick`); `4B` `SAC-09` & `4D` `T4D-023` do not enforce `dt_ms`-based slew; absent from `RTM`. | **CONFIRMED & EXPANDED (`R3-08`):** Beyond `dt_ms` dependence, `200%/s` symmetric slew creates a **500 ms forward run-on hazard** during `+100% -> -100%` stick reversals at `max_speed_pct=100%` (Stage 5). Deceleration toward zero must be decoupled from acceleration away from zero! |
| **`AUD-R2-03`** *(`OK D` raw vs. scaled echo)* | `4A` §3.3 shows `OK D` echoing raw `(100, 40)` before scaling to `(30, 12)`; `4D` `T4D-023` expects observable proportional scaling; `4E` §1 & `RTM` silent. | **CONFIRMED (`R3-07` interaction):** Must explicitly lock `OK D` semantics AND verify compatibility with existing Phase 3 host tests (`T4D-001`) when `max_speed_pct < 100`. |
| **`AUD-R2-04`** *(`100 Hz` `EVT MOTOR_FAULT` flood)* | `4A` §3.2 Priority 1 & `4B` §2.9 trigger `EVT MOTOR_FAULT` on `all_installed()==False` without edge-trigger gating; `4D` `T4D-005`/`T4D-024` do not test non-flooding; absent from `RTM`. | **CONFIRMED (MEDIUM):** Unmitigated, unplugging a motor in `SAFE_STOP` floods USB TX at `66–100 lines/s`, saturating host RX and capture JSON logs. Must enforce edge-triggered `fault_mask` emission + Stage 0 unit test. |
| **`AUD-R2-05`** *(Missing mocked `OVER_TEMP` test)* | `4A` §6.1 & `4B` §2.8/2.10 specify `max_motor_temp_c = 55 °C`, but `4D` `T4D-005` omits an `OVER_TEMP` sub-case and `4D` has no hysteresis spec (`55 °C` trip / `50 °C` clear); absent from `RTM`. | **CONFIRMED & EXPANDED (`R3-10`):** Add mocked `OVER_TEMP` test + thermal hysteresis AND challenge whether VEX IQ Smart Motors actually report calibrated Celsius temperatures (`[HYPOTHESIS]`). |

---

## 3. Detailed Third-Pass Findings (`R3-01` through `R3-11`)

### Severity Summary

| Severity | Count | Finding IDs |
|---|---:|---|
| **HIGH** | **7** | `R3-01`, `R3-02`, `R3-03`, `R3-04`, `R3-05`, `R3-06`, `R3-07` |
| **MEDIUM** | **4** | `R3-08`, `R3-09`, `R3-10`, `R3-11` |

---

### `R3-01` [HIGH] — Out-of-Order Batch `"S"` Scanning Both Defeats `[A, S]` E-Stop AND Triggers Spurious `ERR NOT_ARMED` on `[D, S]`

- **Affected Sections:** `PHASE4A Rev 2.0` §3.2 (Priority 3), §3.3; `PHASE4B Rev 2.0` §2.7, §2.13; `PHASE4D Rev 2.0` §6 (`T4D-005`), §7 (Abort #7); `PHASE4_REVISION_TRACEABILITY.md` (`REV-01`).
- **Rationale:**
  1. `AUD-R2-01` remains unmerged in `PHASE4A` §3.2: pulling `"S"` ahead of `[A 50, S]` executes `S` (`SAFE_STOP`) and then executes `A 50`, re-arming the Brain to `READY` after an E-stop.
  2. Even with `AUD-R2-01`'s fix (rejecting `D` and `A` in the same batch), pulling `"S"` ahead of a legitimate pre-E-stop `[D 50 50 100, S]` causes the Brain to reply `ERR NOT_ARMED` for `D 50 50 100`, incrementing `host.metrics.brain_errors` (`stadia_vexbridge.py:251` `[EVIDENCE]`) and tripping `PHASE4D` §7 Abort Condition #7 on a completely normal E-stop!
  3. Because `DrivetrainHAL` runs **once at Priority 4 (after batch drain)**, processing `[D 50 50 100, S]` in FIFO order NEVER sends `(50, 50)` to the motors anyway!
- **Recommended Correction (`C3-01`):** Replace out-of-order `"S"` hoisting with a two-step batch rule:
  1. If `"S"` appears anywhere in the drained batch, immediately invoke `DrivetrainHAL.stop_all(BRAKE)` and reset slew `(0, 0)` **before** parsing (guaranteeing `0`-latency braking).
  2. Process batch entries in strict wire FIFO order up to and including the last `"S"` (`[D 100, S]` accepts `D 100` cleanly without spinning motors and immediately transitions to `SAFE_STOP("ESTOP")` on `S`; `[A 50, S]` transitions `READY -> SAFE_STOP`). Any `D` or `A` arriving **after** `"S"` in the same tick is rejected (`ERR NOT_ARMED` / `ERR ESTOP_PREEMPT`), guaranteeing the tick exits strictly in `STATE_SAFE_STOP`.

---

### `R3-02` [HIGH] — Bounded Non-Blocking Host Partial-Write Timeout (`C-3`) Can Concatenate and Swallow the Next `S\n` E-Stop!

- **Affected Sections:** `PHASE4A Rev 2.0` §4.2, §5.1; `PHASE4B Rev 2.0` §2.2, §2.7, `FMEA-15`, `SAC-04`, `SAC-17`; `PHASE4D Rev 2.0` §6 (`T4D-002b`, `T4D-009`).
- **Rationale:**
  - `C-3` introduced a `<= 50 ms` bounded `select()` write loop in `vexbridge_client.py:send_raw()` that raises `TimeoutError` if the kernel TX buffer stalls mid-write.
  - Suppose `send_raw("D 80 80 105\n")` writes the first 5 bytes (`"D 80 "`), stalls `50 ms`, and raises `TimeoutError`.
  - Host enters `SAFE_STOP` and transmits `"S\n"`.
  - On the Brain, `sys.stdin.readline(65)` merges the leftover partial line with `"S\n"` into **`"D 80 S\n"`** → `main()` rejects it with `ERR MALFORMED` — **silently swallowing the E-stop!** The robot continues driving for up to `250–275 ms` until the watchdog expires!
  - The same hazard occurs after any partial line left by a host crash or serial glitch prior to reconnect.
- **Recommended Correction (`C3-02`):**
  1. Host `estop()` MUST transmit **`"\nS\n"`** (3 bytes: leading `\n` terminates and flushes any dangling partial line in the Brain's RX buffer, which `brain_protocol.py` / `main()` safely rejects or ignores as blank, guaranteeing `"S\n"` always parses on a clean line boundary).
  2. Host `initialize_session()` should likewise send a leading `"\n"` before `P\n` / `C\n` on fresh open/reconnect.
  3. Add a Stage 0 (`T4D-002b`) and Stage 1 (`T4D-009`) partial-frame-followed-by-E-stop test verifying `"D 80 "` + `"\nS\n"` cleanly triggers `OK S SAFE_STOP`!

---

### `R3-03` [HIGH] — Replugging a Disconnected VEX IQ Smart Motor Silently Resets `set_max_torque()` and `set_stopping()` to Factory Defaults!

- **Affected Sections:** `PHASE4A Rev 2.0` §2.2, §6.1, §7.1; `PHASE4B Rev 2.0` §2.8, §2.9, `FMEA-06`, `SAC-05`; `PHASE4D Rev 2.0` §6 (`T4D-014`, `T4D-024`).
- **Rationale:**
  - VEX IQ Smart Motors contain an internal MSP430 microcontroller powered via the Smart Port cable `[DOC]`.
  - Unplugging a Smart Motor cable (e.g., during `T4D-014`, `T4D-024`, or accidental field bump) **power-cycles the motor**, wiping its volatile configuration (`set_max_torque(40, PERCENT)` and `set_stopping(BRAKE)`) back to motor boot defaults (`100%` torque, `COAST`) `[HYPOTHESIS — high-confidence embedded behavior]`.
  - `PHASE4A Rev 2.0` §7.1 calls `m.set_max_torque(max_torque_pct, PERCENT)` **ONLY once during Brain `INIT`!**
  - Consequently, if a motor is unplugged and replugged without rebooting the Brain, and the operator re-arms via `A <seq>`, **that motor silently runs at `100%` torque instead of the `40%` Stage 4 safety cap**!
- **Recommended Correction (`C3-03`):**
  1. `DrivetrainHAL.configure_all()` (re-applying `set_max_torque(max_torque_pct, PERCENT)`, `set_stopping(estop_brake_mode)`, and `stop(BRAKE)`) MUST be invoked on **every successful `A <seq>` re-arm** (in addition to `INIT`), guaranteeing newly replugged motors always receive the active torque cap before any `D` command is accepted.
  2. Add an explicit Stage 2/3 verification sub-check to `T4D-014` / `T4D-024` confirming torque cap remains enforced after unplug → replug → `A <seq>` re-arm.

---

### `R3-04` [HIGH] — Unspecified Host `_cfg_verified` Re-Verification Flow After Reboot/Fault & `ACK_TIMEOUT` Blocking `estop()` Ambiguity

- **Affected Sections:** `PHASE4A Rev 2.0` §4.3, §5.2, §7.6; `PHASE4B Rev 2.0` §2.4, §2.12, `SAC-05`, `SAC-06`, `SAC-10`; `PHASE4D Rev 2.0` §6 (`T4D-002`, `T4D-003`, `T4D-004`, `T4D-021`).
- **Rationale:**
  1. `PHASE4A` §7.6 states that after `EVT READY` (`BRAIN_RESET`), the host *"requires fresh `C\n` (`CFG`) verification + explicit centered-stick Menu `A <seq>` before arming"*, but never specifies **which host code path issues `C\n`** or what clears `_cfg_verified`.
     - Calling `client.query_config()` synchronously inside `_harvest_brain_lines()` could stall `step()` for `500 ms`.
     - Failing to clear `_cfg_verified = False` on `ERR NOT_ARMED` or `ACK_TIMEOUT` leaves a blind spot if `EVT READY` was dropped during a reboot!
  2. `PHASE4A` §4.3 says on `ACK_TIMEOUT` host sends *"best-effort `S\n` (if fd open, non-blocking `<= 50 ms` TX)"*, but does not clarify whether it calls `client.estop(timeout=0.5)` (which blocks `500 ms` waiting for `OK S` on a silent Brain!) or fire-and-forget `client.send_raw("\nS\n")` (which returns in `<= 50 ms` without stalling the UI/keyboard loop).
- **Recommended Correction (`C3-04`):**
  1. Define an explicit host boolean `self._cfg_verified: bool = False`. Set `_cfg_verified = False` on `EVT READY`, `ERR NOT_ARMED`, `ACK_TIMEOUT`, and any serial reconnect.
  2. When the operator presses fresh centered `Menu` while `_cfg_verified == False`, the `dec.send_arm` branch first executes `P\n` (sync `seq`) + `C\n` (verify `proto_ver == "1.1-motor"`, `mode == "MOTOR"`, update `boot_id`); ONLY if `CFG` passes does it set `_cfg_verified = True` and proceed to `A <seq>`.
  3. On `ACK_TIMEOUT`, transmit fire-and-forget `client.send_raw("\nS\n")` (bounded `<= 50 ms`, zero `500 ms` ACK wait on a silent Brain!), set `_cfg_verified = False`, and force `SAFE_STOP("ACK_TIMEOUT")`.

---

### `R3-05` [HIGH] — Direct Contradiction Between `PHASE4A` §3.2 and `PHASE4B` §2.10 on Per-Side Zero Commands (`(+30, 0)` Pivot Turns)

- **Affected Sections:** `PHASE4A Rev 2.0` §3.2 (Priority 4); `PHASE4B Rev 2.0` §2.10, `SAC-08`; `PHASE4D Rev 2.0` §6 (`T4D-016`, `T4D-023`).
- **Rationale:**
  - `PHASE4B Rev 2.0` §2.10 mandates: *"When `left_pct == 0` (or `right_pct == 0`), invoke `m.stop(zero_cmd_brake_mode)` rather than `m.spin(FORWARD, 0, PERCENT)`."*
  - Yet `PHASE4A Rev 2.0` §3.2 (Priority 4) specifies: *"If `scaled_l == 0 and scaled_r == 0`, bypass slew and immediately call `stop_all(BrakeType.BRAKE)`; otherwise step slew limiter and apply `Motor.spin(dir, abs(out), VelocityUnits.PERCENT)`."*
  - **Contradiction:** On any single-wheel pivot turn (`scaled_l = +30, scaled_r = 0`) or small-channel rounding-to-zero (`D 100 1` at `30%` → `(+30, 0)`), `scaled_l == 0 and scaled_r == 0` is `False`, so `PHASE4A` commands **`right.spin(FORWARD, 0, PERCENT)`** — directly violating `PHASE4B` §2.10!
- **Recommended Correction (`C3-05`):** Specify **per-side actuator dispatch** in `DrivetrainHAL.apply_drive(out_l, out_r)`:
  - For each side independently: if `out_side == 0`, call `stop_side(side_motors, zero_cmd_brake_mode)`; else call `spin_side(side_motors, FORWARD if out_side > 0 else REVERSE, abs(out_side), VelocityUnits.PERCENT)`.
  - Preserve global slew bypass when `(scaled_l == 0 and scaled_r == 0)` (and consider per-side slew bypass toward `0` per `R3-08`).

---

### `R3-06` [HIGH] — Unverified VEXos Smart Port Disconnect Debounce Latency Invalidates `SAC-07`'s `<= 30 ms` Physical Unplug Guarantee

- **Affected Sections:** `PHASE4A Rev 2.0` §5.3; `PHASE4B Rev 2.0` §2.9, `FMEA-06`, `SAC-07`; `PHASE4D Rev 2.0` §6 (`T4D-007`, `T4D-024`), §8; `PHASE4_REVISION_TRACEABILITY.md` (`REV-08`).
- **Rationale:**
  - `PHASE4B` `SAC-07` and `PHASE4D` `T4D-024` assert that polling `Motor.installed()` every `10–15 ms` guarantees halting remaining motors within **`<= 30 ms`** of unplugging a motor cable.
  - **Unverified VEXos assumption:** `Motor.installed()` in Python only reads VEXos's internal device-presence state `[HYPOTHESIS]`. If VEXos's own RS-485/Smart Port bus supervisor applies a hardware disconnect timeout (e.g., `50–250 ms` of missed Smart Port poll frames before declaring a port absent), **physical unplug-to-stop latency is `t_vexos_unplug_detect + t_python_tick`**, which could easily exceed `30 ms` even if Python polls every `10 ms`!
  - Treating `<= 30 ms` as a guaranteed end-to-end physical unplug threshold without knowing `t_vexos_unplug_detect` creates an **unjustifiable, potentially unpassable acceptance criterion**.
- **Recommended Correction (`C3-06`):** Split `SAC-07` and `T4D-024` into two honest, separately measurable criteria:
  1. **Software reaction latency (`SAC-07a`, software-controlled):** From first tick where `m.installed() == False` to `stop_all(COAST)` execution: `<= 1` supervisor tick (`<= 15 ms`, verified via Brain timestamps).
  2. **Total physical unplug-to-`stop_all` latency (`SAC-07b`, hardware-dependent `[HYPOTHESIS]`):** Empirically measure `t_vexos_unplug_detect` on physical IQ2 hardware in Stage 2/3 (`T4D-024`) via 60 fps video + Brain timestamp, and set the physical pass gate honestly (`<= 300 ms` upper safety bound unless Stage 2 proves tighter VEXos detection).

---

### `R3-07` [HIGH] — `T4D-001` / `SAC-16` (`57/57` Legacy Tests Pass Unmodified) Directly Contradicts `C-2`, `C-5`, Version Bump, and `PHASE4E` Package Layout!

- **Affected Sections:** `PHASE4B Rev 2.0` `SAC-16`; `PHASE4D Rev 2.0` §6 (`T4D-001`), §8; `PHASE4E Rev 2.0` §2, §4 (Tier A), §11.
- **Rationale:** Four concrete contradictions break `T4D-001` if run verbatim against `v0.4.0` host modules:
  1. **`test_phase3f_patch.py` Test 10** explicitly asserts `BRIDGE_VERSION == "0.3.1"` (`PHASE3F_RESULTS.md:85` `[EVIDENCE]`) — guaranteed to FAIL on `v0.4.0`!
  2. **Phase 3B/3C/3D mocked Brains** (`test_phase3b_host.py`, `test_phase3c_faults.py`, `test_phase3d_hardening.py`) do **not** implement `C\n` (`CFG`) — under `C-5`, `initialize_session()` will reject arming (`PROTO_MISMATCH`), breaking legacy tests unless those mocks use `--placeholder-mode` / `require_cfg=False`!
  3. **Phase 3B/3C/3D tests instantiate `StadiaVEXBridge(..., rate_hz=40.0)`** — under `C-2`, if `StadiaVEXBridge.__init__` rejects `rate_hz > 30.0` without `allow_40hz=True`, legacy tests will raise `ValueError`!
  4. **`PHASE4E` §2** moves host files into `host/` and test files into `tests/` (vs. `v0.3.1`'s flat layout), which breaks direct `python tests/test_phase3b_host.py` imports unless `PYTHONPATH=host` or flat/package layout is explicitly defined!
- **Recommended Correction (`C3-07`):** Explicitly define the `v0.4.0` backward-compatibility test contract:
  1. Legacy `v0.3.1` suites (`57/57`) remain immutable inside `release/vexbridge-0.3.1/` (verified intact), while `v0.4.0`'s ported regression suite updates version-constant assertions (`0.4.0`), sets `require_cfg=False` / `placeholder_mode=True` strictly in legacy placeholder unit tests, keeps `StadiaVEXBridge(rate_hz=30.0)` default with `max_rate_hz=30.0` (CLI `--allow-40hz` opt-in), and defines exact `PYTHONPATH` / package import paths in `PHASE4E` §2 & §4.

---

### `R3-08` [MEDIUM] — Symmetric `200%/s` Slew Limiter Causes `500 ms` Uncommanded Forward Run-On During Full-Speed Stick Reversals

- **Affected Sections:** `PHASE4A Rev 2.0` §6.1, §6.2; `PHASE4B Rev 2.0` `SAC-09`; `PHASE4D Rev 2.0` §6 (`T4D-023`, `T4D-031`).
- **Rationale:**
  - At Stage 5 (`max_speed_pct = 100%`) with `slew_pct_per_sec = 200`, commanding a rapid stick reversal from `+100%` to `-100%` to avoid an obstacle takes **`500 ms` just to reach `0%`** (still driving **forward** toward the obstacle for half a second!) and `1.0 s` total to reach `-100%`.
  - Similarly, decelerating from `+100%` to `+10%` drags on for `450 ms`.
  - Meanwhile, `PHASE4A` §6.1 did not distinguish acceleration *away from zero* from deceleration *toward zero*, nor incorporate `AUD-R2-02` (`dt_ms`-based slew step).
- **Recommended Correction (`C3-08`):** Use **asymmetric `dt_ms`-based slew limiting**:
  - **Moving toward zero (deceleration or the braking half of a reversal, `|target| < |current|` or sign change):** bypass slew immediately to `0` (or use a fast decel rate `>= 800%/s`, halting forward drive in `<= 125 ms`), then apply `slew_pct_per_sec` (`200%/s`) only when accelerating **away from zero**!

---

### `R3-09` [MEDIUM] — Ambiguous `ERR HW_FAULT` Code, Unreset `low_batt_streak`, & Unjustified Battery Threshold Provenance

- **Affected Sections:** `PHASE4A Rev 2.0` §5.1, §6.1, §6.3; `PHASE4B Rev 2.0` §2.8, `FMEA-13`, `SAC-05`, `SAC-18`; `PHASE4D Rev 2.0` §6 (`T4D-011`, `T4D-014`, `T4D-026`).
- **Rationale:**
  1. `A <seq>` returns a single generic `ERR HW_FAULT` for 4 distinct causes (missing motor, `< 6600 mV`, `> 55 °C`, `CONFIG_ERROR`), giving operators zero immediate diagnostic feedback without an extra `M\n` query.
  2. `low_batt_streak` is not explicitly reset to `0` on `enter_safe_stop()` or `A <seq>` success, risking a stale count of `2` carrying over across a re-arm until the next `5 Hz` poll.
  3. **Threshold Justification Audit:** While `6600/6500/6000 mV` are locked per `C-6` and must NOT be silently changed, their relationship to **VEXos `1.0.9.0`'s own internal battery brownout/shutdown voltage** is **unverified `[HYPOTHESIS]`** — if VEXos shuts down the Brain at e.g. `6200 mV`, the `6000 mV` runtime cutoff would never fire before a hard Brain reset!
- **Recommended Correction (`C3-09`):**
  1. Include `<fault_mask>` or specific sub-codes on `A <seq>` rejection (e.g., `ERR HW_FAULT SAFE_STOP <seq> <fault_mask> <proc_us> <brain_ms>` or host auto-queries `M\n` on `ERR HW_FAULT` while in `SAFE_STOP`).
  2. Explicitly reset `low_batt_streak = 0` inside `enter_safe_stop()` and `A <seq>` entry to `READY`.
  3. Explicitly document `6600/6500/6000 mV` as **engineering-proposed thresholds requiring empirical VEXos discharge/brownout calibration** (never change without human approval).

---

### `R3-10` [MEDIUM] — Unchallenged IQ2 MicroPython Runtime & Host USB Enumeration Assumptions

- **Affected Sections:** `PHASE4A Rev 2.0` §2.1, §2.2, §3.2, §6.1; `PHASE4B Rev 2.0` §2.2, §2.9; `PHASE4D Rev 2.0` §6 (`T4D-007`, `T4D-008`, `T4D-019`); `release/vexbridge-0.3.1/vexbridge_client.py:39-64`.
- **Rationale:** Four platform assumptions remain unchallenged in `Rev 2.0`:
  1. **`rx_loop` empty-read `wait(1, MSEC)` spin (`brain_protocol.py:306-309` `[EVIDENCE]`):** If `sys.stdin.readline(65)` returns `""` non-blockingly when idle on `IQ2_1_0_0_21`, `rx_loop` wakes at **`1000 Hz`** during silence, potentially adding VEXos scheduler overhead against `main()`'s new `10 ms` tick. Stage 1 `T4D-008` must measure whether `readline(65)` blocks or spins and test `wait(2–5, MSEC)` if spinning!
  2. **`Motor.temperature()` IQ2 hardware fidelity (`vex.py:2263` `[DOC]`):** Official stub defines `Motor.temperature()`, just as it defines `Brain.battery.temperature()` (`"not available on IQ2"` at `vex.py:1091`) and `brain.buttonCheck` (failed at runtime in Phase 2 `[EVIDENCE]`). Whether IQ Smart Motors actually report calibrated °C (vs. stepped/constant values) is **`[HYPOTHESIS]`** and must be verified in Stage 2 `T4D-019`/`T4D-026`!
  3. **`Motor(port, ...)` instantiation on an empty Smart Port:** Whether constructing `Motor(Ports.PORT1, False)` with nothing plugged in succeeds silently or throws an exception on `IQ2_1_0_0_21` is **`[HYPOTHESIS]`** (`T4D-007`).
  4. **Host `find_iq2_user_port()` (`vexbridge_client.py:39, 64` `[EVIDENCE]`):** Auto-discovery sorts `/dev/cu.usbmodem*` and returns `ports[-1]`. If any unrelated USB CDC device (e.g., microcontroller or modem) is plugged into the Mac simultaneously, `ports[-1]` could select the wrong device or bypass the `ports[0]` Comm-port refusal guard!
- **Recommended Correction (`C3-10`):** Add Stage 1 checks for `readline(65)` blocking vs. spinning and empty-port `Motor()` construction (`T4D-007`/`T4D-008`), Stage 2 check for real `Motor.temperature()` readings (`T4D-019`), and harden `find_iq2_user_port()` in `v0.4.0` to map `VID 0x2888 / PID 0x0200` directly to its exact two `IOCalloutDevice` nodes via `ioreg` (refusing if `!= 2` matching IQ2 ports).

---

### `R3-11` [MEDIUM] — Verification Criteria & Traceability Gaps (`T4D-015`, `T4D-031`/`032`, `ACK_TIMEOUT` Physical Check, RTM Sync)

- **Affected Sections:** `PHASE4D Rev 2.0` §6 (`T4D-002`, `T4D-015`, `T4D-026`, `T4D-031`, `T4D-032`), §8; `PHASE4_REVISION_TRACEABILITY.md`.
- **Rationale:**
  1. **Unmerged Audit-2 Tracking:** `AUD-R2-01`..`08` are absent from `PHASE4_REVISION_TRACEABILITY.md`, splitting requirements tracking across two documents.
  2. **Missing Quantitative Pass Criteria:**
     - `T4D-015` specifies "`~30 RPM`" with no tolerance or measurement instrument (should specify: `MSTAT` reported `velocity(RPM)` within `30 ± 5 RPM` AND 60 fps video tape-flag count `25–35 RPM`).
     - `T4D-031` / `T4D-032` (Stage 5 `50%`/`75%`/`100%` floor stops) specify only qualitative *"well short of arena barrier"* — must define quantitative stopping bound (`d_stop <= d_arena_radius - 0.50 m` AND `0` chassis tip-over/wheel-lift).
  3. **No Physical `ACK_TIMEOUT` Test:** `SAC-10` (`300 ms` `ACK_TIMEOUT`) is only tested in Stage 0 host mock (`T4D-002`), never over a live USB CDC link in Stage 1 (e.g., running a Stage 1 diagnostic probe that suppresses `OK D` replies for `400 ms` to prove host trips `ACK_TIMEOUT` and Brain watchdog independently stops!).
  4. **Untested Real Low-Battery Sensing (`T4D-011`):** Stage 1 should verify `brain.battery.voltage(MV)` matches a multimeter or Brain dashboard reading on both a charged pack (`>= 7.4 V`) and a partially depleted pack (if available), rather than relying solely on USB-only `0 mV`.

---

## 4. Separation of Software-Verifiable vs. Physical-Hardware-Required Properties

To prevent overclaiming what Stage 0 unit tests can prove vs. what strictly demands physical IQ2 hardware evidence:

| Property / Requirement | Software-Verifiable (Stage 0 Host / Mocked Brain) | Requires Physical Hardware Evidence (Stages 1–5) |
|---|---|---|
| **SPSC ring index ownership, overflow (`RX_OVERFLOW`), FIFO+`S` batch preemption (`C3-01`), `rx_fault_flag`** | **YES** (`T4D-005` + static AST audit) | **Concurrent `stdin`/`stdout` across VEX `Thread`s & `10 vs 15 ms` tick RTT/jitter (`OPEN-01`, `OPEN-02`, `T4D-008`)** |
| **Proportional speed scaling math (`C-4`), per-side zero dispatch (`C3-05`), asymmetric `dt_ms` slew (`C3-08`)** | **YES** (`T4D-005` exact math & boundary cases) | **Physical RPM ratio on elevated chassis (`T4D-023`) & floor steering feel/pitch stability (`T4D-027`, `T4D-031`)** |
| **Wrap-safe & negative-delta timer logic (`C-7` `TIMER_FAULT`)** | **YES** (`T4D-005` synthetic boundary & negative jumps) | **Actual `IQ2_1_0_0_21` timer bit-width/modulus & short-term monotonicity (`T4D-013`)** |
| **Two-tier battery state machine (`6600 mV` arm, `3× < 6000 mV` debounce, `OVER_TEMP` `55 °C`)** | **YES** (`T4D-005` mocked sensor inputs) | **USB-only `voltage(MV)` (`T4D-011`), rapid-reversal sag (`T4D-026`), VEXos brownout floor (`R3-09`), real `Motor.temperature()` fidelity (`R3-10`)** |
| **Host `300 ms` `ACK_TIMEOUT`, `EVT READY`/`MOTOR_FAULT`, `CFG` gate, `SIGHUP`/`SIGTSTP`, `"\nS\n"` framing** | **YES** (`T4D-002`, `002b`, `003`, `004`, `006`) | **Live USB CDC `IXON=0`/no-`tcdrain()` stability (`T4D-009`), live `ACK_TIMEOUT` check (`R3-11`), real Brain restart (`T4D-021`)** |
| **30 Hz vs. 40 Hz transport ceiling with live motors (`C-2`)** | **NO** (host mocks cannot model Cortex-M4 CPU or 64 B USB CDC FIFO) | **REQUIRED (`T4D-007`, `T4D-008`, `T4D-019`, `T4D-025`, `T4D-033`)** |
| **Smart Motor API existence/µs latency, `PERCENT` vs `RPM`, `BRAKE` vs `COAST`, replug torque-cap reset (`R3-03`)** | **NO** (stub `vex.py` previously diverged from runtime on `buttonCheck`) | **REQUIRED (`T4D-007`, `T4D-014`..`T4D-016`, `T4D-024`)** |
| **VEXos Smart Port disconnect latency (`t_vexos_unplug_detect`, `R3-06`) & non-motor sensor `installed()` (`Q-4A-2`)** | **NO** | **REQUIRED (`T4D-010`, `T4D-024`)** |
| **VEXos `X` button halt & raw uncaught crash motor stop (`Q-4A-4`)** | **NO** | **REQUIRED (`T4D-020` incl. separate no-`finally` script)** |
| **Physical L/R polarity, floor stopping distance, tip-over stability, & USB-C tether safety** | **NO** | **REQUIRED (`T4D-022`, `T4D-027`..`T4D-032` + Tier 4 physical safeguards)** |

---

## 5. Unresolved Hardware-Dependent Questions (Consolidated Master List)

1. **`HW-Q1` (`OPEN-01`):** Does concurrent `sys.stdin.readline(65)` (`rx_loop`) + `sys.stdout.write()` (`main()`) deadlock or stall inside VEXos `1.0.9.0` / `IQ2_1_0_0_21`, and does `readline(65)` block or spin every `1 ms` when idle?
2. **`HW-Q2` (`OPEN-02`):** What are the exact µs execution costs of `Motor()`, `spin()`, `stop()`, `installed()`, `current()`, `temperature()`, `velocity()`, `set_max_torque()`, `battery.voltage()`, `gc.collect()`, and 1-row `brain.screen.print()` on `IQ2_1_0_0_21`, and what `main()` tick (`10 ms` vs `15 ms`) sustains `30.0 Hz` (and optionally `40.0 Hz`) with `0` drops?
3. **`HW-Q3` (`R3-06`):** What is VEXos's own Smart Port disconnect detection latency (`t_vexos_unplug_detect`) between physically pulling a motor cable and `Motor.installed()` returning `False`?
4. **`HW-Q4` (`Q-4A-2`):** What does `Motor(port).installed()` return when a **non-motor IQ Smart Sensor** is plugged into that port?
5. **`HW-Q5` (`R3-03`):** Does unplugging and replugging a VEX IQ Smart Motor power-cycle its MSP430 and wipe `set_max_torque()` / `set_stopping()` back to `100%` / `COAST`?
6. **`HW-Q6` (`R3-10`):** Does `Motor.temperature()` return calibrated °C on IQ2 Smart Motors, or stepped/constant values?
7. **`HW-Q7` (`OPEN-03`, `R3-09`):** What does `brain.battery.voltage(MV)` report on USB-only power vs. charged battery vs. rapid-reversal load sag, and at what voltage does VEXos itself brown out relative to the proposed `6600/6000 mV` thresholds?
8. **`HW-Q8` (`Q-4A-9`):** Does disabling `IXON`/`IXOFF` and removing `termios.tcdrain()` preserve `100%` TX integrity over `60 s` on physical IQ2 USB CDC, and does `"\nS\n"` cleanly recover after a partial line?
9. **`HW-Q9` (`Q-4A-4`, `Q-4A-8`):** What happens physically to a spinning IQ Smart Motor on (a) VEXos `X` button stop, (b) an unhandled Python exception *without* `try/finally`, and (c) `BrakeType.BRAKE` vs `COAST` stopping distance & pitch stability on the target robot chassis?
10. **`HW-Q10` (`Q-4A-5`):** What is the exact timer modulus and cause of `proc_us = -272` observed in Phase 3D?
11. **`HW-Q11` (`Q-4A-6`, Human Input Needed):** Target physical robot topology (2- vs. 4-motor), exact Smart Ports, wheel diameter, gear-stage parity, tether length, and dedicated non-Slot-7 test slot.

---

## 6. Updated Go / No-Go Recommendation

### Recommendation: **NO-GO FOR IMPLEMENTATION — CONDITIONAL GO FOR `Rev 2.1` CONSOLIDATION ONLY**

- **Do NOT authorize firmware implementation or Stage 0/1 testing from `Rev 2.0` as currently written.** Leaving `AUD-R2-01` (`[A, S]` reordering), `R3-01` (`[D, S]` spurious error), `R3-02` (partial-write swallowing `S\n`), `R3-03` (replugged motor losing torque cap), `R3-04` (unspecified `_cfg_verified` flow), `R3-05` (per-side zero contradiction), `R3-06` (unverified `<= 30 ms` VEXos unplug latency), and `R3-07` (`57/57` legacy suite contradictions) unmerged in the normative specs would force implementers to guess safety-critical behavior.
- **Recommended Next Gate:** With human approval, produce a concise **`Rev 2.1` consolidation** merging `AUD-R2-01`..`08` and `C3-01`..`C3-10` into `PHASE4A`/`4B`/`4D`/`4E` and `PHASE4_REVISION_TRACEABILITY.md`, then submit the unified `Rev 2.1` package (together with human-supplied chassis spec `HW-Q11`) for formal human implementation approval starting at Stage 0 & Stage 1 (zero motors).

---

*End of Phase 4 Third-Pass Adversarial Design Review (`VEXBRIDGE-P4-REV3-001`). Strictly read-only review; zero existing files modified; implementation NOT authorized.*
