# VEXBridge `v0.3.1` — Release Notes

**Release Version:** `v0.3.1` (Non-Actuating Host-Side Portability & Maintenance Release)
**Release Date:** 2026-12-23
**Base Release:** `v0.3.0-rc1` (preserved immutably in `release/vexbridge-0.3.0-rc1/`, `16/16` SHA-256 verified)
**Package Directory:** `release/vexbridge-0.3.1/`
**Archival Manifest:** `VEXBRIDGE_v0.3.1_MANIFEST.sha256` (`18/18` SHA-256 verified)
**Hardware Scope:** **STRICTLY NON-ACTUATING** — zero motor/drivetrain APIs, USB User Port only, unchanged placeholder-only Brain protocol (`brain_protocol.py`, `target_left`/`target_right`).

---

## 1. Summary

VEXBridge `v0.3.1` is a focused host-side maintenance release addressing all five non-safety packaging, portability, documentation, and serial-error cleanup findings (`AUD-3E-1` through `AUD-3E-5`) raised during the Phase 3E independent audit of `v0.3.0-rc1`.

No new controller features, Bluetooth support, Brain protocol changes, or motor/actuator integrations are included.

---

## 2. Changes Since `v0.3.0-rc1`

1. **`AUD-3E-1` — Full Package Portability:**
   - Removed all hardcoded developer paths from `test_phase3c_faults.py`, `test_phase3d_hardening.py`, and `stadia_diagnostic.py`, using `os.path.dirname(os.path.abspath(__file__))` defaults plus `--output` / `--no-save` CLI flags on the test suites.
   - Replaced absolute `file://` hyperlinks and local paths across `STADIA_CONTROLLER_MAPPING.md`, `VEXBRIDGE_ARCHITECTURE.md`, `PHASE3C_SAFETY_AUDIT.md`, and `PHASE3D_RESULTS.md` with package-relative Markdown links.
2. **`AUD-3E-2` — Pinned `requirements.txt`:**
   - Added `release/vexbridge-0.3.1/requirements.txt` pinning `pygame==2.6.1`.
3. **`AUD-3E-3` — Exact Brain Variable Naming:**
   - Updated `PHASE3D_RESULTS.md` to reference `target_left` and `target_right` matching `brain_protocol.py:58-59`.
4. **`AUD-3E-4` — CLI Rate Help Alignment:**
   - Updated `vexbridge_client.py` `--help` and docstrings from `30-50 recommended` to `30-40 recommended; 40 Hz max` without changing protocol behavior.
5. **`AUD-3E-5` — Immediate Dead-FD Cleanup on E-Stop & Re-Arm Serial Errors:**
   - Updated `stadia_vexbridge.py` (`BRIDGE_VERSION = "0.3.1"`) so `ConnectionError` and `OSError` raised by `estop()` or `arm()` immediately invoke `_handle_serial_failure()` (forcing `SAFE_STOP("SERIAL_ERROR")`, closing the dead fd with `send_estop=False`, and re-raising).
   - Caught `TimeoutError` **before** `(ConnectionError, OSError)` so ACK timeouts remain non-fatal while holding `SAFE_STOP` and keeping the fd open.
6. **New Regression Suite (`test_phase3f_patch.py`):**
   - Added 10 host-only tests verifying `AUD-3E-1` through `AUD-3E-5` (including E-stop/Arm `OSError`, `ConnectionError`, and non-fatal `TimeoutError`, isolated `/tmp` CWD-independent execution, zero hardcoded developer paths, and Markdown link integrity).

---

## 3. Verification Summary

- **Clean Virtual Environment (from `requirements.txt` only, Python `3.13.5` + `pygame==2.6.1`, no Brain/controller connected):**
  - Existing baseline host tests: **47 / 47 PASS** (`12` Phase 3B + `15` Phase 3C + `20` Phase 3D)
  - New Phase 3F patch & portability tests: **10 / 10 PASS** (`test_phase3f_patch.py`)
  - Total host tests: **57 / 57 PASS** (both in `release/vexbridge-0.3.1/` and in an isolated copy executed from `/tmp`)
- **Physical Hardware Verification in Phase 3F:** **None performed** (host-side maintenance release; inherits Phases 2–3D physical Brain verification where `brain_protocol.py` and the 40 Hz drive path were unchanged).
- **Safety Invariants:** All 12 Phase 3E safety invariants verified preserved (`stadia_input_mapper.py`, `stadia_safety.py`, and `brain_protocol.py` unchanged).

---

## 4. Quick Start & Integrity Verification

```bash
# Verify archival SHA-256 checksums (18/18 OK)
shasum -a 256 -c VEXBRIDGE_v0.3.1_MANIFEST.sha256

# Create a clean virtual environment and run all 57 host-only tests
python3 -m venv /tmp/vexbridge-venv
/tmp/vexbridge-venv/bin/pip install -r release/vexbridge-0.3.1/requirements.txt
cd release/vexbridge-0.3.1
PYTHONDONTWRITEBYTECODE=1 /tmp/vexbridge-venv/bin/python test_phase3b_host.py
PYTHONDONTWRITEBYTECODE=1 /tmp/vexbridge-venv/bin/python test_phase3c_faults.py --no-save
PYTHONDONTWRITEBYTECODE=1 /tmp/vexbridge-venv/bin/python test_phase3d_hardening.py --no-save
PYTHONDONTWRITEBYTECODE=1 /tmp/vexbridge-venv/bin/python test_phase3f_patch.py
```

---

## 5. Known Limitations

1. **`AUD-4` (Low, accepted):** Lock-free `rx_in_handler` stdout guard in `brain_protocol.py` (IQ2 MicroPython `Thread` lock constraint; zero errors across >27,000 verified frames).
2. **40 Hz Maximum Rate:** `MAX_RATE_HZ = 40.0` (`50 Hz` saturates IQ2 64 B USB CDC RX FIFO).
3. **Wired USB Stadia Only:** Bluetooth unsupported; unrecognized GUIDs rejected; triggers unmapped with pre-HID `0.0` guard.
4. **Non-Actuating Scope:** No motor control, drivetrain configuration, or physical robot driving.
