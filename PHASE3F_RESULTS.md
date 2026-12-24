# VEXBridge — Phase 3F Results: Portability Patch & Regression Audit (`v0.3.1`)

**Status:** **PASSED (Non-Actuating Host-Side Maintenance Release `v0.3.1`)**
**Date:** 2026-12-23
**Base Release:** `v0.3.0-rc1` (`release/vexbridge-0.3.0-rc1/` — **preserved 100% immutable, 16/16 SHA-256 verified**)
**New Release Package:** `release/vexbridge-0.3.1/` (**18/18 SHA-256 verified**)
**Physical Hardware Verification in Phase 3F:** **NONE PERFORMED** (host-only maintenance release; Brain protocol `brain_protocol.py` and watchdog remain completely unchanged from Phases 2–3D; zero motors or actuators connected)

---

## 1. Modified & Added File Inventory (`release/vexbridge-0.3.1/` vs `release/vexbridge-0.3.0-rc1/`)

### Files Preserved Byte-for-Byte Identical to `v0.3.0-rc1` (4)
- `stadia_input_mapper.py` — SHA-256 `0abf09d1545a859e35c98f31a106dfd5f3125efd4450d06a33e05027b1e8edc4`
- `stadia_safety.py` — SHA-256 `a617741f292d0df648dfd7c654e6cb0bdb8712ce47e5645dfc9d2fe2c644780d`
- `test_phase3b_host.py` — SHA-256 `adafc011c296b186051ce4e9c15a70115a9d9514be0a670d893097fa8f8072e2`
- `VEXBRIDGE_SAFETY_MODEL.md` — SHA-256 `0c9ea216ce0120f47f7c695b92fab620d6a452bd8c2505e449b6c2497b25bdf3`

### Files Modified in `release/vexbridge-0.3.1/` (10)

| File | Audit Item | Exact Change & Rationale |
|---|---|---|
| `stadia_vexbridge.py` | **AUD-3E-5** | Bumped `BRIDGE_VERSION = "0.3.1"`. Split `except TimeoutError` (kept non-fatal, fd open, host in `SAFE_STOP`) BEFORE `except (ConnectionError, OSError)` in both `dec.send_estop` and `dec.send_arm` branches, routing `ConnectionError`/`OSError` directly to `_handle_serial_failure()` so dead fds close immediately (`send_estop=False`) and exceptions propagate consistently with drive TX/RX. |
| `vexbridge_client.py` | **AUD-3E-4** | Updated standalone CLI `--help` (`30-40 recommended; 40 Hz max`) and two docstrings to match the verified 40 Hz ceiling. Zero protocol or runtime behavior changes. |
| `stadia_diagnostic.py` | **AUD-3E-1** | Replaced hardcoded `/Users/anseldong/...` default `--save-json` path with `os.path.join(os.path.dirname(os.path.abspath(__file__)), "stadia_wizard_capture.json")`. |
| `test_phase3c_faults.py` | **AUD-3E-1** | Replaced hardcoded output path with `DEFAULT_OUTPUT_PATH` relative to `__file__`, plus `--output` and `--no-save` CLI arguments. All 15 fault tests preserved unchanged. |
| `test_phase3d_hardening.py` | **AUD-3E-1** | Replaced hardcoded output path with `DEFAULT_OUTPUT_PATH` relative to `__file__`, plus `--output` and `--no-save` CLI arguments. All 20 hardening tests preserved unchanged. |
| `STADIA_CONTROLLER_MAPPING.md` | **AUD-3E-1** | Replaced local `file://` links with package-relative `[stadia_diagnostic.py](stadia_diagnostic.py)` link. |
| `VEXBRIDGE_ARCHITECTURE.md` | **AUD-3E-1** | Removed local `/Users/anseldong/miniconda3/bin/python3` path and converted 4 `file://` module links to relative links (and `brain_protocol.py` reference to plain code span). |
| `PHASE3C_SAFETY_AUDIT.md` | **AUD-3E-1** | Converted 4 `file://` module links to relative links and `brain_protocol.py` reference to plain code span. |
| `PHASE3D_RESULTS.md` | **AUD-3E-1**, **AUD-3E-3** | Removed hardcoded `/Users/anseldong/...` directory string; corrected placeholder variable names from `placeholder_left_pct`/`placeholder_right_pct` to `target_left`/`target_right` matching `brain_protocol.py:58-59`. |
| `RELEASE_NOTES.md` | Release docs | Updated in-package release notes for `v0.3.1`. |

### Files Newly Added to `release/vexbridge-0.3.1/` (4)
- `requirements.txt` (**AUD-3E-2**): Pins sole external dependency (`pygame==2.6.1`).
- `test_phase3f_patch.py`: 10 new host-only regression tests covering `AUD-3E-1` through `AUD-3E-5`.
- `MANIFEST.md` & `MANIFEST.json`: Regenerated for `v0.3.1` covering all 16 payload files.

### Original Project Files & Historical Captures
- **Zero original project root files or `release/vexbridge-0.3.0-rc1/` files were modified, moved, or deleted.**
- All 7 historical capture JSONs verified byte-identical via SHA-256.

---

## 2. Clean-Environment Reproducibility Results (No Brain / No Controller)

Installed into a fresh Python virtual environment (`venv-phase3f`) strictly from `release/vexbridge-0.3.1/requirements.txt`:

```text
Python 3.13.5
pip==25.1.1
pygame==2.6.1
```

- **Syntax (`ast.parse`):** **9 / 9 `.py` files OK**
- **Imports (`importlib`):** **5 / 5 runtime modules OK** directly from `release/vexbridge-0.3.1/`
- **CLI `--help`:** `stadia_vexbridge.py` (`VEXBridge 0.3.1`), `vexbridge_client.py` (`30-40 recommended; 40 Hz max`), `stadia_diagnostic.py` — all exit `0`.

---

## 3. Host-Only Test Results (Baseline vs. New)

| Category | Test Suite | Count | Result |
|---|---|---|---|
| **Existing Baseline** | `test_phase3b_host.py` (Phase 3B) | 12 | **12 / 12 PASS** |
| **Existing Baseline** | `test_phase3c_faults.py` (Phase 3C) | 15 | **15 / 15 PASS** |
| **Existing Baseline** | `test_phase3d_hardening.py` (Phase 3D) | 20 | **20 / 20 PASS** |
| **Existing Baseline Subtotal** | **3B + 3C + 3D** | **47** | **47 / 47 PASS** |
| **New Phase 3F Tests** | `test_phase3f_patch.py` (`AUD-3E-1`..`5`) | 10 | **10 / 10 PASS** |
| **Grand Total (Host-Only)** | **All 4 Suites** | **57** | **57 / 57 PASS** |

### New Phase 3F Tests (`test_phase3f_patch.py` — 10 / 10 PASS)

| # | Test Case | Result | Detail |
|---|---|---|---|
| 1 | `AUD-3E-5`: `estop()` `OSError` closes dead fd and forces `SAFE_STOP` | **PASS** | `raised=True fd=None state=SAFE_STOP reason=SERIAL_ERROR post_cmds=[]` |
| 2 | `AUD-3E-5`: `estop()` `ConnectionError` closes dead fd; `shutdown()` honest | **PASS** | `raised=True fd=None estops_sent=0 shutdown_ok=False` |
| 3 | `AUD-3E-5`: `estop()` `TimeoutError` remains non-fatal (fd kept open) | **PASS** | `raised=False fd=7 state=SAFE_STOP failed=1` |
| 4 | `AUD-3E-5`: `arm()` `OSError` closes dead fd and keeps `SAFE_STOP` | **PASS** | `raised=True fd=None state=SAFE_STOP reason=SERIAL_ERROR` |
| 5 | `AUD-3E-5`: `arm()` `ConnectionError` closes dead fd immediately | **PASS** | `raised=True fd=None state=SAFE_STOP reason=SERIAL_ERROR` |
| 6 | `AUD-3E-5`: `arm()` `TimeoutError` non-fatal; later Menu re-arm succeeds | **PASS** | `non_fatal=True recovered_state=READY arms_ok=1` |
| 7 | `AUD-3E-1`: Portable `__file__` defaults & CWD-independent `--output` | **PASS** | Verified from `/tmp` with macOS symlink-safe `os.path.samefile()` |
| 8 | `AUD-3E-1`: Zero hardcoded dev paths & all MD links resolve in package | **PASS** | `bad_paths=[] broken_links=[]` |
| 9 | `AUD-3E-2/3`: `requirements.txt` pinned & Brain variable names fixed | **PASS** | `req='pygame==2.6.1' target_vars_fixed=True` |
| 10 | `AUD-3E-4`: CLI rate help aligned with `40 Hz max` & `BRIDGE_VERSION == 0.3.1` | **PASS** | `version=0.3.1 rate_help_clean=True` |

---

## 4. Portability Verification

| Portability Check | Result | Evidence |
|---|---|---|
| Running all 57 tests from `release/vexbridge-0.3.1/` | **PASS** | 57/57 PASS with `--output` directed to temp directory. |
| Running all 57 tests from an isolated copy in `/tmp` with `cwd=/tmp` | **PASS** | All 4 suites passed; `test_phase3c_faults.py` and `test_phase3d_hardening.py` wrote default JSONs into the isolated `/tmp/.../isolated_v031/` directory (zero dependency on developer path). |
| Hardcoded developer paths or usernames in `release/vexbridge-0.3.1/` | **PASS** | `grep -rn "/Users/\|anseldong"` returned **0 matches** across all `.py` and `.md` files. |
| Relative Markdown links resolve inside package | **PASS** | `broken_links=[]` across all `.md` files in `release/vexbridge-0.3.1/`. |
| Package free of `__pycache__` and generated artifacts | **PASS** | `ls -1a` verified exactly 18 release files (`16` payload + `MANIFEST.md` + `MANIFEST.json`). |

---

## 5. Safety Invariant Regression Review (12 / 12 PRESERVED)

Direct diff inspection confirmed `stadia_input_mapper.py`, `stadia_safety.py`, and `brain_protocol.py` are **100% unchanged**, and the only behavioral change in `stadia_vexbridge.py` (`AUD-3E-5`) strengthens fail-closed serial cleanup without weakening any invariant:

1. **Startup disarm:** Preserved (`initialize_session` unchanged; Tests 3D-11, 3D-12).
2. **Controller GUID validation:** Preserved (`stadia_input_mapper.py` byte-identical; Tests 3B-10, 3C-3).
3. **Disconnect-to-`SAFE_STOP`:** Preserved (`stadia_safety.py` byte-identical; Tests 3B-9, 3C-1/2/11).
4. **No automatic re-arm:** Preserved (Tests 3B-10, 3C-11, 3D-16).
5. **Serial errors cause host `SAFE_STOP`:** Strengthened (`AUD-3E-5` closes dead fd immediately on `estop()`/`arm()` `ConnectionError`/`OSError` while keeping `TimeoutError` non-fatal; Tests 3D-1/2/3, 3F-1..6).
6. **No `D` frames while disarmed:** Preserved (Tests 3C-1..15, 3D-3/11..17, 3F-1/4).
7. **E-stop priority:** Preserved (`stadia_safety.py` Priority 1 unchanged; Tests 3B-5, 3C-7/10).
8. **Fresh centered Menu re-arm:** Preserved (Tests 3B-6/7/8, 3D-13/14/15, 3F-6).
9. **No stale `D` frame replay:** Preserved (Tests 3D-17/18).
10. **Bounded pending ACK tracking (`MAX_PENDING_ACKS = 8`, `0.50 s` TTL):** Preserved (Test 3D-19).
11. **Idempotent single-E-stop shutdown:** Preserved (Tests 3D-4..8, 3F-2).
12. **Independent Brain `250 ms` watchdog:** Preserved (`brain_protocol.py` untouched).

**Hardware scope audit:** Zero motor/drivetrain APIs (`CLEAN`); zero operational VEX Comm port references (only negative docstrings and `vexbridge_client.py:43` refusal guard).

---

## 6. SHA-256 Integrity Verification

- **Original `v0.3.0-rc1` immutability:** `shasum -a 256 -c VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256` → **16 / 16 OK**.
- **`v0.3.1` internal manifest:** `MANIFEST.json` (`release/vexbridge-0.3.1/`) → **16 / 16 OK**.
- **`v0.3.1` archival manifest:** `shasum -a 256 -c VEXBRIDGE_v0.3.1_MANIFEST.sha256` → **18 / 18 OK**.

---

## 7. Remaining Limitations & Stop Condition

- **`AUD-4` (Low, accepted):** Lock-free `rx_in_handler` stdout guard in `brain_protocol.py` (IQ2 MicroPython `Thread` lock constraint).
- **Physical re-test not performed in Phase 3F:** Host-only maintenance patch; `brain_protocol.py` and the 40 Hz drive TX path were unchanged from the physically verified `v0.3.0-rc1` baseline.
- **Non-actuating scope:** No motors, drivetrain control, Bluetooth support, or new controller mappings were added. Work stops here per Phase 3F stop conditions.
