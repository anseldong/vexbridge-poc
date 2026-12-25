# VEXBridge 0.4.0 — Stage A Supervised Physical Drivetrain Verification Report

**Execution Date (UTC):** `2026-12-25` (`03:50Z – 04:45Z`)  
**Software Version:** `VEXBridge 0.4.0-dev` (Stage A — Simple Split-Arcade `PORT8`/`PORT5` Drivetrain)  
**Test Scope:** Supervised physical drivetrain verification with **ONLY `PORT5` and `PORT8` Smart Motors connected** (`30%` speed cap, `40%` torque cap). Catapult (`PORT1`/`PORT6`), conveyor (`PORT9`), and lift (`PORT10`) were NOT connected, NOT referenced in executable code, and NOT operated.

---

## 1. Actual Hardware Configuration & Deployed Hashes

| Component | Verified Value |
|---|---|
| **Brain** | VEX IQ 2nd Gen (`AnselVEXIQGen2Brain`), `VEXOS 1.0.9.0` (`0x01000900`), Python VM `IQ2_1_0_0_21` (`0x01000015`) |
| **Connected Smart Devices (`deviceCount = 2`)** | `PORT8` Smart Motor (`FW 0x010A0000` / `1.10.0.0`, Left) & `PORT5` Smart Motor (`FW 0x010A0000` / `1.10.0.0`, Right); zero other motors/sensors attached |
| **Deployed Brain Slot** | **Slot 3** (`brain_drivetrain`, `18,513` bytes); Slots `1, 2, 4, 5, 6, 7 (vexbridge_poc), 8` preserved untouched |
| **Host Machine / Controller** | macOS arm64, Python `3.13.5`, `pygame 2.6.1`, wired `Google Stadia Controller` rev. A (`GUID 030068bad11800000094000000016800`) |
| **Serial Transport** | USB User Port `/dev/cu.usbmodem103` ONLY (`IXON=0, IXOFF=0`, no `tcdrain()`; Comm port untouched by host runtime) |
| **Final Verified Drivetrain Config** | `left_port = PORT8 (reversed=False)`, `right_port = PORT5 (reversed=True)`, `max_speed_pct = 30`, `max_torque_pct = 40`, `slew_accel = 0` |

### Deployed & Runtime File SHA-256 Hashes

| File | Bytes | SHA-256 |
|---|---:|---|
| [brain/brain_drivetrain.py](brain/brain_drivetrain.py) | `18,513` | `5e4cc953f4068bef494f94e25fc9d38f899cd426ea46bf0e4c97b0b784920eef` |
| [host/stadia_vexbridge.py](host/stadia_vexbridge.py) | `36,492` | `60feff3c7c1705787baab8b3f50442dc330858fad00c5df8b279a0370f563232` |
| [host/stadia_input_mapper.py](host/stadia_input_mapper.py) | `16,527` | `1081541b1719ab5ad0db491f4ca11c2502c2f2266cb6d3a0f72af2f001caf3d3` |
| [host/stadia_safety.py](host/stadia_safety.py) | `9,485` | `a617741f292d0df648dfd7c654e6cb0bdb8712ce47e5645dfc9d2fe2c644780d` |
| [host/vexbridge_client.py](host/vexbridge_client.py) | `22,488` | `48294e390e62e14fdc0deae5614e3eefcd7f0b971a32efa1074e1bc534583fbd` |

---

## 2. Physical Verification Results (`9/9 PASS`)

| # | Verification Requirement | Result | Observed Physical & Telemetry Evidence |
|---:|---|---|---|
| **1** | Both drivetrain motors detected | **PASS** | `vexcom --json` confirmed `deviceCount=2` (`PORT5`, `PORT8` only). Check 1 (`physical_check1_20261225T035017Z.json`): `A 1 -> OK A 1 READY` (`38.54 ms`), `S -> OK S SAFE_STOP` (`49.24 ms`). |
| **2** | Motor direction & wheel orientation correct | **PASS** | Initial `main.py` polarity (`PORT8 True / PORT5 False`) drove opposite to operator's North-facing front; updated to `PORT8 left reversed=False` / `PORT5 right reversed=True` and confirmed on live Stadia run ([captures/physical_stadia_live_v3_20hz_20261225T043900Z.json](captures/physical_stadia_live_v3_20hz_20261225T043900Z.json)). |
| **3** | Forward & reverse commands behave as expected | **PASS** | Live `20 Hz` Stadia driving confirmed Left Stick UP drives North (away) and Left Stick DOWN drives South (toward) cleanly (`655` sent, `654` acked, `0` errors, median RTT `40.5 ms`, P95 `50.1 ms`, max `54.5 ms`). |
| **4** | Left & right steering behave as expected | **PASS** | Live `20 Hz` Stadia driving confirmed Right Stick LEFT turns West and Right Stick RIGHT turns East cleanly with zero errors. |
| **5** | Combined steering & forward movement work | **PASS** | Live `20 Hz` Stadia driving confirmed smooth combined forward + turning arcs with proportional saturation scaling and zero queue drift (`first20=38.6 ms -> last20=42.3 ms`, `max_inflight=2`). |
| **6** | Neutral input stops the drivetrain | **PASS** | Confirmed in single-motor/dual-motor polarity checks (`physical_polarity_p1/p2/p3`) and live Stadia driving: releasing sticks within `0.08` deadband stops both wheels cleanly (`BRAKE`). |
| **7** | E-stop immediately enters `SAFE_STOP` | **PASS** | Confirmed via Stadia `B` button during active driving (`ESTOP_BTN_B -> OK S SAFE_STOP 0 0` in `53.81 ms` at `20 Hz`, plus `68.73 ms` and `142.42 ms` at `30 Hz`) and clean shutdown E-stop (`23.4–40.0 ms`). |
| **8** | USB disconnect & Brain reset fail safely | **PASS** | **Brain Reset** ([captures/physical_check8a_brain_reset_v2_20261225T044220Z.json](captures/physical_check8a_brain_reset_v2_20261225T044220Z.json)): Slot 3 restart triggered `BRAIN_RESET` (`EVT READY SAFE_STOP`), `0` stale `D` frames sent, clean `Menu` re-arm (`OK A 1 READY`, `29.97 ms`). **Physical USB Disconnect** ([captures/physical_check8b_usb_disconnect_20261225T044330Z.json](captures/physical_check8b_usb_disconnect_20261225T044330Z.json)): unplugging USB-C while driving (`L=+13%, R=+13%`) caused host `SERIAL_ERROR ([Errno 6] Device not configured)` -> immediate `SAFE_STOP` exit, and operator confirmed both wheels halted on their own; post-reconnect `P` verified Brain `257 ms` watchdog trip (`STAT SAFE_STOP ... WATCHDOG 257`, `wd_trips=1`). |
| **9** | Reconnection requires explicit re-arming | **PASS** | Post-USB-reconnect check ([captures/physical_check9_usb_reconnect_20261225T044440Z.json](captures/physical_check9_usb_reconnect_20261225T044440Z.json)): Brain remained `SAFE_STOP (WATCHDOG)` after replug, rejected unarmed `D 50 50 189` with `ERR NOT_ARMED SAFE_STOP 189` (`left=0, right=0`), and Brain-reset check confirmed explicit centered `Menu` press is required to return to `READY`. |

---

## 3. Unexpected Behaviors Observed & Source Changes Made

1. **`30 Hz` Live-Motor SPSC Ring Buildup (`RX_OVERFLOW` & Latency):**
   - **Observed:** On IQ2 MicroPython (`IQ2_1_0_0_21`), each active `main()` tick with live motors averages `~17.4–18.1 ms` `brain_proc_us` due to VEXos thread scheduling between `main()` and `rx_loop`. With an unconditional `wait(10, MSEC)` at the end of every tick, the Brain's drain rate (`~28.5 Hz`) fell slightly behind `30.0 Hz`, filling the original 7-slot ring in `~5.5 s` and tripping `SAFE_STOP("RX_OVERFLOW")` ([captures/physical_stadia_live_20261225T040011Z.json](captures/physical_stadia_live_20261225T040011Z.json)).
   - **Fix ([brain/brain_drivetrain.py](brain/brain_drivetrain.py)):** Changed `main()` to sleep `wait(1, MSEC)` when a batch was just processed (keeping `wait(10, MSEC)` when idle), set idle `rx_loop` sleep to `2 ms`, increased `RING_CAP` from `8` to `16`, and reduced LCD refresh from `5 Hz` (`100 ms`) to `2 Hz` (`250 ms`).
   - **Measured Result:** `30 Hz` ran `38.2 s` continuously with `0` Brain errors and `0` `RX_OVERFLOW`, but sat right at IQ2's pipe ceiling (`163.7 ms` median RTT, `5–8` queued frames, 1 transient `301.5 ms` `ACK_TIMEOUT` fail-safe). Running at **`20 Hz`** eliminated queue buildup completely: **`40.5 ms` median RTT (`50.1 ms` P95, `54.5 ms` max, `max_inflight=2`, `0` errors, `0` timeouts)** — **4×–5× lower latency** and crisp human-perceived responsiveness.
2. **Physical Orientation Relative to Original `main.py`:**
   - **Observed:** With `main.py`'s reference flags (`PORT8 left reversed=True`, `PORT5 right reversed=False`), forward/reverse and left/right were both inverted relative to the operator's North-facing front.
   - **Fix ([brain/brain_drivetrain.py](brain/brain_drivetrain.py)):** Set `left_port = Ports.PORT8 (left_reversed=False)` and `right_port = Ports.PORT5 (right_reversed=True)` in `DRIVETRAIN_CONFIG`, keeping the host split-arcade mapping completely unchanged.
3. **Host Active-Window Metric Closure ([host/stadia_vexbridge.py](host/stadia_vexbridge.py)):**
   - Closed `metrics.active_window_start` inside `_harvest_brain_lines()` on Brain-forced `SAFE_STOP` (`EVT READY`, `EVT WATCHDOG_STOP`, `ERR ... NOT_ARMED`) so `achieved_active_hz` reports accurately.
4. **Updated Stage A Test Assertions:**
   - Updated [tests/test_stage_a_brain.py](tests/test_stage_a_brain.py), [tests/test_stage_a_host.py](tests/test_stage_a_host.py), and [tests/test_stage_a_arcade.py](tests/test_stage_a_arcade.py) to reflect verified `PORT8 (False) / PORT5 (True)` polarity and `RING_CAP - 1` overflow fill count.

---

## 4. Preservation & Regression Verification

- `VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256`: **16/16 OK** (untouched)
- `VEXBRIDGE_v0.3.1_MANIFEST.sha256`: **18/18 OK** (untouched)
- Original `main.py` & root `brain_protocol.py`: **untouched**
- Brain Slots `1 (RobotArmIQ)`, `2 (82894A_repo)`, `4 (X_Drive)`, `5 (tinybrain)`, `6 (ControllerOutputs)`, `7 (vexbridge_poc)`, `8 (Tetris)`: **all preserved untouched**
- `v0.4.0` hardware-independent automated test suite ([tests/run_all_tests.py](tests/run_all_tests.py)): **8/8 suites — 91/91 PASS (`0` failures)**
