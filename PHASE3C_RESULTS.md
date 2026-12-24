# VEXBridge — Phase 3C: Reliability, Fault Injection & Release Hardening Results

**Date:** 2026-12-23  
**Status:** **PASSED** — Phase 3B discrepancies reconciled with evidence, full 5-file safety audit completed ([PHASE3C_SAFETY_AUDIT.md](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/PHASE3C_SAFETY_AUDIT.md)), **15/15 host-only fault-injection tests PASSED**, **5/5 automated physical Brain bench fault tests PASSED**, and **10-minute (600 s) 40.0 Hz endurance run PASSED (24,000 / 24,000 frames, 0 errors, 0 missing ACKs, 0 sequence gaps, 0 watchdog trips)**.

**Safety Confirmation:** Strictly non-actuating throughout Phase 3C. Zero motors, drivetrain, or actuators were connected or commanded. All Phase 2 and Phase 3B source files were preserved unmodified.

---

## 1. Phase 3B Discrepancy Reconciliation Summary

Full evidence is documented in Section 1 of [PHASE3C_SAFETY_AUDIT.md](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/PHASE3C_SAFETY_AUDIT.md):

1. **8/8 `bench_checks` vs. 9 Table Rows:** `BridgeMetrics.bench_checks` contains **8** boolean keys; Row 9 (*Graceful shutdown sends E-stop*) came from `transitions[-1]` (`SHUTDOWN_ESTOP`). Accurate description: **8/8 tracked `bench_checks` + 1 verified `SHUTDOWN_ESTOP` transition**.
2. **`proc_us` Units Verified:** `brain_protocol.py` computes `proc_us = brain.timer.system_high_res() - t0_us` in **microseconds (µs)**. Raw JSON `brain_proc_us` stores microseconds (e.g., `12,267.68 µs = 12.268 ms` in Phase 3B; `12,067.77 µs = 12.068 ms` across 24,000 frames in Phase 3C). All Phase 3C tables report **both µs and ms** explicitly.
3. **`brain_protocol.py` Source Change Recorded:** The user-requested Phase 3B LCD update (`FontType` import, `brain.screen.set_font(FontType.MONO12)`, compact 2-line display strings) is recorded explicitly as a **display-only source modification**, distinct from the **unchanged** Phase 2 protocol, validation, state machine, and watchdog logic.
4. **Capture File Overwrite Identified (`AUD-5`):** `phase3b_bench_capture.json` was overwritten after Phase 3B by a subsequent 31.37 s / 820-drive session (`820/820` acked, `0` errors, `19.835 ms` mean RTT, `10,367.86 µs` mean Brain proc) because `stadia_vexbridge.py` defaults `--save-json` to a fixed path. Phase 3C uses dedicated per-run capture paths (`phase3c_host_faults_capture.json`, `phase3c_bench_faults_capture.json`, `phase3c_endurance_capture.json`).

---

## 2. Host-Only / Simulated Fault-Injection Tests (15/15 PASSED)

Executed via [test_phase3c_faults.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/test_phase3c_faults.py) using simulated `pygame` joysticks and a fault-injectable serial transport (zero physical hardware accessed). Raw capture: [phase3c_host_faults_capture.json](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/phase3c_host_faults_capture.json).

| # | Test Scenario | Initial State | Injected Failure | Expected State | Actual State | Commands Transmitted | `D` Sent After E-Stop? | Status |
|---:|---|---|---|---|---|---|---:|---|
| 1 | Controller disconnect during ACTIVE | `ACTIVE` | `JOYDEVICEREMOVED(id=10)` | `SAFE_STOP` | `host=SAFE_STOP / brain=SAFE_STOP` | `['S']` | No | **PASS** |
| 2 | Controller disconnect while already SAFE_STOP | `SAFE_STOP` | `JOYDEVICEREMOVED(id=10)` | `SAFE_STOP` | `host=SAFE_STOP / brain=SAFE_STOP` | `['S']` | No | **PASS** |
| 3 | Unexpected controller GUID during reconnect | `SAFE_STOP` (disc.) | `JOYDEVICEADDED` (Xbox GUID) | `SAFE_STOP` (rejected) | `host=SAFE_STOP / connected=False / rejected=1` | `[]` | No | **PASS** |
| 4 | Serial write failure during ACTIVE | `ACTIVE` | `OSError(Errno 6)` on `send_raw()` | `SAFE_STOP` (closed) | `host=SAFE_STOP / fd=None / exc=OSError` | `['S', 'S']` *(note AUD-1/3)* | No | **PASS** |
| 5 | Serial read failure during ACTIVE | `ACTIVE` | `ConnectionError(EOF)` on `read_lines()` | `SAFE_STOP` (closed) | `host=SAFE_STOP / fd=None / exc=ConnectionError` | `['D 57 57 3', 'S', 'S']` | No | **PASS** |
| 6 | Host-side exception during main event loop | `ACTIVE` | HID read `OSError` + `RuntimeError` | `SAFE_STOP` | `host=SAFE_STOP / brain=SAFE_STOP` | `['S', 'S', 'S']` | No | **PASS** |
| 7 | E-stop while drive frame awaiting ACK | `ACTIVE` (unacked `D`) | Button `B` 10 ms after unacked `D` | `SAFE_STOP` | `host=SAFE_STOP / brain=SAFE_STOP / pending=0` | `['D 57 57 3', 'S']` | No | **PASS** |
| 8 | Re-arm attempted while disconnected | `SAFE_STOP` (disc.) | Stray `Menu` event while disconnected | `SAFE_STOP` | `host=SAFE_STOP / brain=SAFE_STOP` | `[]` | No | **PASS** |
| 9 | Re-arm attempted with off-center stick | `SAFE_STOP` | `Menu` press while `RX=+0.25 (>0.08)` | `SAFE_STOP` (rejected) | `host=SAFE_STOP / rej=STICKS_NOT_CENTERED` | `[]` | No | **PASS** |
| 10 | Rapid E-stop & Menu in same event batch | `SAFE_STOP` (centered) | `Menu(6)` + `B(1)` in same `event.get()` | `SAFE_STOP` (E-stop wins) | `host=SAFE_STOP / reason=ESTOP_BTN_B` | `['S']` | No | **PASS** |
| 11 | Repeated disconnect/reconnect cycles (×3) | `ACTIVE` | 3× unplug + replug w/ deflected stick | `SAFE_STOP` (no auto-rearm) | `host=SAFE_STOP / brain=SAFE_STOP / iid=16` | `['S', 'S', 'S']` | No | **PASS** |
| 12 | Shutdown while ACTIVE | `ACTIVE` | `bridge.shutdown()` | Brain `SAFE_STOP` + closed | `brain=SAFE_STOP / fd=None` *(note AUD-2/3)* | `['S', 'S']` | No | **PASS** |
| 13 | Shutdown while SAFE_STOP | `SAFE_STOP` | `bridge.shutdown()` | `SAFE_STOP` + closed | `host=SAFE_STOP / brain=SAFE_STOP / fd=None` | `['S', 'S']` | No | **PASS** |
| 14 | Trigger init guard across controller reconnects | `SAFE_STOP` (init=True) | Reconnect w/ pre-HID `0.0` → `-1.0` | `None` → `0.0` | `pre_init=False(None) -> post_init=True(0.0)` | `[]` | No | **PASS** |
| 15 | No failure path silently resumes `D` (incl. Brain WD) | `ACTIVE` | Brain `EVT WATCHDOG_STOP` + 10 ticks stick | `SAFE_STOP` (0 `D` frames) | `host=SAFE_STOP / post_wd_cmds=[]` | `[]` | No | **PASS** |

---

## 3. Physical Brain Bench Fault Tests

Executed on physical VEX IQ 2nd Gen Brain (`AnselVEXIQGen2Brain`, Slot 7, `/dev/cu.usbmodem103`, placeholder state only, zero motors) via [phase3c_bench_and_endurance.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/phase3c_bench_and_endurance.py) (`--bench-faults`). Raw capture: [phase3c_bench_faults_capture.json](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/phase3c_bench_faults_capture.json).

### 3.1 Physical Bench Tests Executed Directly in Phase 3C (5/5 PASSED)
| Test | Execution Category | Status | Measured Hardware Evidence |
|---|---|---|---|
| Host process termination (`SIGKILL`) → watchdog `SAFE_STOP` | **Physical Brain Bench (Phase 3C)** | **PASS** | Killed 40 Hz child PID after 15 drives (`last_seq=15`); Brain reported `STAT SAFE_STOP 0 0 15 15 0 0 1 0 WATCHDOG 267 ...` (**267 ms** Brain watchdog, `L=0, R=0`) |
| Serial reconnect does NOT auto-rearm | **Physical Brain Bench (Phase 3C)** | **PASS** | Real `StadiaVEXBridge.initialize_session()` after `SIGKILL` stayed `host=SAFE_STOP / brain=SAFE_STOP` with **`0` `D` frames** sent across 5 ticks |
| Fresh explicit re-arm required after failure | **Physical Brain Bench (Phase 3C)** | **PASS** | Fresh `D` while stopped rejected (`ERR NOT_ARMED`); stale `A 15` rejected (`ERR DUPLICATE_SEQ`); fresh `A 16` → `OK A 16 READY` (**17.368 ms RTT**, `proc = 11,127 µs / 11.127 ms`) |
| No stale `D` accepted after re-arm | **Physical Brain Bench (Phase 3C)** | **PASS** | Stale `D 50 50 15` sent immediately after `OK A 16 READY` was rejected with `ERR STALE_SEQ READY 15` (`proc = 11,288 µs / 11.288 ms`); Brain remained `READY (0, 0)` |
| E-stop effective during 40 Hz streaming congestion | **Physical Brain Bench (Phase 3C)** | **PASS** | Streamed 40 consecutive `D` frames at 40 Hz, immediately fired `S\n` without waiting for prior `D` ACK → `OK S SAFE_STOP 0 0` in **31.094 ms RTT** (`tx = 0.026 ms`, `proc = 3,128 µs / 3.128 ms`), verified `stop_reason=ESTOP, L=0, R=0` |

### 3.2 Physical Cable-Pull Tests Referenced from Prior Phases (Not Re-Pulled Manually in Phase 3C)
| Test | Execution Category | Status | Evidence Reference |
|---|---|---|---|
| Physical USB User Port disconnect → watchdog `SAFE_STOP` | **Physical Brain Bench (Phase 2 Test 6 — Not Re-Run in Phase 3C)** | **PASS (Phase 2)** | Battery-powered physical unplug during 40 Hz streaming (`PHASE2_RESULTS.md` Test 6): host detected `Errno 6` in `147.4 ms`, Brain tripped `WATCHDOG` in **275 ms** (`STAT SAFE_STOP 0 0 3059 ... WATCHDOG 275`). Phase 2 test implementation preserved unmodified. |
| Physical Stadia USB disconnect → `SAFE_STOP` & reconnect stays `SAFE_STOP` | **Physical Brain Bench (Phase 3B — Not Re-Run in Phase 3C)** | **PASS (Phase 3B)** | Verified on physical Stadia + Brain (`PHASE3B_RESULTS.md`): unplug `JOYDEVICEREMOVED` → `OK S SAFE_STOP 0 0` in **8.44 ms**; reconnect (`instance_id=2`) stayed `SAFE_STOP` for 4.0 s until deliberate Menu press. Also re-verified in Phase 3C host-only fault Tests 1, 2, 11. |

*Note: Neither physical cable-pull test was manually re-executed during Phase 3C; both are explicitly classified above as prior-phase physical verifications rather than fresh Phase 3C runs.*

---

## 4. Physical Brain 10-Minute (600 s) 40 Hz Endurance Test (PASSED)

Executed live on physical VEX IQ 2nd Gen Brain (`AnselVEXIQGen2Brain`, Slot 7, `/dev/cu.usbmodem103`, placeholder state only, zero motors) via `phase3c_bench_and_endurance.py --endurance --duration 600 --rate 40`. Raw capture: [phase3c_endurance_capture.json](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/phase3c_endurance_capture.json).

### Overall 10-Minute Summary
| Metric | Measured Value |
|---|---:|
| **Target / Actual Publishing Rate** | `40.0 Hz` / **`40.000 Hz`** (`600.000 s` wall time) |
| **Commands Sent / Acknowledged** | **`24,000` / `24,000` (100.000%)** |
| **Missing Acknowledgments** | **`0`** |
| **Brain Errors (`ERR ...`)** | **`0`** (`brain_rejected_delta = 0`, `brain_dropped_delta = 0`) |
| **Sequence Gaps** | **`0`** (strict contiguous `seq 58..24057`) |
| **Watchdog Events (`EVT WATCHDOG_STOP`)** | **`0`** (`brain_wd_trips_delta = 0`) |
| **Maximum In-Flight Depth (Queue Growth)** | **`2` frames** across all 10 minutes (**zero queue growth**) |
| **Host TX Latency (`tx_ms`, n=24,000)** | min `0.024 ms` · median `0.084 ms` · mean **`0.083 ms`** · P95 `0.109 ms` · max `2.183 ms` |
| **Brain Processing (`brain_proc_us`, n=24,000)** | min `4,182 µs` (`4.182 ms`) · median **`11,919.5 µs` (`11.920 ms`)** · mean **`12,067.8 µs` (`12.068 ms`)** · P95 `16,975 µs` (`16.975 ms`) · max `22,324 µs` (`22.324 ms`) |
| **End-to-End RTT (`rtt_ms`, n=24,000)** | min `15.146 ms` · median **`21.321 ms`** · mean **`21.513 ms`** · σ `2.283 ms` · P95 **`26.025 ms`** · max **`30.601 ms`** |
| **First-Minute vs. Final-Minute Mean RTT** | Min 1: **`21.453 ms`** vs. Min 10: **`21.560 ms`** (**`+0.107 ms` total drift**) |
| **Graceful Shutdown E-Stop (`S\n`)** | `OK S SAFE_STOP 0 0` in **`8.246 ms`** (`proc = 2,705 µs / 2.705 ms`) |

### Per-Minute Endurance Stability Breakdown (2,400 Frames / Minute)
| Minute | Sent / Acked | Mean RTT (ms) | Median RTT (ms) | P95 RTT (ms) | Max RTT (ms) | Max In-Flight | Errors / Gaps / WD |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 2,400 / 2,400 | 21.453 | 21.232 | 25.955 | 30.601 | 2 | 0 / 0 / 0 |
| 2 | 2,400 / 2,400 | 21.458 | 21.256 | 25.962 | 28.722 | 2 | 0 / 0 / 0 |
| 3 | 2,400 / 2,400 | 21.445 | 21.273 | 25.937 | 27.778 | 2 | 0 / 0 / 0 |
| 4 | 2,400 / 2,400 | 21.463 | 21.293 | 25.937 | 28.956 | 2 | 0 / 0 / 0 |
| 5 | 2,400 / 2,400 | 21.557 | 21.343 | 26.144 | 28.294 | 2 | 0 / 0 / 0 |
| 6 | 2,400 / 2,400 | 21.539 | 21.341 | 26.059 | 28.805 | 2 | 0 / 0 / 0 |
| 7 | 2,400 / 2,400 | 21.542 | 21.374 | 26.078 | 27.956 | 2 | 0 / 0 / 0 |
| 8 | 2,400 / 2,400 | 21.564 | 21.377 | 26.067 | 28.960 | 2 | 0 / 0 / 0 |
| 9 | 2,400 / 2,400 | 21.550 | 21.348 | 26.111 | 28.554 | 2 | 0 / 0 / 0 |
| 10 | 2,400 / 2,400 | 21.560 | 21.359 | 26.107 | 29.060 | 2 | 0 / 0 / 0 |

---

## 5. Summary of Open Hardening Items (From Safety Audit)

None of the audit findings compromise the Brain's `SAFE_STOP` / `250–275 ms` watchdog guarantee, and all Phase 2 & Phase 3B files were kept untouched per Phase 3C constraints. Before any future motor-integration review, consider approving these small host-side hardening polish items documented in [PHASE3C_SAFETY_AUDIT.md](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/PHASE3C_SAFETY_AUDIT.md):
1. **AUD-1:** Have `StadiaVEXBridge.step()` call `self.safety.force_safe_stop("SERIAL_ERROR")` before re-raising `OSError`/`ConnectionError`.
2. **AUD-2 / AUD-3:** Have `StadiaVEXBridge.shutdown()` call `self.safety.force_safe_stop("SHUTDOWN_ESTOP")` before logging `SHUTDOWN_ESTOP`, and pass `send_estop=False` to `client.close()` when `client.estop()` already succeeded (avoiding double `S\n`).
3. **AUD-5:** Default `--save-json` in `stadia_vexbridge.py` to a timestamped path so prior bench captures are never overwritten.
4. **AUD-6:** Decide during pre-motor review whether a freshly booted Brain (`READY`) should also require an explicit `Menu` press on `stadia_vexbridge.py` startup.

---

## 6. Preservation & Stop Condition Confirmation

- **Preserved unmodified:** `brain_protocol.py`, `vexbridge_client.py`, `phase2_fault_tests.py`, `stadia_diagnostic.py`, `stadia_input_mapper.py`, `stadia_safety.py`, `stadia_vexbridge.py`, `test_phase3b_host.py`, and all VEXcode Brain slots (`1, 2, 4, 5, 6, 8`).
- **Stopped at Phase 3C:** Zero motors connected, zero motor APIs imported or called, zero physical robot driving attempted. Ready for independent review before proposing any subsequent phase.
