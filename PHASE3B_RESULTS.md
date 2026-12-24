# VEXBridge — Phase 3B: Stadia Input Mapping & Bench Integration Results

**Date:** 2026-12-22  
**Status:** **PASSED** — All 12/12 host-only unit tests and all 8/8 live physical Brain bench integration checks passed with zero Brain errors, zero motors/actuators connected, and zero access to the VEX Comm port (`/dev/cu.usbmodem101`) by the runtime client.

---

## 1. Control Mapping & Mixing Equations

### Verified Controller Identity
- **Hardware:** `Google LLC — Stadia Controller rev. A` (USB-C wired; no Bluetooth used)
- **USB VID / PID:** `0x18D1` / `0x9400`
- **Accepted SDL2 GUID (strict match):** `030068bad11800000094000000016800` *(any other GUID is explicitly rejected)*
- **Dynamic Tracking:** Tracked by SDL `instance_id` (verified hot-plug transition `instance_id=0 → instance_id=2`)

### Split-Arcade Control Layout (`stadia_input_mapper.py`)
| Function | Physical Stadia Control | Index | Configuration |
|---|---|---:|---|
| **Forward / Reverse** | Left Stick Y | Axis `1` | Inverted (`up = -1.0 → +1.0`), deadband `0.08` |
| **Turn (Right / Left)** | Right Stick X | Axis `2` | Non-inverted (`right = +1.0`), deadband `0.08` |
| **Primary E-Stop** | `B` button | Button `1` | Immediate `S\n` → `SAFE_STOP` |
| **Backup E-Stop** | `Stadia` logo button | Button `5` | Immediate `S\n` → `SAFE_STOP` |
| **Keyboard Backup E-Stop** | `Space`, `s`, `e`, `Esc` | Host TTY | Independent host fallback → `S\n` |
| **Explicit Re-Arm** | `Menu` (`≡`) button | Button `6` | Rising edge only + both sticks centered (`<= 0.08`) → `A <seq>\n` |
| **Analog Triggers (L2 / R2)** | L2 / R2 | Axes `4`, `5` | **Unmapped from drive**; guarded by `TriggerInitGuard` (pre-HID `0.0` treated as `None` until rest `<= -0.80` observed) |

### Normalization, Deadband & Mixing Equations
1. **Axis Normalization & Deadband (`deadband = 0.08`):**
   - `v = clamp(-raw, -1.0, +1.0)` if inverted, else `clamp(raw, -1.0, +1.0)`
   - If `|v| <= 0.08`, output `0.0`
   - Otherwise linearly rescale `[0.08, 1.0] → [0.0, 1.0]`: `sign(v) * (|v| - 0.08) / (1.0 - 0.08)`
2. **Split-Arcade Drive Mixing:**
   - `left_norm  = clamp(forward + turn, -1.0, +1.0)`
   - `right_norm = clamp(forward - turn, -1.0, +1.0)`
   - `left_pct   = clamp_int(round(left_norm  * 100), -100, +100)`
   - `right_pct  = clamp_int(round(right_norm * 100), -100, +100)`
3. **Re-Arm Centering Threshold (`rearm_center_threshold = 0.08`):**
   - Requires `max(|raw_LX|, |raw_LY|, |raw_RX|, |raw_RY|) <= 0.08` across all 4 stick axes AND a fresh `JOYBUTTONDOWN` rising edge on Button `6` (`Menu`).

| Stick Position | `(forward, turn)` | Mixed `(left_pct, right_pct)` |
|---|---:|---:|
| Neutral | `(0.0, 0.0)` | `(0, 0)` |
| Full Forward | `(+1.0, 0.0)` | `(+100, +100)` |
| Full Reverse | `(-1.0, 0.0)` | `(-100, -100)` |
| Full Right Turn | `(0.0, +1.0)` | `(+100, -100)` |
| Full Left Turn | `(0.0, -1.0)` | `(-100, +100)` |
| Forward-Right Diagonal | `(+1.0, +1.0)` | `(+100, 0)` |
| Forward-Left Diagonal | `(+1.0, -1.0)` | `(0, +100)` |
| Reverse-Right Diagonal | `(-1.0, +1.0)` | `(0, -100)` |
| Reverse-Left Diagonal | `(-1.0, -1.0)` | `(-100, 0)` |

---

## 2. Host-Only Unit Test Results (12/12 PASSED)

Executed via [test_phase3b_host.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/test_phase3b_host.py) with zero hardware or motor access:

| # | Test Case | Status | Verified Result |
|---:|---|---|---|
| 1 | Axis normalization & Y inversion | **PASS** | `-1.0` UP → `+1.0`, `+1.0` DOWN → `-1.0`, out-of-range clamped |
| 2 | Deadband behavior (`0.08`) | **PASS** | `|v| <= 0.08 → 0.0`, `0.54 → 0.50`, `1.0 → 1.0` |
| 3 | Cardinal & diagonal mixing | **PASS** | All 10 cardinal/diagonal/partial cases matched exact expected `(L, R)` |
| 4 | Trigger initialization safety | **PASS** | Pre-HID `0.0` returned `None`; `-1.0` initialized guard to `0.0`; full L2/R2 press produced `(0, 0)` drive |
| 5 | E-stop priority over drive input | **PASS** | `B`, `Stadia`, and keyboard E-stop all overrode full stick + Menu rising edge → `SAFE_STOP (0, 0)` + `S\n` |
| 6 | Re-arm rejected when sticks off-center | **PASS** | Any stick axis `> 0.08` rejected Menu re-arm with `STICKS_NOT_CENTERED` |
| 7 | Explicit re-arm centered + zero hold | **PASS** | Valid Menu press → `A <seq>\n` → `READY (0, 0)`; zero drive published until stick moved |
| 8 | Holding Menu does not repeat re-arm | **PASS** | 5 consecutive held-Menu polls generated 0 extra `A` commands; release + fresh press succeeded |
| 9 | Disconnect triggers E-stop, no stale drive | **PASS** | `JOYDEVICEREMOVED` immediately emitted `S\n` and halted `D` frames |
| 10 | Reconnect no auto-rearm + GUID rejection | **PASS** | Unexpected Xbox GUID at index 0 rejected; Stadia at index 1 selected; reconnect (`id=32`) stayed `SAFE_STOP` even when sticks moved |
| 11 | 40 Hz publishing without bursts | **PASS** | `>40 Hz` rejected (`ValueError`); 1.0 s at 40 Hz produced **40 single-line writes** (`max_lines_per_write=1`, monotonic seqs) |
| 12 | Graceful shutdown sends E-stop | **PASS** | `shutdown()` transmitted `S\n` and closed serial + pygame cleanly |

---

## 3. Controlled Brain Bench Integration Results (8/8 PASSED)

Executed live on physical VEX IQ 2nd Gen Brain (`AnselVEXIQGen2Brain`, Slot 7, placeholder outputs only, zero motors) + wired Google Stadia Controller rev. A via [stadia_vexbridge.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_vexbridge.py). Raw telemetry saved in [phase3b_bench_capture.json](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/phase3b_bench_capture.json).

### Verified Bench State Transitions
| Bench Check | Status | Timestamped Hardware Evidence |
|---|---|---|
| `READY → ACTIVE` (move stick) | **PASS** | `t=8.939s` (`READY->ACTIVE L=-1 R=1`), `t=16.487s` (`READY->ACTIVE L=-1 R=1`) |
| `ACTIVE → SAFE_STOP` via **B** (Button 1) | **PASS** | `t=10.910s`: `OK S SAFE_STOP 0 0 5104 1712601` (**14.38 ms RTT**) |
| Off-center re-arm rejected | **PASS** | `t=12.103s`: `REARM_REJECTED STICKS_NOT_CENTERED` (stayed `SAFE_STOP`) |
| `SAFE_STOP → READY` via deliberate **Menu** (Button 6, centered) | **PASS** | `t=8.099s` (`OK A 6401 READY`, 11.91 ms), `t=13.242s` (`OK A 6477 READY`, 12.47 ms), `t=23.578s` (`OK A 6568 READY`, 12.07 ms), `t=34.194s` (`OK A 6569 READY`, 12.13 ms) |
| `ACTIVE → SAFE_STOP` via **Stadia** (Button 5) | **PASS** | `t=18.851s`: `OK S SAFE_STOP 0 0 2310 1720550` (**12.88 ms RTT**) |
| Controller USB disconnect → `SAFE_STOP` | **PASS** | `t=25.642s` (`JOYDEVICEREMOVED`) → `t=25.650s`: `OK S SAFE_STOP 0 0 2463 1727356` (**8.44 ms RTT**) |
| Controller USB reconnect → stays `SAFE_STOP` | **PASS** | `t=30.157s` (`instance_id=2`, same GUID) remained `SAFE_STOP` until deliberate Menu press 4.0 s later at `t=34.194s` |
| Sustained 40 Hz operation without queue growth or errors | **PASS** | **165 sent / 163 acked** *(2 final in-flight `D`s cleared by immediate E-stops)*, **`0` missing**, **`0` Brain errors**, `max_commands_per_write=1`, **`38.31 Hz`** active average |
| Graceful shutdown (`q`) sends E-stop | **PASS** | `t=38.133s`: `SHUTDOWN_ESTOP` → `OK S SAFE_STOP 0 0` (**7.89 ms RTT**) |

### Measured Bench Latency & Publishing Performance
| Metric | Samples (`n`) | Min | Median | Mean | Std Dev | P95 | Max |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Host TX (`tx_ms`)** | 165 | 0.052 ms | 0.098 ms | **0.105 ms** | 0.030 ms | 0.158 ms | 0.210 ms |
| **Brain Processing (`proc_us`)** | 163 | 5.739 ms | 12.141 ms | **12.268 ms** | 3.083 ms | 17.575 ms | 20.748 ms |
| **Drive End-to-End RTT (`rtt_ms`)** | 163 | 16.480 ms | 23.795 ms | **23.041 ms** | 3.049 ms | 27.339 ms | 31.236 ms |
| **E-Stop RTT (`S\n`)** | 5 | 7.891 ms | 9.431 ms | **10.605 ms** | 2.866 ms | 14.383 ms | 14.383 ms |
| **Explicit Re-Arm RTT (`A\n`)** | 4 | 11.912 ms | 12.100 ms | **12.144 ms** | 0.234 ms | 12.466 ms | 12.466 ms |

- **Queue-growth / drift check:** First-20 drive RTT mean = **`24.355 ms`** → Last-20 drive RTT mean = **`21.451 ms`** (`-2.904 ms` — **zero queue growth or stale backlog**).

---

## 4. Safety, Hardware & Phase 2 Preservation Confirmation

- **No motors or actuators connected:** Confirmed throughout both host-only and Brain bench tests; Brain operated strictly on placeholder variables (`target_left`, `target_right`).
- **Phase 2 preservation:**
  - `vexbridge_client.py`: **completely unmodified** (reused directly by `stadia_vexbridge.py`).
  - `phase2_fault_tests.py`: **completely unmodified**.
  - `brain_protocol.py`: Protocol framing, validation, safety state machine, watchdog (`250–275 ms`), and 5 Hz LCD cadence are **100% preserved**; the only change was a user-requested LCD font-size reduction (`brain.screen.set_font(FontType.MONO12)` and compact 2-line display formatting) so the Brain screen telemetry no longer clips.
  - All existing VEXcode project slots (`1, 2, 4, 5, 6, 8`) remain untouched; only Slot 7 (`vexbridge_poc`) was used.
  - `stadia_vexbridge.py` never accesses the VEX Comm port (`/dev/cu.usbmodem101`).

---

## 5. Known Limitations & Notes Before Any Future Motor Review

1. **Active-rate quantization (~38.3 Hz vs 40.0 Hz nominal):** Because the main loop sleeps `2 ms` between polls and checks `(now - last_tx) >= 24.5 ms`, average publish rate landed cleanly at `38.31 Hz` (safely below the 40 Hz cap and ~44 Hz Brain saturation ceiling).
2. **USB wired only:** Bluetooth Stadia mode is intentionally excluded in Phase 3B.
3. **Physical Brain-button E-stop still unmapped:** As discovered in Phase 2, `brain.buttonCheck` is absent at runtime on IQ2 VM `IQ2_1_0_0_21`; software/controller E-stops (`B`, `Stadia`, keyboard) + Brain's `250–275 ms` watchdog remain the active safety layers.
4. **Stopped at Phase 3B:** No motor APIs, drivetrain wiring, or physical driving have been introduced; a separate safety review and explicit approval are required before any motor integration.
