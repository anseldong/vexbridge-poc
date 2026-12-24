# VEXBridge — Phase 3D Results: Final Host-Side Hardening & Release Candidate

**Status:** **PASSED (Non-Actuating Release Candidate `v0.3.0-rc1`)**
**Date:** 2026-12-23
**Project Directory:** `/Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/`
**Release Candidate Package:** `release/vexbridge-0.3.0-rc1/`
**Actuators / Motors Connected:** **NONE** (strictly non-actuating; placeholder Brain state only; zero motor APIs or drivetrain code)

---

## 1. Tested Hardware & Software Baseline

| Component | Exact Verified Version / Identifier |
|---|---|
| Host OS | macOS arm64 (Apple Silicon) |
| Python | `3.13.5` |
| `pygame` / SDL | `pygame 2.6.1` / `SDL 2.28.4` |
| VEX IQ Gen 2 Brain | `AnselVEXIQGen2Brain`, `VEXOS_IQ2_1_0_9_0`, MicroPython v1.13 (`IQ2_1_0_0_21`) |
| Brain USB Identity | VID `0x2888`, PID `0x0200` |
| Operational Serial Port | `/dev/cu.usbmodem103` (USB User Port, 115200 8N1, XON/XOFF) — **VEX Comm port never accessed** |
| Brain Firmware Slot | Slot 7 (`brain_protocol.py`, placeholder-only, unmodified in Phase 3D) |
| Controller | Wired `Google LLC — Stadia Controller rev. A` (`VID 0x18D1`, `PID 0x9400`, GUID `030068bad11800000094000000016800`) |
| VEXBridge Host Release | `0.3.0-rc1` (`stadia_vexbridge.py`) |

---

## 2. Resolution of Phase 3C Audit Items (`AUD-1` through `AUD-6`)

| Audit ID | Severity | Resolution in Phase 3D | Verification |
|---|---|---|---|
| **AUD-1** | Medium | `StadiaVEXBridge.step()` catches `(ConnectionError, OSError)` on both TX and RX, calls `_handle_serial_failure()` to force `safety.force_safe_stop("SERIAL_ERROR")`, clears `_pending_drives`, closes the dead fd with `send_estop=False` (never fakes E-stop delivery on a failed link), and re-raises. Brain watchdog provides the independent fallback. | Host tests 1–3 (`test_phase3d_hardening.py`), Phase 3C tests 4–5, physical Brain serial-drop test (`250 ms` WD). |
| **AUD-2 / AUD-3** | Low | `StadiaVEXBridge.shutdown()` is idempotent (`_shutdown_started` + cached `_shutdown_summary`), forces `safety.force_safe_stop("SHUTDOWN_ESTOP")` before recording telemetry, sends **at most one** `S\n` on an open fd, calls `client.close(send_estop=False)` to eliminate duplicate `S\n`, records E-stop failure honestly (`shutdown_estop_ok`, `shutdown_estop_error`, `estops_failed`), and blocks any subsequent `step()` TX. | Host tests 4–8 (`test_phase3d_hardening.py`), physical Brain shutdown check (`estops_sent=1`, `9.522 ms`), live bench shutdown (`7.96 ms`). |
| **AUD-4** | Low | **Intentionally retained unchanged.** Lock-free `rx_in_handler` stdout guard in `brain_protocol.py` cannot be replaced with `_thread.allocate_lock()` because IQ2 MicroPython locks deadlock VEX `Thread`s. Zero failures across >27,000 verified frames; Brain protocol remains unmodified per Phase 3D constraints. | Documented in `VEXBRIDGE_SAFETY_MODEL.md` and `RELEASE_NOTES.md`. |
| **AUD-5** | Low | Default capture output uses `make_run_metadata()` (`run_id = vexbridge_<YYYYMMDDTHHMMSSZ>_<8hex>`, `timestamp_utc`) and `resolve_capture_path()`, writing a unique timestamped JSON file in the script directory without ever overwriting prior files. Explicit `--save-json` refuses to overwrite existing files (`FileExistsError`) unless `--overwrite` is passed. | Host tests 9–10 (`test_phase3d_hardening.py`), live run created `vexbridge_20261223T213527Z_c2f3fefa.json`. |
| **AUD-6** | Medium | `StadiaVEXBridge.initialize_session()` **always** forces `safety.force_safe_stop("INIT_DISARMED")` even when the Brain reports `READY` (and sends `S\n` first if Brain was `ACTIVE`). Host cannot publish `D` frames until a recognized controller is connected, all 4 stick axes are within `±0.08`, a fresh Menu rising edge arrives, and Brain acknowledges `A <seq>\n`. | Host tests 11–16 (`test_phase3d_hardening.py`), physical Brain `startup_brain_ready_remains_disarmed` (`0` `D` frames sent), live bench run. |

---

## 3. Outstanding Frame & In-Flight Queue Review

The Phase 3C 10-minute endurance run recorded `max_inflight_depth = 2` (and the Phase 3D live interactive run briefly reached `3` during terminal HUD redraws). The publisher and ACK architecture in `stadia_vexbridge.py` and `vexbridge_client.py` was audited and hardened as follows:

1. **How outstanding commands are tracked:** `StadiaVEXBridge._pending_drives` maps `seq -> t_send` (monotonic host timestamp only). **Drive payloads are never stored or queued.**
2. **Bounded depth (no unbounded accumulation):** Before each write and on each tick, `_prune_pending_drives(now)` evicts entries older than `PENDING_ACK_TTL_S = 0.50 s` and caps `_pending_drives` at `MAX_PENDING_ACKS = 8` (evicting oldest timestamps and counting `drives_evicted_pending`).
3. **No stale replay or reordering:** Each 40 Hz (`25 ms`) tick calls `mapper.poll()` and `safety.evaluate()` for the **latest** stick state and issues at most one `D <left> <right> <seq>\n` via a single `os.write()` (`max_commands_per_write = 1`). Pending ACKs never trigger retransmission; an older drive command can never be sent after a newer one.
4. **Pending ACKs after E-stop:** `_send_estop_and_wait()` immediately clears `_pending_drives.clear()`. Any late `OK D` arriving before `OK S` is logged/ignored while host remains locked in `SAFE_STOP`; `_drain_brain_lines()` never allows an `OK D` line to promote `safety.state` out of `SAFE_STOP`.
5. **Sequence synchronization after connection loss:** `VEXBridgeSerialClient.sync_sequence_from_brain()` queries `STAT` (`last_seq`) upon reconnect and sets `self._seq = last_seq`. The next explicit `A <seq>` uses `last_seq + 1`, so Brain never rejects a freshly re-armed command as stale (`ERR STALE_SEQ`).

Verified by Phase 3D host tests 17–20 (`test_phase3d_hardening.py`) and physical Brain runs.

---

## 4. Test Results by Category

### 4A. Host-Only Automated Regression Suites (**47/47 PASSED**)

| Suite | Script | Result | Capture Artifact | Notes |
|---|---|---|---|---|
| Phase 3D Hardening | `test_phase3d_hardening.py` | **20 / 20 PASS** | `phase3d_host_tests_capture.json` | Covers AUD-1, AUD-2/3, AUD-5, AUD-6, bounded `_pending_drives`, no stale replay, sequence recovery. |
| Phase 3C Host Faults | `test_phase3c_faults.py` | **15 / 15 PASS** | `phase3c_host_faults_capture.json` | Harness updated for AUD-6 explicit startup Menu press and AUD-1 no-fake-`S` on dead fd. |
| Phase 3B Host Unit Tests | `test_phase3b_host.py` | **12 / 12 PASS** | *(stdout JSON)* | Test 11 updated for AUD-6 explicit startup Menu press. |

#### Phase 3D Hardening Test Matrix (`test_phase3d_hardening.py` — 20/20 PASS)

| # | Test Case | Result | Verified Detail |
|---|---|---|---|
| 1 | Serial write failure forces host `SAFE_STOP` | **PASS** | `state=SAFE_STOP reason=SERIAL_ERROR fd=None` |
| 2 | Serial read failure forces host `SAFE_STOP` | **PASS** | `state=SAFE_STOP reason=SERIAL_ERROR fd=None` |
| 3 | No `D` frames after serial failure | **PASS** | `post_cmds=[]` |
| 4 | Shutdown from `ACTIVE` | **PASS** | `host=SAFE_STOP brain=SAFE_STOP cmds=['S']` |
| 5 | Shutdown from `SAFE_STOP` | **PASS** | `cmds=['S']` |
| 6 | Repeated shutdown is safe (idempotent) | **PASS** | `extra_tx=0` |
| 7 | Exactly ONE E-stop transmitted during successful shutdown | **PASS** | `shutdown_cmds=['S']` |
| 8 | Failed E-stop transmission reported honestly | **PASS** | `err=OSError: [Errno 5] Input/output error` |
| 9 | Timestamped captures are unique with `run_id`/UTC | **PASS** | Two unique `vexbridge_<UTC>_<8hex>.json` paths |
| 10 | Existing captures refused without `--overwrite` | **PASS** | `refused=True explicit_overwrite=True` |
| 11 | Startup with Brain `READY` requires explicit re-arm | **PASS** | `cmds=['A 1', 'D 46 46 2']` (zero `D` before Menu) |
| 12 | Startup with Brain `SAFE_STOP` requires explicit re-arm | **PASS** | `cmds=['A 1']` |
| 13 | Re-arm rejected with disconnected controller | **PASS** | `cmds=[]` |
| 14 | Re-arm rejected with off-center sticks (all 4 axes) | **PASS** | Axes 0, 1, 2, 3 > `0.08` all rejected |
| 15 | Re-arm requires fresh Menu rising edge | **PASS** | `held_no_arm=True fresh_arm=READY` |
| 16 | No auto-rearm after controller or serial reconnect | **PASS** | `ctrl=True serial=True` |
| 17 | No stale `D` frame or state flip after E-stop | **PASS** | `host=SAFE_STOP brain=SAFE_STOP cmds=[]` |
| 18 | Pending ACKs never replay old drive frames | **PASS** | `lefts=[18, 46, 73, 100] newest=100` |
| 19 | Maximum in-flight depth remains strictly bounded | **PASS** | `cur=8 max=8 limit=8 evicted=22` |
| 20 | Sequence synchronization recovers cleanly after transport failure | **PASS** | `resumed_from=102 cmds=['A 103', 'D 57 57 104']` |

---

### 4B. Phase 2 Physical Brain Regression Suite (`phase2_fault_tests.py` — Executed on IQ2 Hardware)

Executed against `/dev/cu.usbmodem103` (Slot 7, zero motors connected) with exit code `0`:

| Test | Description | Result | Measured Hardware Evidence |
|---|---|---|---|
| Test 1 | Normal command reception (`D`) | **PASS** | RTT `26.76 ms`, `19.52 ms` |
| Test 2 | Malformed command rejection + watchdog | **PASS** | Brain WD `253 ms`, host observed `261.0 ms` |
| Test 3 | Out-of-range input rejection + watchdog | **PASS** | Brain WD `252 ms`, host observed `262.03 ms` |
| Test 4 | Duplicate & stale sequence rejection + watchdog | **PASS** | Brain WD `256 ms`, host observed `263.62 ms` |
| Test 5 | Host process termination (`SIGKILL`) + watchdog | **PASS** | Brain WD `257 ms`, `L=0, R=0` |
| Test 6 | Physical USB cable unplug | *Not re-run in Phase 3D* | Verified PASS in Phase 2 (`275 ms` WD) and Phase 3C (`251 ms` WD) |
| Test 7 | Emergency-stop command (`S`) | **PASS** | RTT `9.261 ms`, `SAFE_STOP`, `L=0, R=0` *(note: raw `proc_us=-272` observed on one timer sample; harmless to E-stop logic)* |
| Test 8 | Recovery & explicit re-arm (`A <seq>`) | **PASS** | Arm RTT `14.466 ms`, stale `D` rejected before re-arm |
| Test 9A (30 Hz) | Sustained 30 Hz (5 s) | **PASS** | `150/150` acked, mean RTT `20.633 ms`, LCD `4.2 Hz`, `0` errors |
| Test 9A (40 Hz) | Sustained 40 Hz (5 s) | **PASS** | `200/200` acked, mean RTT `21.820 ms`, LCD `4.2 Hz`, `0` errors |
| Test 9A (50 Hz) | Stress ceiling 50 Hz (5 s) | `SATURATED` *(expected)* | `230/250`, 2 malformed, 20 missing — confirms `40 Hz` cap |
| Test 9B | 4-command 56 B burst | **PASS** | `4/4` accepted, post-burst RTT `16.02 ms` |

---

### 4C. Phase 3D Automated Physical Brain Verification (`phase3d_auto_brain_capture.json`, `phase3d_15s_regression_capture.json`)

Executed against `/dev/cu.usbmodem103` (Slot 7, zero motors connected):

| Check | Result | Measured Evidence |
|---|---|---|
| Startup with Brain initially in `READY` stays host-disarmed | **PASS** | `brain_state=READY`, `host_state=SAFE_STOP`, `drives_sent=0` across 5 ticks |
| Clean `shutdown()` sends exactly ONE `S\n` and leaves Brain `SAFE_STOP` | **PASS** | `estops_sent=1`, `shutdown_estop_ok=True`, E-stop RTT `9.522 ms` |
| Serial failure during `ACTIVE` → Brain watchdog + reconnect stays disarmed | **PASS** | Brain tripped `WATCHDOG` in `250 ms` (`STAT SAFE_STOP 0 0 ... WATCHDOG 250`); reconnected `StadiaVEXBridge` remained `host=SAFE_STOP` |
| **15-second 40.0 Hz non-actuating regression run** *(performed because `stadia_vexbridge.py` RX/TX loop was hardened)* | **PASS** | `600/600` sent/acked (`40.0 Hz`), `0` missing ACKs, `0` Brain errors, `0` seq gaps, `0` WD trips, `max_inflight_depth=2`, RTT mean `21.423 ms` (median `21.234 ms`, P95 `25.970 ms`, max `29.062 ms`), Brain `proc_us` mean `12,156.59 µs`, shutdown E-stop `8.971 ms` |

---

### 4D. Phase 3D Live Interactive Physical Stadia + Brain Verification (`vexbridge_20261223T213527Z_c2f3fefa.json`)

Executed live with the wired Google Stadia Controller rev. A (`030068bad11800000094000000016800`) and physical VEX IQ2 Brain (`/dev/cu.usbmodem103`, Slot 7, zero motors connected):

| Interactive Physical Check | Result | Measured Evidence from Timestamped Capture |
|---|---|---|
| Unique timestamped capture auto-created (`AUD-5`) | **PASS** | `vexbridge_20261223T213527Z_c2f3fefa.json` (`timestamp_utc=2026-12-23T21:35:27.300131Z`) |
| Startup disarmed (`AUD-6`) | **PASS** | `SESSION_INIT`: `host=SAFE_STOP`, `brain=SAFE_STOP`, `ctrl_connected=True` |
| Deliberate Menu re-arm with centered sticks | **PASS** | `5/5` `A <seq>` succeeded; Arm RTT mean `13.710 ms` (min `11.979 ms`, max `15.518 ms`) |
| Re-arm rejected when stick off-center | **PASS** | `t=17.924s`: `REARM_REJECTED` (`STICKS_NOT_CENTERED`), stayed `SAFE_STOP` |
| Normal placeholder drive publication (`READY → ACTIVE`) | **PASS** | `443` `D` sent, `441` acked (`2` in-flight cleared on immediate E-stop interrupt), `0` missing, `0` evicted, `0` Brain errors, `max_commands_per_write=1`, `max_inflight_depth=3` (`limit=8`), RTT mean `21.559 ms` (median `21.483 ms`, P95 `28.663 ms`, max `39.025 ms`) |
| Primary E-stop via **B** button (btn 1) | **PASS** | Triggered 3× (`8.27 ms`, `7.81 ms`, `10.39 ms`); immediate `SAFE_STOP` |
| Backup E-stop via **Stadia** button (btn 5) | **PASS** | Triggered at `t=26.273s` (`8.35 ms`); immediate `SAFE_STOP` |
| Controller physical unplug → immediate `SAFE_STOP` | **PASS** | `t=29.809s`: `JOYDEVICEREMOVED` → `S\n` acked at `t=29.818s` (`9.03 ms`) |
| Controller physical replug → remains `SAFE_STOP` | **PASS** | `t=32.643s`: `CONTROLLER_RECONNECTED_UNARMED` (`instance_id=2`); stayed disarmed until fresh Menu press at `t=39.358s` |
| Clean `q` shutdown → single `S\n`, Brain `SAFE_STOP` | **PASS** | `t=45.377s`: `SHUTDOWN_ESTOP` (`7.96 ms`), `shutdown_estop_ok=True`, `estops_sent=6` (`0` duplicates, `0` failed) |

---

## 5. Modified & Created Files in Phase 3D

### Modified Files
- `stadia_vexbridge.py`: Hardened to `v0.3.0-rc1` (`AUD-1`, `AUD-2/3`, `AUD-5`, `AUD-6`, bounded `_pending_drives`, portable `DEFAULT_CAPTURE_DIR`).
- `test_phase3b_host.py`: Updated Test 11 to issue explicit startup Menu rising edge per `AUD-6`.
- `test_phase3c_faults.py`: Updated `build_rig()` for `AUD-6` startup Menu re-arm and Test 5 for `AUD-1` no-fake-`S` on dead fd.

### Preserved Unmodified Files
- **Brain & Phase 2 Core:** `brain_protocol.py`, `vexbridge_client.py`, `phase2_fault_tests.py`, `brain_test_program.py`, `vexbridge_poc.py`.
- **Phase 3A / 3B Core:** `stadia_diagnostic.py`, `stadia_input_mapper.py`, `stadia_safety.py`.
- **Historical Captures & Reports:** `stadia_wizard_capture.json`, `phase3b_bench_capture.json`, `phase3c_bench_faults_capture.json`, `phase3c_endurance_capture.json`, `PHASE1_RESULTS.md`, `PHASE2_RESULTS.md`, `PHASE3A_RESULTS.md`, `PHASE3B_RESULTS.md`, `PHASE3C_SAFETY_AUDIT.md`, `PHASE3C_RESULTS.md`, `STADIA_CONTROLLER_MAPPING.md`.

### Newly Created Files
- `test_phase3d_hardening.py`
- `phase3d_host_tests_capture.json`, `phase3d_auto_brain_capture.json`, `phase3d_15s_regression_capture.json`, `vexbridge_20261223T213527Z_c2f3fefa.json`
- `VEXBRIDGE_ARCHITECTURE.md`, `VEXBRIDGE_SAFETY_MODEL.md`, `PHASE3D_RESULTS.md`, `RELEASE_NOTES.md`
- `release/vexbridge-0.3.0-rc1/` (copies of host-side runtime files, test suites, release documentation, and `MANIFEST.md` / `MANIFEST.json` with SHA-256 checksums)

---

## 6. Remaining Audit Findings & Known Limitations

1. **`AUD-4` (Low, accepted / non-blocking):** `brain_protocol.py` uses a lock-free `rx_in_handler` stdout guard instead of `_thread.allocate_lock()` because IQ2 MicroPython locks deadlock VEX `Thread`s. Zero corrupted lines observed across >27,000 verified frames.
2. **Brain physical Check button (`buttonCheck`) unavailable:** IQ2 MicroPython runtime `IQ2_1_0_0_21` lacks `brain.buttonCheck`; Brain-side E-stop relies on host `S\n` (`~8–10 ms`), Brain `250 ms` watchdog, or power/program stop on the Brain.
3. **40 Hz USB CDC ceiling:** Sustained 50 Hz saturates the IQ2 64-byte USB RX FIFO; host enforces `MAX_RATE_HZ = 40.0`.
4. **USB wired Stadia only:** Bluetooth mode is intentionally unsupported in `v0.3.0-rc1`.
5. **Non-actuating scope:** `brain_protocol.py` writes only to placeholder variables (`placeholder_left_pct`, `placeholder_right_pct`). **No motor APIs or physical drivetrain code exist in `v0.3.0-rc1`.**

---

## 7. Stop Gate

Phase 3D is complete and **PASSED**. Per project safety policy, work stops here so the `v0.3.0-rc1` release candidate can undergo independent review prior to any future motor-integration proposal.
