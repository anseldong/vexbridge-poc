# VEXBridge — Phase 3C Safety Architecture Audit

**Date:** 2026-12-23  
**Scope:** Full line-by-line audit of all 5 safety-critical runtime modules (non-actuating; zero motors/actuators connected; Phase 2 & Phase 3B source files preserved unmodified):
- [stadia_input_mapper.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_input_mapper.py)
- [stadia_safety.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_safety.py)
- [stadia_vexbridge.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_vexbridge.py)
- [vexbridge_client.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/vexbridge_client.py)
- [brain_protocol.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/brain_protocol.py)

---

## 1. Phase 3B Reporting Discrepancy Reconciliation

Before evaluating new fault tests, all 4 Phase 3B reporting discrepancies were audited directly against source code and raw JSON telemetry:

1. **8/8 `bench_checks` vs. 9 Table Rows:**
   - `stadia_vexbridge.py` defines **8** boolean keys in `BridgeMetrics.bench_checks`: `ready_to_active`, `estop_via_b`, `estop_via_stadia`, `rearm_via_menu_centered`, `rearm_rejected_off_center`, `disconnect_to_safe_stop`, `reconnect_stays_safe_stop`, and `sustained_40hz_no_errors`.
   - Section 3 of `PHASE3B_RESULTS.md` displayed **9** rows because it included a 9th row (*"Graceful shutdown (`q`) sends E-stop"*) backed by `transitions[-1]` (`SHUTDOWN_ESTOP`) rather than a 9th key in `bench_checks`.
   - **Resolution:** Accurate count is **8/8 tracked `bench_checks` flags + 1 additional verified `SHUTDOWN_ESTOP` transition** (= 9 verified bench observations).
2. **`proc_us` Unit Verification (Microseconds vs. Milliseconds):**
   - `brain_protocol.py` lines 124 and 204 compute `proc_us = brain.timer.system_high_res() - t0_us`.
   - Per VEX IQ2 `vex.py`, `brain.timer.system_high_res()` returns **microseconds (µs)**.
   - Raw JSON `brain_proc_us` stores **microseconds** (Phase 3B capture: `mean = 12267.681 µs`, `median = 12141.0 µs`, `min = 5739.0 µs`, `max = 20748.0 µs`; subsequent 820-sample run: `mean = 10367.855 µs`).
   - `PHASE3B_RESULTS.md` converted these values to milliseconds (`12.268 ms`) while labeling the row `"Brain Processing (proc_us)"`, creating an ambiguous unit label. **Resolution:** Always display raw `µs` alongside `ms` (e.g., `12,268 µs / 12.268 ms`) and rename `summarize_ms` / metric labels clearly in reports.
3. **`brain_protocol.py` Source Change Record:**
   - During Phase 3B (at explicit user request to fix clipped text on the 160×108 px IQ2 LCD), `brain_protocol.py` received a **display-only source modification**:
     - Added `FontType` import (line 37),
     - Added `brain.screen.set_font(FontType.MONO12)` (line 332),
     - Compacted the two LCD `brain.screen.print(...)` strings in `main()` (lines 348 and 351).
   - **Preserved unchanged:** All protocol opcodes (`D`, `S`, `A`, `P`), line framing (`MAX_LINE_LEN = 64`), strict integer parsing, range checks, sequence monotonicity, `INIT/READY/ACTIVE/SAFE_STOP` state machine, and `250–275 ms` supervisor watchdog.
4. **Telemetry Overwrite Finding on `phase3b_bench_capture.json`:**
   - Inspecting `phase3b_bench_capture.json` at the start of Phase 3C revealed it now contains a **subsequent 31.37 s / 820-drive session** (`drives_sent=820, drives_acked=820, brain_errors=0, rtt_ms.mean=19.835 ms, brain_proc_us.mean=10367.855 µs, bench_checks=4/8`) because `stadia_vexbridge.py` defaults `--save-json` to the fixed filename `phase3b_bench_capture.json` and overwrites it on every run.
   - **Audit Action:** Documented transparently as a release-hardening finding (CLI tools should default to timestamped output paths so prior benchmark evidence is never overwritten).

---

## 2. Complete State-Transition & Command-Transmission Audit

### 2.1 Every Condition That Transitions Host to `SAFE_STOP` (E-Stop State)
| Source | Exact Code Path | Trigger Condition |
|---|---|---|
| Startup default | `SafetyController.__init__` (`stadia_safety.py:42`) | Defaults to `SAFETY_SAFE_STOP` |
| Session init | `StadiaVEXBridge.initialize_session` (`stadia_vexbridge.py:170-180`) | Brain not `READY`, or controller not connected, or sticks not centered |
| Primary E-Stop button | `SafetyController.update` (`stadia_safety.py:86`) | `snap.btn_b_pressed` (Stadia Button 1 `B` or `JOYBUTTONDOWN` btn 1) |
| Backup E-Stop button | `SafetyController.update` (`stadia_safety.py:86`) | `snap.btn_stadia_pressed` (Stadia Button 5 `Stadia` or `JOYBUTTONDOWN` btn 5) |
| Keyboard backup E-Stop | `SafetyController.update` (`stadia_safety.py:86`) via `stadia_vexbridge.py:415` | Host TTY `Space`, `s`, `S`, `e`, `E`, or `Esc` (`\x1b`) |
| Controller USB disconnect | `SafetyController.update` (`stadia_safety.py:118`) | `snap.disconnected_event` (`JOYDEVICEREMOVED` for `active_instance_id`) or `not snap.connected` |
| Controller read failure | `StadiaInputMapper.poll` (`stadia_input_mapper.py:310-319`) | Exception in `get_axis()` / `get_button()` → `_detach()` → `disconnected_event=True` → `SAFE_STOP` |
| Brain watchdog event | `StadiaVEXBridge._harvest_brain_lines` (`stadia_vexbridge.py:143-147`) | Brain emits `EVT WATCHDOG_STOP ...` → `safety.force_safe_stop("BRAIN_WATCHDOG")` |
| Brain `ERR NOT_ARMED` | `StadiaVEXBridge._harvest_brain_lines` (`stadia_vexbridge.py:148-152`) | Brain emits `ERR NOT_ARMED ...` → `safety.force_safe_stop("BRAIN_NOT_ARMED")` |
| Brain `STAT SAFE_STOP` | `SafetyController.sync_from_brain_state` (`stadia_safety.py:56`) | Authoritative `STAT SAFE_STOP` from Brain |

### 2.2 Every Condition That Transmits `S\n`
1. `StadiaVEXBridge.initialize_session` (`stadia_vexbridge.py:173`): If Brain was already `ACTIVE` at startup, immediately calls `self.client.estop()`.
2. `StadiaVEXBridge.step` (`stadia_vexbridge.py:224-239`): Whenever `SafetyDecision.send_estop` is `True`:
   - Button `B` pressed/rising,
   - Button `Stadia` pressed/rising,
   - Keyboard E-stop (`Space`/`s`/`e`/`Esc`),
   - Controller disconnect (`disconnected_event=True` or `not connected` while not already stopped).
3. `StadiaVEXBridge.shutdown` (`stadia_vexbridge.py:322-331`): Always calls `self.client.estop(timeout=0.3)` if `self.client.fd is not None`.
4. `VEXBridgeSerialClient.close(send_estop=True)` (`vexbridge_client.py:166-170`): Sends `S\n` directly before `os.close(fd)` on clean close.

### 2.3 Every Condition That Transmits `A <seq>\n`
**Exactly one path in the entire Stadia runtime:**
- `StadiaVEXBridge.step` (`stadia_vexbridge.py:242-259`) when `SafetyDecision.send_arm` is `True`, which ONLY occurs in `SafetyController.update` (`stadia_safety.py:146-167`) when **ALL** of the following hold simultaneously:
  1. No E-stop (`keyboard_estop`, `btn_b_pressed`, `btn_stadia_pressed`) is active,
  2. Controller is `connected` with strictly matching GUID (`030068bad11800000094000000016800`) and not disconnecting/reconnecting on this tick,
  3. Host `self.state == SAFETY_SAFE_STOP`,
  4. Deliberate rising edge `snap.btn_menu_rising == True` (`btn_menu and not _prev_menu` or `JOYBUTTONDOWN` btn 6),
  5. `snap.sticks_centered == True` (`max(|LX|, |LY|, |RX|, |RY|) <= 0.08`).
- And `self.safety.confirm_armed()` (`SAFE_STOP → READY`) is ONLY called if the Brain replies with `OK A ...`.

### 2.4 Can Any Path Publish a `D` Frame While `SAFE_STOP` Is Active?
- **Host side:** **NO.** `SafetyController.update()` returns `publish_drive=False, left_pct=0, right_pct=0` in branches 1 (E-stop), 2 (disconnect), 3 (reconnect), and 4 (`SAFE_STOP`). `StadiaVEXBridge.step()` only executes `send_raw("D ...")` under `elif dec.publish_drive:`, which is mutually exclusive with `if dec.send_estop:` and `elif dec.send_arm:`.
- **Brain side (defense-in-depth):** **NO.** `brain_protocol.py:171-175` rejects any `D` command while `state in (STATE_SAFE_STOP, STATE_INIT)` with `ERR NOT_ARMED`, leaving `target_left = 0`, `target_right = 0`, and never touching `last_valid_drive_ms`.

### 2.5 Can Reconnecting a Controller or Serial Device Automatically Re-Arm?
- **Controller reconnect:** **NO.** On `JOYDEVICEADDED`:
  - `StadiaInputMapper._try_attach` verifies exact GUID (rejecting any unexpected GUID).
  - Sets `reconnected_event = True` and resets trigger/button edge state.
  - `SafetyController.update` branch 3 (`stadia_safety.py:134-144`) explicitly holds `state = SAFETY_SAFE_STOP`, `send_arm = False`, `publish_drive = False`.
- **Serial reconnect:**
  - If the Brain entered `SAFE_STOP` (due to `S\n` or its `250–275 ms` watchdog after USB loss / `SIGKILL`), `initialize_session()` queries `P\n`, sees `stat.state == "SAFE_STOP"`, and forces host to `SAFE_STOP`. **Does NOT auto-rearm.**
  - **Caveat (documented in Section 3 below):** If the Brain itself was freshly rebooted/restarted on Slot 7, `brain_protocol.py` boots into `READY` (`last_valid_seq = 0`). In that specific fresh-boot case (not after a stop/watchdog), `initialize_session()` syncs host to `READY` (zero-output hold) if the recognized controller is connected and centered.

### 2.6 Can Stale Input Values Survive a Disconnect?
- **NO.** On `JOYDEVICEREMOVED` or any `get_axis`/`get_button` exception, `StadiaInputMapper._detach()` clears `_active_joy`, `active_instance_id`, `active_guid`, `active_name`, and resets `_l2_guard`, `_r2_guard`, `_prev_b`, `_prev_stadia`, `_prev_menu`. `poll()` returns a fresh default `ControllerSnapshot(connected=False, left_pct=0, right_pct=0, forward=0.0, turn=0.0, sticks_centered=False)`. Neither `SafetyController` nor `StadiaVEXBridge` caches prior stick percentages across ticks.

### 2.7 Sequence Number Synchronization After Failures
- On connect/reconnect: `VEXBridgeSerialClient.ping()` (`vexbridge_client.py:275-276`) sets `self.seq = max(self.seq, stat.last_seq)`, guaranteeing the next `A <seq>` or `D ... <seq>` strictly exceeds `Brain.last_valid_seq`.
- Across E-stop (`S\n`): `S\n` does not alter `last_valid_seq` on the Brain; host's `next_seq()` advances monotonically, so the subsequent `A <seq>` is always fresh even if an earlier `D` was in flight.
- Across lost `OK A` ACK: `client.arm()` incremented `self.seq` before transmitting, so a retry `A <seq+1>` is still strictly greater than `Brain.last_valid_seq`.
- **Edge case:** If the Brain program is *restarted* mid-session (resetting `Brain.last_valid_seq` back to `0`) while the host keeps running, host's higher `self.seq` is still `> 0` so it remains accepted (strictly monotonic). Conversely, if a *new* host process connects to an already-running Brain, `ping()` syncs `self.seq` upward before any `A`/`D` is sent.

### 2.8 Brain Watchdog Independence from Host Process
- **YES — Verified on Physical Hardware.** In `brain_protocol.py`, `main()` runs `check_watchdog(now_ms, from_rx=False)` every `25 ms` on the main VEXos thread independently of the `rx_loop` background thread blocked on `sys.stdin.readline()`.
- Verified via Phase 2 Test 5 (`SIGKILL` → Brain tripped at **250 ms**) and Test 6 (physical USB unplug on battery → Brain tripped at **275 ms**). Documented hardware guarantee: **250–275 ms**.

---

## 3. Identified Race Conditions, Edge Cases & Ambiguous Transitions

No critical safety bypasses were found that allow `D` frames in `SAFE_STOP` or defeat the Brain's watchdog. The following **5 real edge cases / hardening opportunities** were identified for transparent tracking (none alter Phase 2 protocol behavior):

| ID | Severity | Location | Finding & Impact | Current Safety Fallback / Future Hardening |
|---|---|---|---|---|
| **AUD-1** | Medium | `stadia_vexbridge.py:271-278` (`step()`) | **Uncaught serial write/read exceptions in `step()`:** If `client.send_raw(frame)` or `_harvest_brain_lines()` raises `OSError`/`ConnectionError` while `ACTIVE`, `step()` lets the exception propagate without calling `safety.force_safe_stop("SERIAL_ERROR")` first. `run_interactive_bench` catches it, exits the loop, and runs `shutdown()`, which is safe — but an external caller catching the exception and continuing to call `step()` would see `safety.state` still `ACTIVE`. | Brain 250–275 ms watchdog stops Brain independently. Hardening: catch `(ConnectionError, OSError)` in `step()`, call `safety.force_safe_stop("SERIAL_ERROR")`, then re-raise. |
| **AUD-2** | Low | `stadia_vexbridge.py:322-332` (`shutdown()`) | **Cosmetic state mismatch in `SHUTDOWN_ESTOP` log:** `shutdown()` sends `S\n` and sets `metrics.brain_state = "SAFE_STOP"`, but does not call `safety.force_safe_stop("SHUTDOWN_ESTOP")` before `_record_transition(...)`, so the log records `host_state="ACTIVE"` or `"READY"` alongside `brain_state="SAFE_STOP"`. | Purely logging ambiguity; `S\n` is transmitted and serial closes immediately. |
| **AUD-3** | Low | `stadia_vexbridge.py:331-334` (`shutdown()`) | **Double `S\n` on graceful shutdown:** `shutdown()` calls `client.estop()` and then `finally: client.close(send_estop=True)`, transmitting `S\n` twice. | Idempotent and fail-safe on Brain (`estop_count` increments by 2 instead of 1). |
| **AUD-4** | Low | `brain_protocol.py:99-113` (`check_watchdog`) | **Lock-free `rx_in_handler` stdout guard:** On single-core IQ2 MicroPython (`_thread.allocate_lock()` was incompatible with VEX `Thread`), there is a narrow theoretical preemption window between `main()` checking `not rx_in_handler` and calling `sys.stdout.write(evt)` if `rx_loop()` simultaneously receives a byte. | Watchdog normally fires during silence; never triggered across >3,800 commands. Keep documented as an IQ2 firmware constraint. |
| **AUD-5** | Low | `stadia_vexbridge.py:488` (`--save-json`) | **Default JSON path overwrites prior captures:** `--save-json` defaults to fixed `phase3b_bench_capture.json`, causing subsequent runs to overwrite earlier evidence (observed during Phase 3C audit). | Pass explicit `--save-json <unique_path>` for every test run; recommend timestamped default in future release. |
| **AUD-6** | Info | `stadia_vexbridge.py:165-169` (`initialize_session`) | **Fresh Brain boot starts in `READY`:** After a fresh Slot 7 start (never after E-stop/watchdog), `initialize_session()` syncs host to `READY` if the controller is connected and centered. If strict "always require Menu press even after fresh Brain boot" is desired before motor integration, `initialize_session()` can default to `SAFE_STOP` unconditionally. | Zero-output hold in `READY` prevents motion until stick deflects; explicit policy decision for pre-motor review. |
