# VEXBridge — Phase 2: Real-Time Control Protocol & Safety Layer Results

**Date:** 2026-12-22  
**Status:** **9/9 Hardware Tests PASSED** (including physical USB cable disconnection with battery installed) — zero motors or actuators connected; VEX Comm port untouched at runtime; all pre-existing Brain slots preserved (Slot 7 used exclusively).

---

## 1. Architecture Overview

### Protocol Specification (`#vex:disable=repl` over Direct USB CDC Serial)
- **Transport:** Direct USB CDC-ACM User Port (`/dev/cu.usbmodem103`) at `115200 8N1`, XON/XOFF.
- **Framing:** Compact ASCII newline-terminated lines, strictly bounded to `MAX_LINE_LEN = 64` bytes (preventing unbounded memory growth on the Brain).
- **Host → Brain Commands:**
  - `D <left_pct> <right_pct> <seq>\n` — Drive command (`left_pct`, `right_pct` strict base-10 integers in `[-100, 100]`, `seq >= 1`, `seq > last_valid_seq`). Updates placeholder state variables `target_left` / `target_right` only (no motor APIs imported or called).
  - `S\n` — Immediate Emergency Stop (`target_left = 0`, `target_right = 0`, state → `SAFE_STOP`).
  - `A <seq>\n` — Explicit Re-Arm (`seq > last_valid_seq`, zeroes outputs, transitions `SAFE_STOP → READY`; never directly to `ACTIVE`).
  - `P\n` — Ping / Telemetry query (**never** refreshes the 250 ms drive watchdog).
- **Brain → Host Responses:**
  - `OK D <seq> <state> <left> <right> <proc_us> <brain_ms>\n`
  - `OK S <state> <left> <right> <proc_us> <brain_ms>\n`
  - `OK A <seq> <state> <proc_us> <brain_ms>\n`
  - `STAT <state> <left> <right> <last_seq> <acc> <rej> <drp> <wd_trips> <estops> <reason> <last_wd_ms> <bg_tick> <brain_ms>\n`
  - `ERR <CODE> <state> <seq_or_0> <proc_us> <brain_ms>\n` (`MALFORMED`, `LINE_TOO_LONG`, `OUT_OF_RANGE`, `DUPLICATE_SEQ`, `STALE_SEQ`, `NOT_ARMED`)
  - `EVT WATCHDOG_STOP <elapsed_ms> <last_seq> <brain_ms>\n`

### Safety State Machine (`INIT → READY ↔ ACTIVE → SAFE_STOP`)
- **Startup:** Enters `INIT`, zeroes placeholder outputs, transitions safely to `READY (0, 0)`.
- **Activation:** Only a valid, fresh `D` command while `READY`/`ACTIVE` enters/refreshes `ACTIVE`.
- **Emergency Stop:** `S` immediately zeroes outputs and enters `SAFE_STOP` (`stop_reason = ESTOP`).
- **250–275 ms Watchdog:** Checked every 25 ms in the independent main supervisor thread (`250 ms` threshold + `0–25 ms` poll quantization → effective guarantee **~250–275 ms**) AND checked at the start of every incoming line handler. Any invalid/malformed/out-of-range/duplicate/stale command or `P` ping **never** refreshes `last_valid_drive_ms`.
- **Explicit Re-Arm:** In `SAFE_STOP`, even valid fresh `D` commands are rejected (`ERR NOT_ARMED`), and stale/duplicate `A` commands are rejected (`ERR STALE_SEQ` / `ERR DUPLICATE_SEQ`). Only `A <fresh_seq>` transitions `SAFE_STOP → READY (0, 0)`, after which a fresh `D` can enter `ACTIVE`.

### Brain Threading & LCD Decoupling ([brain_protocol.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/brain_protocol.py))
- **2 lock-free cooperative VEX Threads:**
  1. `rx_loop` (`Thread`): Bounded C-level `sys.stdin.readline(65)` + inlined C-level `.isdigit()` integer parsing; never writes to the Brain LCD.
  2. `main` (Supervisor): 25 ms watchdog poll (`wait(25, MSEC)`) + staggered 5 Hz compact LCD telemetry (1 row every 100 ms = 2 rows / 200 ms = ~4.2–4.6 Hz full refresh).
- **Host Client ([vexbridge_client.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/vexbridge_client.py)):**
  - Auto-discovers IQ2 User Port (`VID 0x2888 / PID 0x0200`) and explicitly refuses to open the lower/Comm port (`/dev/cu.usbmodem101`) or any port locked by another process (`lsof` guard).
  - Pipelined latest-state publisher (default 40 Hz), monotonic sequence syncing via `P\n`, non-blocking keyboard E-stop (`Space` / `s` / `e` / `q` / `Ctrl-C`), graceful `S\n` on shutdown, and full reliance on Brain's 250 ms watchdog for abrupt failure.

---

## 2. Fault-Injection Test Results

Executed via [phase2_fault_tests.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/phase2_fault_tests.py) on physical VEX IQ 2nd Gen Brain (`AnselVEXIQGen2Brain`, VEXos `1.0.9.0`, MicroPython v1.13, Slot 7):

| # | Test Scenario | Status | Measured Evidence |
|---:|---|---|---|
| **1** | Normal command reception (`READY → ACTIVE`) | **PASS** | `D 40 -25 463` → `OK D 463 ACTIVE 40 -25` (`proc=8.28 ms`, `RTT=20.64 ms`); `D 60 60 464` → `OK D 464 ACTIVE 60 60` (`proc=12.00 ms`, `RTT=21.54 ms`) |
| **2** | Malformed command rejection + watchdog non-refresh | **PASS** | 5/5 malformed inputs (garbage, missing args, floats, non-int, >64 B line) rejected with `ERR MALFORMED` / `ERR LINE_TOO_LONG`; **watchdog still tripped at 270 ms** (Brain clock) / **278.92 ms** (host clock) → `SAFE_STOP (0, 0)` |
| **3** | Out-of-range input rejection + watchdog non-refresh | **PASS** | 5/5 out-of-range inputs (`101`, `-101`, `seq=0`, `seq=-5`, `999`) rejected with `ERR OUT_OF_RANGE`; **watchdog still tripped at 258 ms** (Brain) / **266.11 ms** (host) → `SAFE_STOP (0, 0)` |
| **4** | Duplicate & stale sequence rejection + watchdog non-refresh | **PASS** | 5/5 duplicate/stale seqs rejected with `ERR DUPLICATE_SEQ` / `ERR STALE_SEQ`; **watchdog still tripped at 252 ms** (Brain) / **260.77 ms** (host) → `SAFE_STOP (0, 0)` |
| **5** | Abrupt host process termination (`SIGKILL`, no `S` sent) | **PASS** | Spawned 40 Hz child publisher (15 drives, `last_seq=1095`), killed via `SIGKILL`; on reconnect Brain reported `SAFE_STOP`, `stop_reason=WATCHDOG`, `L=0, R=0`, **Brain-measured watchdog = 250 ms** |
| **6** | Physical USB cable disconnection (battery installed) | **PASS** | Streamed 3,059 continuous 40 Hz drives (0 errors/rejections); on cable pull host detected `OSError: [Errno 6] Device not configured` in **147.4 ms**; on reconnect after ~5 s Brain reported `STAT SAFE_STOP 0 0 3059 3059 0 0 1 0 WATCHDOG 275 ...` (**Brain-measured watchdog = 275 ms**, zero outputs, stayed stopped until explicit `A 3060` re-arm) |
| **7** | Emergency-stop command (`S\n`) + congestion check | **PASS** | Uncongested: `OK S SAFE_STOP 0 0` in **10.524 ms RTT** (`tx=0.056 ms`, Brain `proc=5.757 ms`). Under congestion (3 queued `D`s + `S\n` = 44 B back-to-back): `S\n` completed cleanly in **84.77 ms** → `SAFE_STOP (0, 0)`, `stop_reason=ESTOP` (confirming single-frame non-burst host pacing is essential to keep E-stop at ~10.5 ms). |
| **8** | Recovery & explicit re-arm | **PASS** | Fresh `D` in `SAFE_STOP` rejected (`ERR NOT_ARMED`); stale `A` rejected (`ERR DUPLICATE_SEQ`); fresh `A 472` → `OK A 472 READY` (**14.491 ms RTT**, `L=0, R=0`); subsequent fresh `D 35 35 473` → `ACTIVE` |
| **9A** | Sustained 30 Hz & 40 Hz publishing (+ 50 Hz stress) | **PASS (30 & 40 Hz)** | **30 Hz:** 150/150 (100%), 0 errors, mean RTT **20.83 ms**, 0 drift. **40 Hz:** 200/200 (100%), 0 errors, mean RTT **22.32 ms**, 0 drift. **50 Hz:** Saturated at ~44 Hz ceiling (220/250 acked, 3 malformed, RTT drifted 52.8→124.5 ms). |
| **9B** | Stale-command burst test (4 cmds / 56 B single write) | **PASS** | 4/4 accepted within 64 B USB CDC FIFO; Brain immediately landed on latest `(80, -80, seq=1078)`; post-burst RTT **18.33 ms** (zero lingering lag). |

### Watchdog Timing Verification (Measured vs. 250 ms Target)
All measurements below are **actual hardware timings** (Brain `brain.timer.system()` ms vs. macOS `time.perf_counter()`):

| Trigger Scenario | Brain-Measured Elapsed (ms) | Host-Observed Elapsed (ms) | Resulting State & Outputs |
|---|---:|---:|---|
| Test 2 (Malformed spam) | **270 ms** | 278.92 ms | `SAFE_STOP (0, 0)` / `WATCHDOG` |
| Test 3 (Out-of-range spam) | **258 ms** | 266.11 ms | `SAFE_STOP (0, 0)` / `WATCHDOG` |
| Test 4 (Duplicate/stale spam) | **252 ms** | 260.77 ms | `SAFE_STOP (0, 0)` / `WATCHDOG` |
| Test 5 (Host `SIGKILL`) | **250 ms** | — (reconnected after 320 ms) | `SAFE_STOP (0, 0)` / `WATCHDOG` |
| Test 6 (Physical USB unplug, battery on) | **275 ms** | Host detected `Errno 6` at 147.4 ms | `SAFE_STOP (0, 0)` / `WATCHDOG` |

*Spread (250–275 ms) exactly matches the 25 ms supervisor poll interval (`250 ms` threshold + `0–25 ms` poll quantization). Documented guarantee: **250–275 ms**.*

---

## 3. Performance & Latency Measurements

### Sustained Publishing Benchmarks (5.0 s each, pipelined latest-state, 5 Hz LCD active)

| Rate | Sent / Acked | Rejected / Missing | Host TX Mean (ms) | Brain Proc Mean / P95 (ms) | End-to-End RTT Mean / Median / P95 / Max (ms) | First-20 vs Last-20 RTT (Drift Check) | LCD Rate | Watchdog Trips |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| **30 Hz** | 150 / 150 (100%) | 0 / 0 | 0.081 | 11.79 / 15.77 | **20.83** / 20.65 / 22.51 / 28.74 (σ=1.63) | 20.97 ms → 20.12 ms (**−0.85 ms, no drift**) | 4.40 Hz | 0 |
| **40 Hz** | 200 / 200 (100%) | 0 / 0 | 0.086 | 12.52 / 17.55 | **22.32** / 21.87 / 27.57 / 29.01 (σ=2.44) | 21.77 ms → 22.30 ms (**+0.52 ms, no drift**) | 4.20 Hz | 0 |
| **50 Hz (stress)** | 250 / 220 (88%) | 3 / 30 | 0.120 | 13.30 / 20.48 | **111.30** / 108.26 / 192.08 / 206.59 (σ=54.34) | 52.76 ms → 124.47 ms (**saturated!**) | 4.60 Hz | 0 |

Standalone [vexbridge_client.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/vexbridge_client.py) verification at 40 Hz (2.0 s): **80/80 acked (100%)**, 0 missing, 0 errors, TX mean **0.088 ms**, Brain proc mean **12.73 ms**, RTT mean **23.25 ms** (median **22.93 ms**, min **16.60 ms**, max **32.44 ms**).

---

## 4. Hardware & MicroPython Discoveries / Unresolved Limitations

1. **Empirical Throughput Ceiling (~44 Hz with per-command ACKs):**
   - At ~22.3 ms mean end-to-end cycle time (12.5 ms Brain processing + ~10 ms USB CDC round-trip), the IQ2 Brain sustains **30–40 Hz with 100.0% reliability and zero queue drift**.
   - Pushing to **50 Hz (20 ms period)** exceeds the ~44 Hz ACKed processing limit, causing USB CDC RX FIFO overruns (3 malformed frames / 30 missing ACKs over 5 s, RTT climbing to 124 ms).
   - **Recommendation:** Lock the VEXBridge host publisher to **35–40 Hz** (or suppress per-frame `OK D` ACKs and ACK every Nth frame / on telemetry poll if 50 Hz is ever desired).
2. **64-Byte USB CDC RX FIFO Limit:**
   - Sending 10 commands (~140 bytes) in a single unpaced `os.write()` overflowed the IQ2 USB CDC RX buffer before `rx_loop` could drain it. Sending 4 commands (56 bytes) succeeded cleanly (4/4). Host must maintain latest-state single-frame writes at ≤40 Hz (never multi-frame bursts).
3. **VEX IQ2 MicroPython RTOS Quirks Discovered on Hardware:**
   - `uselect.poll()` registers `sys.stdin` without error, but never signals `POLLIN` for USB CDC bytes → solved with a dedicated `Thread(rx_loop)` calling bounded `sys.stdin.readline(65)`.
   - `utime.sleep_ms()` does not cooperatively yield to other VEX `Thread`s reliably → must use VEX's `wait(ms, MSEC)`.
   - `_thread.allocate_lock()` interacts poorly with VEX `Thread` (causes 15–30 ms stalls and deadlocks under dual-thread `sys.stdout.write` contention) → solved with lock-free single-core state updates + `rx_in_handler` stdout handoff guard.
   - `brain.buttonCheck` exists in the Pylance stub (`vex.py`), but `hasattr(brain, "buttonCheck")` is `False` at runtime on IQ2 VM `IQ2_1_0_0_21` (calling it silently crashed the watchdog thread until diagnosed). Physical Brain-button E-stop needs the actual runtime button API name verified if desired in Phase 3.
4. **E-Stop Priority Under Serial Queueing:**
   - Because USB CDC is a FIFO byte stream, if 3 `D` commands are queued ahead of `S\n` in a single burst, `S\n` waits behind them (84.77 ms vs 10.52 ms uncongested). Enforcing single-frame latest-state transmission on the host (never bursting multiple `D` frames) keeps E-stop latency at ~10.5 ms.

---

## 5. Recommendation for Phase 3

With **all 9/9 Phase 2 tests PASSED** (including physical USB disconnect with battery), the communication & safety foundation is **ready for Phase 3 (Controller Integration — still with placeholder/bench verification before connecting drive motors)**:
1. Use **Direct USB Serial** at **40 Hz** (`25 ms` period) as the default control rate (proven 200/200, 0 errors, 22.3 ms mean RTT, 0 drift).
2. Map Xbox controller axes (with deadband e.g. `|axis| < 0.08 → 0`, clamping `[-100, 100]`, optional exponential curve) into the existing latest-state `VEXBridgeSerialClient` loop (`pygame` 2.6.1 is already installed).
3. Map dedicated Xbox buttons for **E-stop (`S`)** (e.g., `B` button) and **Explicit Re-Arm (`A <seq>`)** (e.g., `Start`/`Menu` button, requiring sticks centered near `0` before arming!).
4. Monitor `pygame` joystick disconnect events on macOS: on Bluetooth drop, immediately send `S\n` and halt drive publishing so both `S` and the Brain's 250 ms watchdog protect the robot.
