# VEXBridge Release Notes — `v0.3.1`

**Release Tag:** `0.3.1` (Non-Actuating Host-Side Portability & Maintenance Release)
**Base Release:** `v0.3.0-rc1` (preserved immutably in `release/vexbridge-0.3.0-rc1/`)
**Release Date:** 2026-12-23
**Status:** Host-Side Maintenance Release — **Zero Motor / Actuator APIs**

---

## Summary

VEXBridge `v0.3.1` is a focused host-side maintenance release resolving all five non-safety packaging, portability, documentation, and fail-closed cleanup findings (`AUD-3E-1` through `AUD-3E-5`) identified during the Phase 3E independent release audit of `v0.3.0-rc1`.

No new controller features, Bluetooth support, Brain protocol changes, or motor/drivetrain APIs were introduced.

> **SAFETY NOTICE:** `v0.3.1` remains **strictly non-actuating**. It targets the unchanged Phase 2 placeholder-only Brain protocol (`brain_protocol.py` Slot 7, `target_left`/`target_right`) and enforces the `40 Hz` USB User Port ceiling.

---

## What Changed in `v0.3.1` (Phase 3F)

- **`AUD-3E-1` — Portable Paths & Relative Documentation Links:**
  - Replaced hardcoded developer paths in [test_phase3c_faults.py](test_phase3c_faults.py), [test_phase3d_hardening.py](test_phase3d_hardening.py), and [stadia_diagnostic.py](stadia_diagnostic.py) with `os.path.dirname(os.path.abspath(__file__))` defaults plus `--output` / `--no-save` CLI options on test suites.
  - Replaced local `file://` links and developer paths across [STADIA_CONTROLLER_MAPPING.md](STADIA_CONTROLLER_MAPPING.md), [VEXBRIDGE_ARCHITECTURE.md](VEXBRIDGE_ARCHITECTURE.md), [PHASE3C_SAFETY_AUDIT.md](PHASE3C_SAFETY_AUDIT.md), and [PHASE3D_RESULTS.md](PHASE3D_RESULTS.md) with package-relative Markdown links.
- **`AUD-3E-2` — Pinned Dependency File:** Added [requirements.txt](requirements.txt) pinning `pygame==2.6.1`.
- **`AUD-3E-3` — Brain Placeholder Variable Documentation:** Corrected [PHASE3D_RESULTS.md](PHASE3D_RESULTS.md) to reference `target_left` and `target_right` matching `brain_protocol.py`.
- **`AUD-3E-4` — CLI Rate Wording Consistency:** Updated [vexbridge_client.py](vexbridge_client.py) `--help` and docstrings from `30-50 recommended` to `30-40 recommended; 40 Hz max` without modifying protocol behavior.
- **`AUD-3E-5` — Immediate Dead-FD Cleanup on E-Stop & Arm Serial Errors:** Updated [stadia_vexbridge.py](stadia_vexbridge.py) (`BRIDGE_VERSION = "0.3.1"`) so `ConnectionError` and `OSError` raised by `client.estop()` or `client.arm()` route immediately through `_handle_serial_failure()` (forcing `SAFE_STOP("SERIAL_ERROR")`, closing the dead fd with `send_estop=False`, and re-raising), while keeping `TimeoutError` caught first and non-fatal.
- **New Patch & Portability Regression Suite:** Added [test_phase3f_patch.py](test_phase3f_patch.py) (10 tests covering `AUD-3E-1` through `AUD-3E-5`).

---

## Verification Summary (Phase 3F)

- **Clean Virtual Environment (from `requirements.txt` only, no Brain/controller connected):**
  - Baseline host-only tests: **47 / 47 PASS** (`12` Phase 3B + `15` Phase 3C + `20` Phase 3D)
  - New Phase 3F patch & portability tests: **10 / 10 PASS** ([test_phase3f_patch.py](test_phase3f_patch.py))
  - Total host-only tests: **57 / 57 PASS**
- **Physical Hardware Verification in Phase 3F:** **None performed** (host-side maintenance release; Brain protocol unchanged from Phases 2–3D where 10-minute 40 Hz endurance, 15 s regression, and live Stadia bench tests passed).
- **Safety Invariants & Scope:** All 12 Phase 3E safety invariants re-verified; zero motor APIs; zero operational VEX Comm port references.

---

## Known Limitations

1. **`AUD-4` (Low, accepted):** Lock-free `rx_in_handler` stdout guard in `brain_protocol.py` (IQ2 MicroPython `Thread` lock constraint).
2. **40 Hz Operating Ceiling:** `MAX_RATE_HZ = 40.0` (`50 Hz` saturates IQ2 64 B USB RX FIFO).
3. **Wired USB Stadia Only:** Bluetooth unsupported; unrecognized GUIDs rejected; triggers unmapped with pre-HID init guard.
4. **Non-Actuating Scope:** No motor control or physical driving.
