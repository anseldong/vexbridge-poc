# VEXBridge Phase 4C — Independent Design & Safety Review

**Document ID:** `VEXBRIDGE-P4C-REV-001`  
**Reviewer Role:** Independent Robotics Safety & Embedded Firmware Reviewer (Adversarial Audit)  
**Documents Reviewed:**
- `PHASE4A_ARCHITECTURE_DESIGN.md` (`VEXBRIDGE-P4A-ARCH-001`)
- `PHASE4B_SAFETY_REQUIREMENTS.md` (`VEXBRIDGE-P4B-SAFE-001`)
- Reference Baseline: `release/vexbridge-0.3.1/` & `brain_protocol.py` & `IQ2_1_0_0_21/vexiq2/stubs/vex.py`  
**Date:** 2026-12-23  
**Review Verdict:** **NO-GO FOR DIRECT IMPLEMENTATION — CONDITIONAL GO ONLY AFTER RESOLVING 6 BLOCKING CORRECTIONS (`REV-01`..`REV-06`) AND COMPLETING STAGE 1–2 HARDWARE PROBES**

---

## Provenance & Verification Legend

- **`[DOC]`** — Official VEX Robotics documentation (`api.vex.com/iq2/home/python`, `kb.vex.com`) and official SDK `IQ2_1_0_0_21/vexiq2/stubs/vex.py` / `manifest.json`.
- **`[EVIDENCE]`** — Direct inspection of `brain_protocol.py`, `release/vexbridge-0.3.1/*`, and Phases 1–3F hardware captures.
- **`[HYPOTHESIS]`** — Unverified runtime behavior on physical IQ2 hardware requiring Stage 1–2 empirical testing.

---

## 1. Review Objective & Methodology

This review adopts a skeptical, adversarial posture to **actively attempt to disprove** the safety and architectural claims made in Phases 4A and 4B. Prior project assumptions (`40 Hz` sustainability, lock-free thread safety, `v0.3.1` host serial handling, `brain.timer` monotonicity, and VEX IQ2 MicroPython API semantics) are treated as **unverified until proven against official VEX documentation and source code**.

---

## 2. Summary of Findings by Severity

| Severity | Count | Finding IDs | Release / Implementation Impact |
|---|---:|---|---|
| **CRITICAL** | **1** | `REV-01` | **Hard Blocker** — Structural race condition allows `rx_loop` to overwrite `SAFE_STOP` back to `ACTIVE` |
| **HIGH** | **5** | `REV-02`, `REV-03`, `REV-04`, `REV-05`, `REV-06` | **Hard Blockers** — 44 Hz CPU/FIFO cliff, blocking `tcdrain()`/`IXON` hang, proportional steering destruction, `EVT READY` reset blind spot, battery sag false trips |
| **MEDIUM** | **4** | `REV-07`, `REV-08`, `REV-09`, `REV-10` | **Required Prior to Stage 4 Floor Drive** — Timer wrap/negative delta root cause & GC pauses, asymmetric motor-unplug reaction window, `SIGTSTP`/App Nap/VS Code contention, `ACK_TIMEOUT` startup false-trip |
| **LOW** | **2** | `REV-11`, `REV-12` | **Recommended Hardening** — Smart Motor firmware alignment check, `play_sound()` blocking prohibition |

---

## 3. Detailed Technical Findings (Adversarial Audit)

### `REV-01` [CRITICAL] — 4A's "Single-Writer Actuator" Design STILL Contains a Fatal Dual-Writer State Machine Race Condition

- **Location:** `PHASE4A_ARCHITECTURE_DESIGN.md` §3.1, §3.3; `PHASE4B_SAFETY_REQUIREMENTS.md` §2.13 (`R-1`, `R-2`), `FMEA-01`.
- **Claim Under Test:** 4A/4B claim that moving `Motor.spin()` / `Motor.stop()` into `main()` and publishing `cmd_setpoint = (l, r, s)` as a tuple "structurally eliminates" dual-thread race conditions on the lock-free IQ2 Brain.
- **Disproof:**  
  In 4A §3.3, **`rx_loop` STILL writes `state = STATE_ACTIVE` and `last_valid_drive_ms = now_ms`**, while **`main()` ALSO writes `state = STATE_SAFE_STOP`** (on watchdog expiration, `MOTOR_FAULT`, `BATT_LOW`, or `OVER_TEMP`). Because `_thread.allocate_lock()` cannot be used on IQ2 MicroPython (`AUD-4`) `[EVIDENCE]`, consider the following interleaving:
  1. `rx_loop` receives `D 80 80 500`, passes `if state == STATE_SAFE_STOP: return` (state is currently `ACTIVE`), and gets preempted by the VEXos RTOS scheduler right before assigning `state = STATE_ACTIVE`.
  2. `main()` runs, detects `MOTOR_FAULT` (unplugged left motor) OR `elapsed >= 250` (`WATCHDOG`), sets `state = STATE_SAFE_STOP`, and calls `stop_all()`.
  3. `rx_loop` resumes and executes `target = (80, 80, 500); last_valid_drive_ms = now_ms; state = STATE_ACTIVE; stop_reason = "NONE"`.
  4. On the next `main()` tick, **`main()` sees `state == STATE_ACTIVE` with a freshly updated `last_valid_drive_ms` and RESTARTS THE MOTORS — SILENTLY ERASING `WATCHDOG` OR `MOTOR_FAULT`!**
- **Why This Matters:** Moving `Motor` calls into `main()` only solved *half* the race. Any shared mutable `state` written by two threads without a mutex has this exact lost-stop bug.
- **Required Correction (`C-1`, BLOCKING):**  
  Redesign the Brain concurrency model to **True Single-Threaded State + SPSC Ring Buffer**:
  - `rx_loop` ONLY calls blocking `sys.stdin.readline(MAX_LINE_LEN + 1)` and writes raw lines into a fixed-size Single-Producer Single-Consumer (SPSC) circular buffer (e.g., 4–8 slots; `rx_loop` writes ONLY `rx_head`, `main()` writes ONLY `rx_tail`). `rx_loop` NEVER parses commands, NEVER touches `state`, NEVER touches `Motor`, and NEVER calls `sys.stdout.write()`.
  - `main()` (ticking at `10 ms` or `15 ms` via `wait()`) drains the SPSC ring buffer, checks watchdog FIRST, parses and validates commands, executes ALL state transitions, drives `DrivetrainHAL`, and writes ALL `sys.stdout.write()` responses!
  - **Bonus Safety Win:** This ALSO **completely eliminates `AUD-4`** (the lock-free `rx_in_handler` stdout race) because `sys.stdout.write()` becomes 100% single-threaded!
  - *(Stage 1 must benchmark `10 ms` vs `15 ms` `main()` polling latency on physical IQ2 hardware to confirm RTT stays acceptable `[HYPOTHESIS]`.)*

---

### `REV-02` [HIGH] — 4A Assumes `40 Hz` Survives Added Motor I/O & Faster `main()` Tick Despite Only `~3.5 ms` Headroom to the Proven `44 Hz` FIFO Cliff

- **Location:** `PHASE4A_ARCHITECTURE_DESIGN.md` §1, §5.2; `PHASE4B_SAFETY_REQUIREMENTS.md` `FMEA-08`, `SAC-11`.
- **Evidence & Disproof:**
  - In `PHASE3C_RESULTS.md` §4 (`24,000` frames at `40.0 Hz`, **zero motors**, `main()` at `25 ms` tick), Brain processing alone averaged `12.068 ms` (`P95 = 16.975 ms`, `max = 22.324 ms`) and RTT averaged `21.513 ms` (`P95 = 26.025 ms`, `max = 30.601 ms`) `[EVIDENCE]`.
  - In `PHASE2_RESULTS.md` §3–4, `50 Hz` (`20 ms` period) **saturated the ~44 Hz ceiling** and overflowed the 64-byte USB CDC RX FIFO (`3` malformed frames, `30` missing ACKs, RTT climbed to `206.59 ms`) `[EVIDENCE]`.
  - That means the placeholder system at `40 Hz` (`25 ms` period) already operates at **~86%–91% of its empirical throughput ceiling**, leaving only `~3.5 ms` of mean cycle headroom!
  - Yet 4A proposes: (a) increasing `main()` wakeup frequency from `40 Hz` (`25 ms`) to `50 Hz` (`20 ms`), AND (b) executing 2–4 `Motor.spin()` / `Motor.stop()` calls plus `5 Hz` `installed()`/`temperature()`/`current()`/`battery.voltage()` calls on the same single-core Cortex-M4!
  - If Motor API calls add even `3–4 ms` per cycle, **40 Hz WILL silently cross the 44 Hz FIFO cliff**, causing RX overruns and delayed E-stops!
- **Required Correction (`C-2`, BLOCKING):**
  1. Lower the default Phase 4 bring-up and floor-test publishing rate to **`30.0 Hz`** (`33.33 ms` period — verified in Phase 2 at `20.83 ms` mean RTT, leaving `~12.5 ms` headroom `[EVIDENCE]`).
  2. Require explicit Stage 1 & Stage 2 timing measurements (`Motor.spin()`, `Motor.stop()`, `Motor.installed()`, telemetry getters in `µs`) and a `>= 60 s` zero-error endurance test BEFORE permitting `40.0 Hz` with live motors.
  3. If `40.0 Hz` is desired long-term with motors, evaluate suppressing per-frame `OK D` ACKs (e.g., ACK every 2nd or 4th frame) ONLY in a future protocol revision, NOT by crowding the 64-byte RX FIFO.

---

### `REV-03` [HIGH] — Latent Blocking `termios.tcdrain()` + `IXON` Software Flow-Control Hang in `vexbridge_client.py`

- **Location:** `release/vexbridge-0.3.1/vexbridge_client.py:145, 194` (inherited unexamined by 4A §8.1 & 4B §2.12).
- **Evidence & Disproof:**
  - `vexbridge_client.py:145` configures the macOS serial port with `termios.IXON | termios.IXOFF` (XON/XOFF software flow control) `[EVIDENCE]`.
  - `vexbridge_client.py:194` calls **`termios.tcdrain(self.fd)`** on **every single `send_raw()` call** (`D`, `S`, `A`, `P`) `[EVIDENCE]`.
  - `termios.tcdrain()` is an **unbounded blocking syscall**! If any stray `0x13` (`XOFF`) byte is ever received from serial line noise, USB glitch, or Brain VM boot output, macOS kernel TTY suspends TX, and **`send_raw("D ...")` or `send_raw("S\n")` will block indefinitely inside `tcdrain()`**, completely freezing the host event loop (disabling Stadia `B`, `Stadia`, and keyboard E-stops until the Brain watchdog trips `250–270 ms` later — or worse, hanging `shutdown()` forever)!
  - Furthermore, VEXBridge's ASCII protocol (`D`, `S`, `A`, `P`) never emits `XON`/`XOFF` bytes intentionally, and `O_NONBLOCK` is already set on `self.fd`!
- **Required Correction (`C-3`, BLOCKING):**
  1. Audit whether `VEXOS_IQ2_1_0_9_0` USB CDC actually requires `IXON`/`IXOFF` (USB CDC-ACM has native USB NAK hardware flow control `[DOC]` — verify in Stage 1 `[HYPOTHESIS]`).
  2. Never block unboundedly in `termios.tcdrain(self.fd)` on the E-stop / control loop without a bounded timeout or non-blocking write verification; if `tcdrain()` is removed or bounded, verify zero regressions on 40 Hz/30 Hz TX integrity in Stage 1.

---

### `REV-04` [HIGH] — 4A's Hard Clamp on `max_speed_pct` Breaks Differential Steering Curvature

- **Location:** `PHASE4A_ARCHITECTURE_DESIGN.md` §4, §6.1 (`"max_speed_pct": 30 # Hard output clamp on Brain`).
- **Disproof:**
  - Suppose Stage 4 sets `max_speed_pct = 30` as a hard clamp `clamp(val, -30, +30)`.
  - Operator pushes forward (`+0.80`) and turns right (`+0.40`): `stadia_input_mapper.py` outputs `left_pct = +100`, `right_pct = +40` `[EVIDENCE]`.
  - Independent hard clamping produces `left_out = +30`, `right_out = +30` — **ZERO TURNING DIFFERENTIAL!** The robot drives **straight into an obstacle** while the operator is actively steering right to avoid it!
- **Required Correction (`C-4`, BLOCKING):**  
  Implement Brain-side speed limiting as **proportional scaling** preserving differential turn ratios:
  ```python
  left_scaled  = (left_pct  * max_speed_pct) // 100
  right_scaled = (right_pct * max_speed_pct) // 100
  ```
  (with final defense-in-depth clamp `[-max_speed_pct, +max_speed_pct]`). Now `(100, 40)` scales to `(30, 12)` — preserving the exact `2.5:1` turn ratio at `30%` max speed!

---

### `REV-05` [HIGH] — Host `v0.3.1` Ignores `EVT READY` on Mid-Session Brain Reboot, Creating a Reset Detection Gap

- **Location:** `PHASE4A_ARCHITECTURE_DESIGN.md` §5.1, §7.4; `release/vexbridge-0.3.1/stadia_vexbridge.py:223-256`.
- **Evidence & Disproof:**
  - `stadia_vexbridge.py:243-256` ONLY inspects `OK D `, `EVT WATCHDOG_STOP `, and `ERR ` `[EVIDENCE]`. It **silently drops** `EVT READY ...` and any new `EVT MOTOR_FAULT ...`!
  - If the Brain reboots while USB stays enumerated and host is in `READY` (not sending `D` frames yet), the Brain emits `EVT READY SAFE_STOP <boot_id>` — and the host stays in `READY` thinking the Brain is still armed! When the operator later deflects the stick, the first `D` fails with `ERR NOT_ARMED` (fail-safe on Brain, but confusing operator UX and silent desync during `READY`).
  - Additionally, 4A's `boot_id = brain.timer.system() & 0xFFFF` can easily collide across two cold boots (both execute `main()` at nearly identical uptime milliseconds after VEXos boot!).
- **Required Correction (`C-5`, BLOCKING):**
  1. Host `_harvest_brain_lines()` MUST explicitly handle **ALL** `EVT ` lines: `EVT READY` → immediately force `SAFE_STOP("BRAIN_RESET")`; `EVT MOTOR_FAULT` → immediately force `SAFE_STOP("BRAIN_MOTOR_FAULT")`; unknown `EVT ` → log warning.
  2. Replace `brain.timer.system() & 0xFFFF` with a higher-entropy boot nonce (e.g., `brain.timer.system_high_res() ^ (brain.battery.voltage(MV) << 8)`) OR treat ANY `EVT READY` receipt as an unconditional reset event regardless of ID value.
  3. Define explicit protocol compatibility behavior when host sends `C\n` (`CFG`) to an older `v0.3.1` Brain (which replies `ERR MALFORMED`): Phase 4 motor host MUST **refuse to arm** if `CFG` is missing or reports `placeholder` mode when expecting motor mode, preventing accidental cross-version mismatch!

---

### `REV-06` [HIGH] — Un-Debounced `min_battery_mv = 6400` Will Cause Nuisance Trips Under Motor Inrush, and USB-Only Power Behavior Is Unverified

- **Location:** `PHASE4A_ARCHITECTURE_DESIGN.md` §6.1, §7.1; `PHASE4B_SAFETY_REQUIREMENTS.md` `FMEA-13`, `SAC-05`.
- **Disproof:**
  - A 2S 7.2 V Li-ion IQ2 battery `[DOC]` under simultaneous 2- or 4-motor start/reversal inrush current experiences transient internal-resistance voltage sag (`50–150 ms`). Tripping `SAFE_STOP("BATT_LOW")` on a single `5 Hz` reading `< 6400 mV` risks abruptly stopping the robot during normal turns, training operators to distrust safety alarms.
  - Conversely, 4A/4B did not specify what `brain.battery.voltage(VoltageUnits.MV)` returns when the Brain is plugged into USB-C **without a battery installed** (or with an unseated battery), nor whether `Motor.installed()` returns `True` or `False` without battery power `[HYPOTHESIS]`.
- **Required Correction (`C-6`, BLOCKING):**
  1. Use a **two-threshold, debounced battery policy**:
     - **Arming gate (`A <seq>`):** Require resting voltage `>= 6600 mV` (`6.6 V`) so a depleted or missing battery cannot arm.
     - **Runtime trip (`ACTIVE`):** Require **3 consecutive `5 Hz` samples (`600 ms`)** below `6000 mV` (`6.0 V`) before latching `SAFE_STOP("BATT_LOW")` (displaying a low-battery warning on LCD/HUD below `6500 mV`).
  2. Empirically measure `brain.battery.voltage(MV)`, `capacity()`, and `Motor.installed()` both with and without battery inserted in Stage 1 (`Q-4A-7`).

---

### `REV-07` [MEDIUM] — Unresolved Negative High-Res Timer Delta (`proc_us = -272`) & MicroPython GC Pause Risk

- **Location:** `PHASE3D_RESULTS.md:102` `[EVIDENCE]`; `PHASE4A_ARCHITECTURE_DESIGN.md` §9 (`Q-4A-5`); `PHASE4B_SAFETY_REQUIREMENTS.md` `FMEA-09`.
- **Issue:**  
  Phase 3D recorded `proc_us = -272` on physical IQ2 hardware `[EVIDENCE]`, proving `brain.timer.system_high_res()` is NOT strictly monotonic across all samples (likely 31-bit MicroPython small-int wraparound at `2^30 - 1 µs ≈ 1,073.7 s ≈ 17.9 min`, or signed 32-bit wrap at `~35.8 min`, or a VEXos timer-read glitch). While `brain.timer.system()` (ms) wraps much later (~12.4 days if 31-bit signed), a naive `now_ms - last_valid_drive_ms >= WATCHDOG_MS` comparison fails catastrophically if `now_ms` ever wraps negative or glitches backward!
  Additionally, `brain_protocol.py` allocates fresh strings/lists on every 40 Hz frame (`line.split()`, `.format(...)`) `[EVIDENCE]`; under MicroPython's stop-the-world GC, heap fragmentation over 10+ minutes with added motor telemetry could introduce multi-millisecond GC pauses `[HYPOTHESIS]`.
- **Required Correction (`C-7`, Pre-Stage 4):**
  - Implement wrap-safe / backward-jump-safe elapsed calculation: if `now_ms < last_valid_drive_ms` (unexpected backward jump), compute modular delta or fail-safe (never allow negative elapsed time to suppress watchdog forever!).
  - Measure max supervisor tick jitter (`max_tick_ms`) and `gc.mem_free()` over a 5-minute Stage 1/3 stress run; invoke controlled `gc.collect()` only during `SAFE_STOP` / `READY` if needed (never unpredictably inside `ACTIVE` without measuring its duration).

---

### `REV-08` [MEDIUM] — `5 Hz` (`200 ms`) Motor-Disconnect Poll Leaves an Asymmetric Single-Side Spin Window

- **Location:** `PHASE4A_ARCHITECTURE_DESIGN.md` §5.2; `PHASE4B_SAFETY_REQUIREMENTS.md` §2.9, `SAC-07`.
- **Issue:**  
  If one drivetrain motor cable unplugs at full speed while `installed()` is polled at `5 Hz`, the opposite side drives unopposed for up to `200 ms` — enough to whip the robot sideways into an obstacle or wrap the USB tether around a wheel.
- **Required Correction (`C-8`, Pre-Stage 4):**  
  Benchmark `Motor.installed()` cost in Stage 1 (`Q-4A-1`). If `installed()` takes `< 150 µs` per motor (as expected for a local VEXos port-status register read `[HYPOTHESIS]`), poll `installed()` on **every `main()` tick (`20–50 Hz`)**, cutting single-motor-disconnect reaction time from `200 ms` to `<= 25 ms`, while keeping heavier thermal/current/LCD polling at `5 Hz`.

---

### `REV-09` [MEDIUM] — Missing Host Operational Failure Modes: `SIGTSTP` (`Ctrl-Z`), macOS App Nap / Sleep, and VS Code Serial Port Re-Capture

- **Location:** `PHASE4B_SAFETY_REQUIREMENTS.md` §2.1, §2.2; `PHASE1_RESULTS.md` §5.1 `[EVIDENCE]`.
- **Issue:**
  1. `stadia_vexbridge.py:565-566` traps `SIGINT` and `SIGTERM`, but does **NOT** trap `SIGTSTP` (`Ctrl-Z`) or `SIGHUP` (terminal window closed) `[EVIDENCE]`. Pressing `Ctrl-Z` suspends the host mid-drive without sending `S\n`.
  2. macOS App Nap / idle sleep can throttle Python timers if the terminal loses focus or the screen sleeps during testing.
  3. Phase 1 proved VS Code (`vexrobotics.vexcode` v`0.8.2026020401`) holds `/dev/tty.usbmodem103` open due to an extension bug `[EVIDENCE]`. Starting VS Code during a floor test can cause port contention.
- **Required Correction (`C-9`, Pre-Stage 4):**
  - Register `SIGHUP` handler to invoke `shutdown()`, and ignore or map `SIGTSTP` to `shutdown()` in `stadia_vexbridge.py` Phase 4.
  - Mandate in Phase 4D Pre-Test Checklist: close VS Code completely (verify `lsof` clear), run macOS host with `caffeinate -d -i` (or disable sleep), and keep terminal foregrounded.

---

### `REV-10` [MEDIUM] — Host `ACK_TIMEOUT` Deadman (`250 ms`) Lacks Exact State Reset & Re-Entry Rules

- **Location:** `PHASE4B_SAFETY_REQUIREMENTS.md` §2.12, `SAC-10`.
- **Issue:**  
  4B specifies `if (t_now - last_ack_time) >= 0.250 s` while `ACTIVE`, trip `ACK_TIMEOUT`. Without specifying initialization of `last_ack_time` upon entering `ACTIVE`, transitioning from `READY` (where `0` `D` frames are sent for seconds/minutes) to `ACTIVE` will immediately false-trip `ACK_TIMEOUT` on Tick 1! Furthermore, `250 ms` may be tight if macOS briefly stalls `select()` for `100 ms` + `39 ms` RTT `[EVIDENCE]`; `300 ms` (or `>= 5` consecutive unacked ticks after first `D` in `ACTIVE`) should be clearly specified and initialized to `t_active_entry` when entering `ACTIVE`.
- **Required Correction (`C-10`, Pre-Stage 4):**  
  Initialize `_active_ack_deadline_base = t_now` on every `READY -> ACTIVE` transition, update it on every matched `OK D`, and trip `SAFE_STOP("ACK_TIMEOUT")` if `(t_now - _active_ack_deadline_base) >= 0.300 s` (still tight enough to halt host TX within `~50 ms` of Brain watchdog) with unit tests in `test_phase4_host.py`.

---

### `REV-11` [LOW] — Smart Motor Internal Firmware Mismatch Risk Not Addressed in Pre-Test Checklist

- **Location:** `PHASE4A_ARCHITECTURE_DESIGN.md` §2.1; `PHASE4B_SAFETY_REQUIREMENTS.md` §2.9.
- **Evidence:** Official VEX support documentation (`vexforum.com` / `kb.vex.com`) notes that mismatched Smart Motor firmware vs VEXos Brain firmware can cause erratic stopping or direction behavior `[DOC]`.
- **Required Correction (`C-11`):** Add mandatory "VEXos Update All Components (Brain + all connected Smart Motors)" verification to the Phase 4D Pre-Test Inspection checklist.

---

### `REV-12` [LOW] — `Brain.play_sound()` Blocking Risk Inside Supervisor Loop

- **Location:** `PHASE4A_ARCHITECTURE_DESIGN.md` §2.2, §4.
- **Issue:** `brain.play_sound()` blocking duration on `IQ2_1_0_0_21` is unverified `[HYPOTHESIS]`. Calling a blocking sound API inside `main()` would stall the watchdog and actuator loop.
- **Required Correction (`C-12`):** Prohibit `play_sound()` in Phase 4 MVP firmware unless Stage 1 empirically proves execution time `< 2 ms` non-blockingly, and if ever used, invoke ONLY after `stop_all()` completes.

---

## 4. VEX IQ Gen 2 Platform API Audit Checklist (4A/4B vs. Official `IQ2_1_0_0_21` SDK)

| API Claim in 4A/4B | Official SDK (`vex.py` / `python_vm.bin`) Verdict | Status |
|---|---|---|
| `DriveTrain` lacks independent `(left_pct, right_pct)` control | Confirmed (`vex.py:4757-5050` has only `drive()` and `turn()`) `[DOC]` | **VERIFIED** |
| `GearSetting` is NOT used on IQ2 (`Motor(port, reverse)` or `Motor(port, ratio, reverse)`) | Confirmed (`vex.py:242` *"not used on this platform"*; `vex.py:1925-1928`) `[DOC]` | **VERIFIED** |
| `Motor.spin()` defaults to `VelocityUnits.RPM`, requiring explicit `PERCENT` | Confirmed (`vex.py:2043`) `[DOC]` | **VERIFIED** |
| `Motor.__init__` defaults to `BrakeType.COAST`, requiring explicit `BRAKE`/`COAST` | Confirmed (`vex.py:1935, 2153`) `[DOC]` | **VERIFIED** |
| `Motor.installed()` exists, `MotorGroup.installed()` does NOT | Confirmed (`vex.py:1939`, `python_vm.bin`, `vex.py:4328-4743`) `[DOC]` | **VERIFIED** |
| `MotorGroup` telemetry (except `.current()`) reads only `_motors[0]` | Confirmed (`vex.py:4657-4730`) `[DOC]` | **VERIFIED** |
| `Brain.battery.temperature()` is unavailable on IQ2 | Confirmed (`vex.py:1091`) `[DOC]` | **VERIFIED** |
| `Brain.buttonCheck` unreliable on `IQ2_1_0_0_21` | Confirmed conflict: present in stub/VM symbols `[DOC]` vs `hasattr==False` runtime failure `[EVIDENCE]` | **VERIFIED (Prohibited until Stage 1 probe)** |
| `Motor.spin()` / `stop()` / `installed()` runtime latency fits 40 Hz budget | **UNVERIFIED** (`[HYPOTHESIS]`, challenged in `REV-02`) | **OPEN — Stage 1/2 Gate** |
| VEXos stops spinning motors on unhandled Python exception or `X` button | **UNVERIFIED** (`[HYPOTHESIS]`, `Q-4A-4`) | **OPEN — Stage 2 Gate** |

---

## 5. Required Corrections Summary (Before Implementation Approval)

| ID | Linked Finding | Mandatory Change Before Code Implementation | Gate |
|---|---|---|---|
| **C-1** | `REV-01` (CRITICAL) | Replace dual-writer `state` with SPSC ring buffer (`rx_loop` reads lines only; `main()` owns parsing, state machine, watchdog, `DrivetrainHAL`, and `sys.stdout.write`). | **BLOCKING** |
| **C-2** | `REV-02` (HIGH) | Default Phase 4 bring-up rate to **`30.0 Hz`**; require Stage 1/2 timing & 60 s endurance proof before unlocking `40.0 Hz`. | **BLOCKING** |
| **C-3** | `REV-03` (HIGH) | Audit/remove unbounded blocking `tcdrain()` + unnecessary `IXON`/`IXOFF` hang risk in `vexbridge_client.py` (verify in Stage 1). | **BLOCKING** |
| **C-4** | `REV-04` (HIGH) | Implement Brain `max_speed_pct` as **proportional scaling** (`pct * cap // 100`), NOT independent hard clamping. | **BLOCKING** |
| **C-5** | `REV-05` (HIGH) | Handle `EVT READY` & `EVT MOTOR_FAULT` in host `_harvest_brain_lines()`, use higher-entropy `boot_id`, and require `CFG` version/mode verification before arming. | **BLOCKING** |
| **C-6** | `REV-06` (HIGH) | Use two-tier debounced battery threshold (`>= 6600 mV` arm gate; `3×` consecutive `< 6000 mV` runtime trip) + verify USB-only battery voltage in Stage 1. | **BLOCKING** |
| **C-7..C-12** | `REV-07..12` (MED/LOW) | Wrap-safe timer arithmetic + GC jitter measurement; `20–50 Hz` `installed()` poll if cheap; `SIGHUP`/`SIGTSTP` + `caffeinate` + VS Code closed; exact `ACK_TIMEOUT` (`300 ms`) active-entry reset; Smart Motor firmware update check; prohibit `play_sound()` in MVP. | **PRE-STAGE 4** |

---

## 6. Independent Go / No-Go Recommendation

### Verdict: **NO-GO FOR IMMEDIATE IMPLEMENTATION / CONDITIONAL GO FOR PHASE 4D PRE-MOTOR VERIFICATION ONLY AFTER APPLYING `C-1` THROUGH `C-6`**

**Rationale:**
1. **Strengths:** Phases 4A and 4B correctly identified critical VEX IQ2 platform realities (`DriveTrain` unsuitability, `GearSetting` non-use, default `RPM`/`COAST` traps, `MotorGroup` telemetry blind spots, `Brain` booting to `SAFE_STOP("BOOT")`, and independent physical safeguards).
2. **Why Direct Implementation Is Blocked (`NO-GO` as currently written):** `REV-01` (dual-writer `state` race capable of erasing `WATCHDOG`/`MOTOR_FAULT`), `REV-02` (`40 Hz` assumption with `3.5 ms` headroom), `REV-03` (blocking `tcdrain()`/`IXON` hang), `REV-04` (clamping breaks steering), `REV-05` (`EVT READY` ignored on host), and `REV-06` (undebounced battery cutoff) are concrete engineering defects that MUST be fixed in the revised architecture before writing motor-control code.
3. **Path to Conditional `GO`:** Once a human engineer approves incorporating **`C-1` through `C-6`** into the Phase 4 design specification, the project is cleared to enter **Phase 4D Stage 0 (Host-only)** and **Stage 1 (Brain-only, ZERO motors connected)** to empirically resolve the remaining `[HYPOTHESIS]` unknowns (`Q-4A-1`..`Q-4A-9`) before any motor is plugged in.

---

*End of Phase 4C Independent Design Review (`VEXBRIDGE-P4C-REV-001`). Strictly planning/review only; zero code or hardware touched.*
