# VEXBridge Release Notes — `v0.3.0-rc1`

**Release Tag:** `0.3.0-rc1` (Non-Actuating Release Candidate)
**Release Date:** 2026-12-23
**Status:** Ready for Independent Safety & Architecture Review (**No Motor / Actuator Support**)

---

## Summary

VEXBridge `v0.3.0-rc1` is the hardened, non-actuating host-side release candidate for controlling a VEX IQ 2nd Generation Brain from a wired Google Stadia Controller on macOS over the VEX USB User Port at up to `40 Hz`.

This release resolves all host-side findings (`AUD-1`, `AUD-2`, `AUD-3`, `AUD-5`, `AUD-6`) from the Phase 3C Safety Audit, enforces bounded in-flight ACK tracking with strict latest-state publishing, and packages all required host-side modules, automated regression tests, and release documentation with SHA-256 integrity verification.

> **SAFETY NOTICE:** `v0.3.0-rc1` is **strictly non-actuating**. It targets the placeholder-only Phase 2 Brain protocol (`brain_protocol.py` Slot 7) and contains **no motor APIs, drivetrain code, or actuator control**.

---

## What Changed in `v0.3.0-rc1` (Phase 3D Hardening)

- **Explicit Startup Disarm (`AUD-6`):** `StadiaVEXBridge.initialize_session()` now always starts disarmed in `SAFE_STOP` (`INIT_DISARMED`), even if the Brain reports `READY`. No `D` frames can be published until a recognized Stadia controller is connected, all four stick axes are centered within `±0.08`, a fresh **Menu** rising edge is pressed, and the Brain acknowledges `A <seq>\n`.
- **Fail-Closed Serial Error Handling (`AUD-1`):** `StadiaVEXBridge.step()` catches `(ConnectionError, OSError)` on serial write/read, immediately transitions host safety state to `SAFE_STOP` (`SERIAL_ERROR`), clears pending ACKs, closes the dead file descriptor without faking an `S\n` transmission, and re-raises. The independent Brain `250 ms` watchdog halts Brain state if the host link drops.
- **Idempotent Single-E-Stop Shutdown (`AUD-2`, `AUD-3`):** `StadiaVEXBridge.shutdown()` transitions host state to `SAFE_STOP` (`SHUTDOWN_ESTOP`) prior to logging, transmits at most **one** `S\n` frame (eliminating duplicate `S\n` in `close()`), reports failed E-stop writes accurately (`shutdown_estop_ok`, `shutdown_estop_error`, `estops_failed`), blocks post-shutdown writes, and is safe to invoke multiple times.
- **Bounded In-Flight ACK Tracking:** `_pending_drives` stores only `{seq: t_send}` timestamps (never drive payloads, never replays), bounded to `MAX_PENDING_ACKS = 8` with `PENDING_ACK_TTL_S = 0.50 s`, cleared on E-stop/Arm/Error/Shutdown. Late `OK D` lines cannot flip host state out of `SAFE_STOP`.
- **Timestamped Captures & Overwrite Protection (`AUD-5`):** Default session captures now save to unique `vexbridge_<YYYYMMDDTHHMMSSZ>_<8hex>.json` files containing `run_id` and `timestamp_utc`. Explicit `--save-json` targets refuse to overwrite existing files unless `--overwrite` is explicitly passed.
- **Portable Default Capture Directory:** Default capture output resolves relative to `stadia_vexbridge.py`'s directory rather than a hardcoded user home path.
- **New Automated Hardening Suite:** Added `test_phase3d_hardening.py` (20 regression tests covering all hardening invariants).

---

## Verification Summary

| Category | Result | Key Metrics |
|---|---|---|
| Host-only automated tests (`3B` + `3C` + `3D`) | **47 / 47 PASS** | `12` Phase 3B + `15` Phase 3C + `20` Phase 3D |
| Phase 2 physical Brain regression (`phase2_fault_tests.py`) | **PASS** | Watchdog `252–257 ms` across malformed, range, stale, and `SIGKILL`; `30/40 Hz` zero-error; `50 Hz` ceiling confirmed |
| Phase 3D automated physical Brain checks | **PASS** | Startup `READY` stays host-disarmed (`0` `D` sent); single-`S\n` shutdown (`9.522 ms`); serial drop → `250 ms` WD; 15 s 40 Hz (`600/600` acked, `21.423 ms` mean RTT, `0` errors) |
| Phase 3D live physical Stadia + Brain run | **8 / 8 PASS** | `vexbridge_20261223T213527Z_c2f3fefa.json`: Menu re-arm (`5/5`), off-center rejection, stick drive (`441` acked, `0` errors), B & Stadia E-stop, unplug → `SAFE_STOP`, replug stays disarmed, single-`S\n` shutdown (`7.96 ms`) |
| Phase 3C 10-minute 40 Hz endurance (baseline) | **PASS** | `24,000/24,000` acked, `0` errors/gaps/WD, mean RTT `21.513 ms`, `+0.107 ms` drift |

---

## Tested Hardware & Software Matrix

- **Host:** macOS arm64, Python `3.13.5`, `pygame 2.6.1` (`SDL 2.28.4`)
- **Controller:** Wired `Google LLC — Stadia Controller rev. A` (`VID 0x18D1`, `PID 0x9400`, GUID `030068bad11800000094000000016800`)
- **VEX IQ Gen 2 Brain:** `VEXOS_IQ2_1_0_9_0`, MicroPython v1.13 (`IQ2_1_0_0_21`), USB VID `0x2888` / PID `0x0200`, User Port `/dev/cu.usbmodem103` (115200 8N1 XON/XOFF)
- **Brain Program:** `brain_protocol.py` (Slot 7, placeholder-only, unchanged from Phase 3B/3C)

---

## Known Limitations & Accepted Audit Items

1. **`AUD-4` (Low, accepted):** `brain_protocol.py` uses a lock-free `rx_in_handler` stdout guard because `_thread.allocate_lock()` deadlocks VEX IQ2 `Thread`s. Zero corrupted lines across >27,000 frames.
2. **40 Hz Operating Ceiling:** Do not exceed `40 Hz` (`MAX_RATE_HZ = 40.0`); `50 Hz` saturates the IQ2 64-byte USB CDC RX FIFO.
3. **Wired USB Stadia Only:** Bluetooth mode is unsupported and unrecognized GUIDs are rejected.
4. **Triggers Unmapped:** L2/R2 remain unmapped; uninitialized `0.0` readings are gated until a physical report confirms rest near `-1.0`.
5. **No Physical Brain Check Button API:** `brain.buttonCheck` is absent in IQ2 runtime `IQ2_1_0_0_21`.
6. **Non-Actuating Only:** Motor integration requires a separate, independently approved phase with hardware E-stop, motor ramp/current limits, and physical bench sign-off.
