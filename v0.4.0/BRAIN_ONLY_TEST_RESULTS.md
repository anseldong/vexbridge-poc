# VEXBridge 0.4.0 — Stage A Brain-Only Verification Results (Zero Motors Connected)

**Execution Date (UTC):** `2026-12-25T02:23:20Z`  
**Hardware Under Test:** VEX IQ 2nd Gen Brain (`AnselVEXIQGen2Brain`, `VEXOS 1.0.9.0` / `0x01000900`, Python VM `IQ2_1_0_0_21` / `0x01000015`, battery `88%`, `radio_linked = 0`)  
**Connected Actuators / Sensors:** **0 (`deviceCount = 0`)** — NO motors, catapult, conveyor, lift, or sensors attached  
**Deployed Slot:** Confirmed-empty **Slot 3** (`brain_drivetrain`, `18,371` bytes); **Slot 7 (`vexbridge_poc`)**, **Slot 5 (`tinybrain`)**, and Slots `1, 2, 4, 6, 8` preserved untouched  
**Runtime Serial Transport:** USB User Port `/dev/cu.usbmodem1103` ONLY (`IXON=0, IXOFF=0`, no `termios.tcdrain()`; Comm port untouched by host runtime)  
**Raw Timestamped Capture:** [captures/brain_only_20261225T022320Z.json](captures/brain_only_20261225T022320Z.json)  
**Scope Disclaimer:** **Brain-only verification ONLY. NO motor-control actuation, arming, or physical robot behavior was tested or claimed verified.**

---

## 1. Ten-Check Verification Summary (`10/10 PASS`)

| # | Verification Check | Result | Measured Evidence / Telemetry |
|---|---|---|---|
| **1** | Program startup & `SAFE_STOP("BOOT")` | **PASS** | `STAT SAFE_STOP 0 0 0 0 0 0 0 0 BOOT 0 0 418573` (`ping_rtt = 26.434 ms`, `left=0, right=0, seq=0`). |
| **2** | `EVT READY SAFE_STOP` & `STAT` telemetry | **PASS** | Captured `EVT READY SAFE_STOP 0 0 418558` on boot; 14-token `STAT` parsed cleanly; `bg_tick` advanced `+3` over `550 ms` (`brain_ms` `+593 ms`). |
| **3** | `D` rejection while disarmed | **PASS** | `D 50 50 1`, `D -100 100 2`, `D 0 0 3` all returned `ERR NOT_ARMED SAFE_STOP <seq> ...` (`41.4–46.8 ms` RTT); targets stayed `(0, 0)`, `last_seq = 0`. |
| **4** | E-stop & repeated E-stop handling (`"\nS\n"` × 5) | **PASS** | `5/5` returned `OK S SAFE_STOP 0 0 ...`; RTT `min=37.036 ms`, `median=38.178 ms`, `mean=38.237 ms`, `max=40.529 ms`; `estops` incremented `+5`, `reason=ESTOP`. |
| **5** | Malformed, oversized, partial, & recovered frames | **PASS** | `6/6` malformed/out-of-range returned exact `ERR MALFORMED` / `ERR OUT_OF_RANGE`; `91`-byte line returned `ERR LINE_TOO_LONG`; dangling `"D 80 "` + `"\nS\n"` recovered cleanly in `48.003 ms` (`ERR MALFORMED` + `OK S SAFE_STOP`). |
| **6** | `A` rejection with zero motors (`ERR HW_FAULT`) | **PASS** | `A 1` and `A 2` both returned `ERR HW_FAULT SAFE_STOP <seq> ...` (`33.8–34.3 ms` RTT); Brain stayed `SAFE_STOP`, `reason=MOTOR_FAULT`, `last_seq = 0`. |
| **7** | Idle `stdin` (`3.0 s`) & concurrent `stdout` | **PASS** | Over `3.022 s` idle, `bg_tick` advanced `+14` (`~4.6 Hz` supervisor/LCD), `brain_ms` advanced `+3025 ms`, post-idle `P\n` RTT `20.770 ms` (zero starvation or deadlock). |
| **8** | USB serial stability at `30.0 Hz` (`20 s`, non-actuating) | **PASS** | `IXON=0/IXOFF=0` verified (`iflag=4`); `583/583` (`100.0%`) ACKed over `20.003 s` (`29.15 Hz` sync wait-per-frame), `0` corrupt, `0` timeouts, `brain_ms` 100% monotonic. `tx_ms`: mean `0.028 ms`, max `0.105 ms`. `rtt_ms`: mean `33.062 ms`, P95 `36.952 ms`, max `39.584 ms`. `estop_proc_us`: mean `3975 µs`, P95 `6570 µs`, max `8968 µs`. *(5 s `40 Hz` sync probe also achieved `146/146`, `0` errors, mean RTT `34.351 ms`, max `39.391 ms`.)* |
| **9** | Brain reset detection & host fail-safe (`StadiaVEXBridge`) | **PASS** | Restarting Slot 3 while `StadiaVEXBridge` stepped live on `/dev/cu.usbmodem1103` triggered `brain_resets_detected = 1`, `host_state = SAFE_STOP`, `host_reason = BRAIN_RESET`, `drives_sent = 0`, `_needs_ping_resync = True`. |
| **10** | Clean shutdown & recovery after reconnect | **PASS** | `bridge.shutdown()` returned `shutdown_estop_ok = True` and closed fd cleanly (`lsof` empty); fresh client reconnect succeeded (`ping = 29.53 ms`, `estop = 38.59 ms` → `OK S SAFE_STOP`). |

---

## 2. Unexpected Behaviors Discovered & Fixed During Verification

Two genuine hardware/OS behaviors were discovered immediately during bench bring-up and resolved before completing the 10/10 run:

1. **macOS `ioreg` Plane Mismatch (`host/vexbridge_client.py`):**  
   `ioreg -p IOUSB -l -w 0` stops at `IOUSBHostDevice` on macOS and does not descend into `IOService` child `IOSerialBSDClient` / `IOCalloutDevice` entries (returning `[]`). Switching `find_iq2_user_port()` to `ioreg -r -c IOUSBHostDevice -l -w 0` resolved `['/dev/cu.usbmodem1101', '/dev/cu.usbmodem1103']` and selected `/dev/cu.usbmodem1103` cleanly.
2. **IQ2 MicroPython `~42 KB` Heap Compilation Limit (`brain/brain_drivetrain.py`):**  
   A diagnostic probe measured `gc.mem_free() = 42,288` bytes on `IQ2_1_0_0_21` (`sys.platform == "vexiq2"`, `__name__ == "__main__"`). The initial `28,370`-byte `brain_drivetrain.py` (with verbose docstrings/comments) silently failed to compile in the `42 KB` heap. Stripping non-functional docstrings/whitespace reduced `brain_drivetrain.py` to **`18,371` bytes** (preserving 100% of logic, safety checks, and APIs), after which Slot 3 booted and passed `10/10` checks cleanly. Also lowered `GC_LOW_WATERMARK_BYTES` from `16384` to `8192` to fit the real `42 KB` heap.

## 3. Timing Observation for Future Motor Stages

- Single-threaded SPSC ring queueing (`rx_loop` → `main()` at `10 ms` tick) yields `~33.1 ms` mean RTT (`39.6 ms` max) with `0` deadlocks and `0` corruption — roughly `+11 ms` higher than `v0.3.1`'s `rx_loop`-direct placeholder (`~21.5 ms`) due to single-threaded `10 ms` tick queueing. This comfortably supports `30.0 Hz` (`33.33 ms` period) and `<= 40.5 ms` E-stop RTT (well within `60 ms` budget), and confirms why **`30.0 Hz`** is the right default rate over `40.0 Hz` until live-motor async pipelining is measured.

---

## 4. Preservation & Regression Verification

- `VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256`: **16/16 OK** (untouched)
- `VEXBRIDGE_v0.3.1_MANIFEST.sha256`: **18/18 OK** (untouched)
- Brain Slots `1, 2, 4, 5 (tinybrain), 6, 7 (vexbridge_poc), 8`: **all preserved untouched** (Slot 3 stopped cleanly at end of test)
- `v0.4.0` hardware-independent automated test suite (`tests/run_all_tests.py` from `/tmp`): **84/84 PASS** (re-verified after the two bench fixes above)
