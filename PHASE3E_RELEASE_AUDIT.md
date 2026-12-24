# VEXBridge `v0.3.0-rc1` — Phase 3E Independent Release Audit

**Audit Date:** 2026-12-23
**Audited Artifact:** `release/vexbridge-0.3.0-rc1/` (VEXBridge `v0.3.0-rc1`, non-actuating host-side release candidate)
**Source Modified During Audit:** **NONE** (strict read-only audit of `v0.3.0-rc1`)
**Brain / Actuators Connected During Reproducibility Checks:** **NONE**
**Overall Verdict:** **PASS FOR ARCHIVAL (SAFETY-CLEAN)** with **4 low/medium non-safety packaging/portability findings** documented for a proposed follow-up patch (`v0.3.0-rc2` / `v0.3.1`).

---

## 1. Release Integrity Verification

Inspected `release/vexbridge-0.3.0-rc1/` (16 total files: 14 payload files + `MANIFEST.md` + `MANIFEST.json`) against the project root `/Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/`.

| Integrity Check | Result | Evidence |
|---|---|---|
| Required host runtime source files present | **PASS** | All 5 present: `vexbridge_client.py`, `stadia_input_mapper.py`, `stadia_safety.py`, `stadia_vexbridge.py`, `stadia_diagnostic.py`. |
| Required host regression test suites present | **PASS** | All 3 present: `test_phase3b_host.py`, `test_phase3c_faults.py`, `test_phase3d_hardening.py`. |
| Required release documentation files present | **PASS** | All 6 present: `VEXBRIDGE_ARCHITECTURE.md`, `VEXBRIDGE_SAFETY_MODEL.md`, `STADIA_CONTROLLER_MAPPING.md`, `PHASE3C_SAFETY_AUDIT.md`, `PHASE3D_RESULTS.md`, `RELEASE_NOTES.md`. |
| Manifest completeness | **PASS (with note)** | `MANIFEST.json` and `MANIFEST.md` list all 14 distributed payload files; the 2 manifest files themselves are excluded by standard non-self-hashing convention. External archival manifest `VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256` covers all 16 files (`16/16 OK`). |
| SHA-256 checksum verification | **PASS** | `14/14` matched `MANIFEST.json` (`shasum -a 256 -c`); `16/16` matched `VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256`. |
| Byte-for-byte parity with project originals | **PASS** | `14/14` payload files are byte-identical (`filecmp.cmp(..., shallow=False)`) to the originals in the project root. |
| Original project files preserved (none moved/deleted) | **PASS** | All Phase 1, 2, 3A, 3B, 3C, and 3D source files, reports, and Brain firmware (`brain_protocol.py`) remain intact in the project root. |
| Historical captures preserved (un-overwritten) | **PASS** | Pre- and post-audit SHA-256 checksums of all 7 historical/bench captures are 100% identical (table below). |
| Secrets, personal credentials, or unrelated files | **PASS (with portability finding)** | Zero private keys, tokens, passwords, API keys, or unrelated files found. However, 3 non-core Python files and 4 Markdown files retain hardcoded local `/Users/anseldong/...` paths (see `AUD-3E-1`). |
| Unintended VEX Comm port access | **PASS** | Zero operational references to `/dev/cu.usbmodem101` or VEX Comm port; only negative safety docstrings and `vexbridge_client.py:41-44`'s active refusal guard. |

### Historical Capture Integrity Checksums (Verified Unchanged Pre/Post Audit)

| Capture File | SHA-256 (Pre & Post Audit Identical) |
|---|---|
| `stadia_wizard_capture.json` | `819b545697ce4f0c85105940c40f426adbdddb01970975070022b908718a8648` |
| `phase3b_bench_capture.json` | `12f5dcc45ffbbcf7bbc32164ed67421d3e9cef6d086ca7f78283b3c9f578cd10` |
| `phase3c_bench_faults_capture.json` | `82cce560700fad32ac451dfc45dcd081b42346b35120e979e97adbbdefac196d` |
| `phase3c_endurance_capture.json` | `b256a4ff4dff529d849d8839e1070871349d8b24f471e457feb2f7a19cbabcea` |
| `phase3d_auto_brain_capture.json` | `0221052992e5d19aa463fa5a4c425502a38cc505e9914d2ac4f5727bddc302e6` |
| `phase3d_15s_regression_capture.json` | `d673089db17bfb264cc40c12f7f7a01a652ea1ee7f36cae2679a1aeca894e45` |
| `vexbridge_20261223T213527Z_c2f3fefa.json` | `eba1439743de97d38fb2825a8386670ebadf6fb7230fb29eefe58a0d81ddc068` |

---

## 2. Clean-Environment Reproducibility (No Brain Connected)

All commands were executed from `release/vexbridge-0.3.0-rc1/` (and `/tmp` for CWD-independence) using a freshly created Python virtual environment outside the repository (`venv-phase3e`) with `PYTHONDONTWRITEBYTECODE=1` so the RC directory remained unmodified.

### 2.1 Virtual Environment & Documented Dependencies

```bash
python3 -m venv "$VENV"
"$VENV/bin/python" --version
"$VENV/bin/pip" install --quiet --disable-pip-version-check pygame==2.6.1
"$VENV/bin/pip" list --format=freeze
```

Observed output:
```text
Python 3.13.5
pip==25.1.1
pygame==2.6.1
```

Zero undocumented packages (no `pyserial`, no extra third-party libraries) were required.

### 2.2 Syntax & Import Verification

```bash
(cd "$RC" && PYTHONDONTWRITEBYTECODE=1 SDL_VIDEODRIVER=dummy "$VENV/bin/python" -c '
import ast, glob, importlib
for f in sorted(glob.glob("*.py")):
    ast.parse(open(f, encoding="utf-8").read(), filename=f)
    print(f"SYNTAX OK: {f}")
for mod in ["vexbridge_client", "stadia_input_mapper", "stadia_safety", "stadia_vexbridge", "stadia_diagnostic"]:
    m = importlib.import_module(mod)
    print(f"IMPORT OK: {mod} -> {m.__file__}")
')
```

Observed output:
- **8/8 `.py` files:** `SYNTAX OK` (`stadia_diagnostic.py`, `stadia_input_mapper.py`, `stadia_safety.py`, `stadia_vexbridge.py`, `test_phase3b_host.py`, `test_phase3c_faults.py`, `test_phase3d_hardening.py`, `vexbridge_client.py`).
- **5/5 runtime modules:** `IMPORT OK` directly from `release/vexbridge-0.3.0-rc1/`.

### 2.3 Host-Only Test Suites in Clean Venv

```bash
(cd "$RC" && PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" test_phase3b_host.py)
(cd "$RC" && PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" test_phase3c_faults.py)
(cd "$RC" && PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" test_phase3d_hardening.py)
```

Observed results:
- `test_phase3b_host.py`: **12 / 12 PASS** (`=== ALL 12 PHASE 3B HOST-ONLY TESTS PASSED ===`)
- `test_phase3c_faults.py`: **15 / 15 PASS** (`=== PHASE 3C HOST FAULT SUITE: 15/15 PASSED ===`)
- `test_phase3d_hardening.py`: **20 / 20 PASS** (`=== ALL 20/20 PHASE 3D HARDENING TESTS PASSED ===`)
- **Total: 47 / 47 PASS** in clean venv with only `pygame==2.6.1`.
- *(Note: `test_phase3c_faults.py:521` and `test_phase3d_hardening.py:513` wrote their test summary JSONs to the hardcoded project root path; see Finding `AUD-3E-1`.)*

### 2.4 CLI `--help` Output Verification

```bash
(cd "$RC" && PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" stadia_vexbridge.py --help)
(cd "$RC" && PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" stadia_diagnostic.py --help)
(cd "$RC" && PYTHONDONTWRITEBYTECODE=1 "$VENV/bin/python" vexbridge_client.py --help)
```

Observed output (all exited with code `0`):
- `stadia_vexbridge.py --help`: Displays `VEXBridge 0.3.0-rc1 — Stadia Bench Client` with `--port`, `--rate` (`max 40.0`), `--deadband`, `--rearm-threshold`, `--duration`, `--save-json` (`default: unique timestamped file; refuses overwrite unless --overwrite`), `--overwrite`.
- `stadia_diagnostic.py --help`: Displays `VEXBridge Phase 3A — Stadia Controller Diagnostic` with `--mode {live,rest,capture,wizard}`, `--duration`, `--axis-threshold`, `--step-timeout`, `--save-json`, `--name`, `--guid`.
- `vexbridge_client.py --help`: Displays `VEXBridge Phase 2 Direct Serial Host Client` with `--port`, `--rate` (`30-50 recommended` — legacy Phase 2 wording; see Finding `AUD-3E-4`), `--duration`.

### 2.5 CWD-Independent Capture Paths & Non-Overwriting Timestamped Captures

Executed with working directory changed to `/tmp`:

```bash
(cd /tmp && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$RC" "$VENV/bin/python" -c '
import os, tempfile, stadia_vexbridge as sv
assert os.path.samefile(sv.DEFAULT_CAPTURE_DIR, os.environ["PYTHONPATH"])
r1, _ = sv.make_run_metadata(); r2, _ = sv.make_run_metadata()
p1 = sv.resolve_capture_path(None, r1); p2 = sv.resolve_capture_path(None, r2)
assert os.path.dirname(p1) == sv.DEFAULT_CAPTURE_DIR and p1 != p2
with tempfile.TemporaryDirectory() as td:
    tp1 = sv.resolve_capture_path(None, r1, default_dir=td)
    open(tp1, "w").write("{\"run\": 1}")
    tp1_dup = sv.resolve_capture_path(None, r1, default_dir=td)
    assert tp1_dup != tp1 and not os.path.exists(tp1_dup)
    try:
        sv.resolve_capture_path(tp1, r2, overwrite=False); assert False
    except FileExistsError:
        pass
    assert sv.resolve_capture_path(tp1, r2, overwrite=True) == tp1
')
```

Observed output:
```text
Current CWD: /private/tmp
DEFAULT_CAPTURE_DIR: /Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/release/vexbridge-0.3.0-rc1
Auto path 1 (from /tmp): .../release/vexbridge-0.3.0-rc1/vexbridge_20261224T024402Z_41e9877b.json
Auto path 2 (from /tmp): .../release/vexbridge-0.3.0-rc1/vexbridge_20261224T024402Z_fa108cf1.json
Non-overwrite collision suffix: vexbridge_20261224T024402Z_41e9877b.json -> vexbridge_20261224T024402Z_41e9877b_74d0.json
Explicit overwrite guard: PASS (refused=True, explicit_overwrite=True)
```

Post-run `ls -1a "$RC"` confirmed zero `__pycache__` or extraneous files inside `release/vexbridge-0.3.0-rc1/`.

---

## 3. Independent Safety Invariant Audit (12 / 12 VERIFIED)

Each invariant was verified directly in the `release/vexbridge-0.3.0-rc1/` Python source files and the reference Slot 7 Brain firmware (`brain_protocol.py`).

| # | Safety Invariant | Status | Verified Implementation | Verified Automated / Hardware Tests |
|---|---|---|---|---|
| 1 | **Host starts disarmed** | **VERIFIED** | `stadia_safety.py:54-58` defaults `initial_state = SAFETY_SAFE_STOP`; `stadia_vexbridge.py:275-286` sends `S\n` if Brain is `ACTIVE` and unconditionally forces `self.safety.force_safe_stop("INIT_DISARMED")` even if Brain reports `READY`. | `test_phase3d_hardening.py` Tests 11 & 12; `phase3d_auto_brain_capture.json` (`startup_brain_ready_remains_disarmed`). |
| 2 | **Unknown controller GUIDs are rejected** | **VERIFIED** | `stadia_input_mapper.py:35` pins `STADIA_EXPECTED_GUID = "030068bad11800000094000000016800"`; `271-293` (`_is_expected_guid`, `_try_attach`) and `324-339` (`_scan_existing`) record non-matching devices in `rejected_devices`, call `joy.quit()`, and refuse attachment. | `test_phase3b_host.py` Test 10; `test_phase3c_faults.py` Test 3. |
| 3 | **Controller disconnect causes `SAFE_STOP`** | **VERIFIED** | `stadia_input_mapper.py:353-356` (`JOYDEVICEREMOVED` → `_detach()`) and `390-399` (read exception → immediate disconnect); `stadia_safety.py:129-146` forces `SAFETY_SAFE_STOP` & `send_estop=True`; `stadia_vexbridge.py:325-350` clears `_pending_drives` and transmits `S\n`. | `test_phase3b_host.py` Test 9; `test_phase3c_faults.py` Tests 1, 2, 11; live run `vexbridge_20261223T213527Z_c2f3fefa.json` (`9.03 ms` RTT). |
| 4 | **Controller reconnect never automatically re-arms** | **VERIFIED** | `stadia_input_mapper.py:357-360` sets `reconnected_event=True` and resets button/trigger state; `stadia_safety.py:149-161` forces `SAFETY_SAFE_STOP` (`send_arm=False`, `publish_drive=False`); `stadia_vexbridge.py:285` also forces `INIT_DISARMED` on serial reconnect. | `test_phase3b_host.py` Test 10; `test_phase3c_faults.py` Test 11; `test_phase3d_hardening.py` Test 16; live run (`instance_id=2`) & `phase3d_auto_brain_capture.json`. |
| 5 | **Serial errors cause host `SAFE_STOP`** | **VERIFIED** | `stadia_vexbridge.py:209-221` (`_handle_serial_failure`) clears `_pending_drives`, forces `safety.force_safe_stop("SERIAL_ERROR")`, and closes dead fd (`send_estop=False`); caught on TX (`390-392`) and RX (`406-408`). *(See minor edge note `AUD-3E-5` below.)* | `test_phase3d_hardening.py` Tests 1, 2, 3; `test_phase3c_faults.py` Tests 4, 5; physical Brain `phase3d_auto_brain_capture.json` (`250 ms` WD). |
| 6 | **No `D` frames are sent while disarmed** | **VERIFIED** | `stadia_safety.py:164-225` sets `publish_drive=False` in `SAFE_STOP` and zero-hold `READY`; `stadia_vexbridge.py:302-305` blocks post-shutdown calls and `374-400` gates `D` TX strictly on `dec.publish_drive`; `brain_protocol.py:171-175` rejects `D` with `ERR NOT_ARMED`. | `test_phase3b_host.py` Tests 5–9; `test_phase3c_faults.py` Tests 1–15 (`D_after_S=False`); `test_phase3d_hardening.py` Tests 3, 11–17. |
| 7 | **E-stop takes priority over drive input** | **VERIFIED** | `stadia_safety.py:97-126` evaluates `keyboard_estop or snap.btn_b_pressed or snap.btn_stadia_pressed` as Priority 1 before all other branches (`send_arm=False`, `publish_drive=False`, `0,0`); `stadia_vexbridge.py:324-350` transmits `S\n` immediately without waiting for the 25 ms drive tick. | `test_phase3b_host.py` Test 5; `test_phase3c_faults.py` Tests 7 & 10; live run (3× B, 1× Stadia). |
| 8 | **Re-arm requires a fresh Menu press and centered sticks** | **VERIFIED** | `stadia_input_mapper.py:127-140` (`are_sticks_centered` requires all 4 axes `<= 0.08`) & `404-408` (`btn_menu_rising`); `stadia_safety.py:164-192` rejects off-center (`STICKS_NOT_CENTERED`); `stadia_vexbridge.py:352-367` calls `confirm_armed()` only after Brain replies `OK A`. | `test_phase3b_host.py` Tests 6, 7, 8; `test_phase3c_faults.py` Tests 8, 9, 10; `test_phase3d_hardening.py` Tests 13, 14, 15; live run (`REARM_REJECTED` + `5/5` Menu re-arms). |
| 9 | **No stale `D` frames are replayed** | **VERIFIED** | `stadia_vexbridge.py:181-182` stores only `{seq: t_send}` timestamps (never payloads); `384-400` encodes latest `dec.left_pct`/`dec.right_pct` once per `>= 25 ms` tick; `227-242` never retransmits on ACK and ignores `OK D` state updates while host is `SAFE_STOP`; `brain_protocol.py:177-186` rejects `seq <= last_valid_seq`. | `test_phase3d_hardening.py` Tests 17 & 18; `phase2_fault_tests.py` Tests 4 & 8. |
| 10 | **Pending ACK tracking is bounded** | **VERIFIED** | `stadia_vexbridge.py:61-62` (`MAX_PENDING_ACKS = 8`, `PENDING_ACK_TTL_S = 0.50`), `198-207` (`_prune_pending_drives`) invoked after every TX (`395`) and every step (`409`); cleared on E-stop (`329`), Arm (`353`), serial error (`214`), Brain WD/error (`248, 255`), and shutdown (`439`). | `test_phase3d_hardening.py` Test 19 (`cur=8, max=8, limit=8, evicted=22`); physical runs (peak `2` steady-state, `3` interactive). |
| 11 | **Shutdown is idempotent** | **VERIFIED** | `stadia_vexbridge.py:421-477` guards with `_shutdown_started` + cached `_shutdown_summary`, transitions host to `SAFE_STOP` (`SHUTDOWN_ESTOP`) before logging (`442`), sends at most one `S\n` (`448`), calls `client.close(send_estop=False)` (`470`), and blocks future `step()` TX (`302-305`). | `test_phase3d_hardening.py` Tests 4, 5, 6, 7, 8; `phase3d_auto_brain_capture.json` (`estops_sent=1`); live run (`7.96 ms`). |
| 12 | **Brain watchdog remains independent of host execution** | **VERIFIED** | `brain_protocol.py:48-49, 99-112, 327-354`: Brain main supervisor thread polls `check_watchdog` every `25 ms` (`wait(25, MSEC)`), independently of `rx_loop` and host process; trips `enter_safe_stop("WATCHDOG")` at `>= 250 ms` since `last_valid_drive_ms`, zeroing `target_left = 0`, `target_right = 0`. `P\n` and invalid frames never refresh `last_valid_drive_ms`. | `phase2_fault_tests.py` Tests 2–5 (`252–257 ms` incl. `SIGKILL`) & Test 6 (USB unplug `275 ms` Ph2 / `251 ms` Ph3C); `phase3d_auto_brain_capture.json` (`250 ms`). |

---

## 4. Hardware Scope Verification

| Scope Requirement | Result | Direct Code Verification |
|---|---|---|
| Does not import or invoke motor-control APIs | **PASS** | `grep` across all 8 `.py` files in `release/vexbridge-0.3.0-rc1/` and `brain_protocol.py` returned **zero** `Motor`, `DriveTrain`, `SmartDrive`, or `MotorGroup` imports or calls. |
| Does not configure drivetrain motors | **PASS** | `brain_protocol.py:37` imports strictly `from vex import Brain, FontType, Thread, wait, MSEC`. |
| Does not access the VEX Comm port | **PASS** | `vexbridge_client.py:39-44` explicitly raises `ValueError("Refusing to open ... appears to be the VEX Comm port")` if `ports[0]` is passed; auto-discovery at line `64` returns `ports[-1]` (higher suffix User Port) only after verifying `idVendor == 10376 (0x2888)` and `idProduct == 512 (0x0200)`. |
| Uses only the USB User Port | **PASS** | All serial opens go through `VEXBridgeSerialClient.connect()` (`vexbridge_client.py:131-142`) targeting `find_iq2_user_port()`, plus `check_port_uncontested()` (`67-82`) via `lsof`. |
| Retains placeholder-only Brain outputs | **PASS** | `brain_protocol.py:58-59, 93-94, 195-196, 282-283` writes drive setpoints strictly to integer variables `target_left` and `target_right` (displayed on LCD at line `348`), with zero physical actuation. |

---

## 5. Audit Findings & Proposed Patch (`v0.3.0-rc2` / `v0.3.1`)

No safety-critical defects were found in `v0.3.0-rc1`. Five non-safety packaging/portability/documentation findings were identified and left untouched in `v0.3.0-rc1` per audit policy:

| Finding ID | Severity | Location | Description | Proposed Fix in `v0.3.1` / `v0.3.0-rc2` |
|---|---|---|---|---|
| **AUD-3E-1** | Medium (Portability) | `test_phase3c_faults.py:521`, `test_phase3d_hardening.py:513`, `stadia_diagnostic.py:674`; `VEXBRIDGE_ARCHITECTURE.md`, `STADIA_CONTROLLER_MAPPING.md`, `PHASE3C_SAFETY_AUDIT.md`, `PHASE3D_RESULTS.md` | Hardcoded developer machine paths (`/Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/...`) remain in two test capture output paths, one diagnostic wizard default, and Markdown links. Running `test_phase3c_faults.py` or `test_phase3d_hardening.py` on a different host fails when writing the summary JSON. *(Note: core runtime `stadia_vexbridge.py`, `stadia_safety.py`, `stadia_input_mapper.py`, `vexbridge_client.py` have ZERO hardcoded user paths.)* | Replace hardcoded paths in `test_phase3c_faults.py`, `test_phase3d_hardening.py`, and `stadia_diagnostic.py` with `os.path.dirname(os.path.abspath(__file__))` (or `--output` CLI arg), and convert absolute `file://` doc links to relative Markdown links. |
| **AUD-3E-2** | Low (Packaging) | `release/vexbridge-0.3.0-rc1/` | No `requirements.txt` file is included in the RC directory; the sole external dependency (`pygame==2.6.1`) is documented only in prose (`RELEASE_NOTES.md`, `VEXBRIDGE_ARCHITECTURE.md`). | Add `requirements.txt` (`pygame==2.6.1`) to the release directory and include it in the manifest. |
| **AUD-3E-3** | Low (Documentation accuracy) | `PHASE3D_RESULTS.md` §6 | Refers to Brain placeholder variables as `placeholder_left_pct` / `placeholder_right_pct`; the actual variable names in `brain_protocol.py:58-59` are `target_left` / `target_right`. | Correct the variable names in release documentation to `target_left` and `target_right`. |
| **AUD-3E-4** | Low (CLI help consistency) | `vexbridge_client.py:456` | Standalone Phase 2 CLI `--help` still prints `(30-50 recommended)` even though `40 Hz` is the proven safe ceiling (`50 Hz` saturates IQ2 64 B RX FIFO; `stadia_vexbridge.py` enforces `MAX_RATE_HZ = 40.0`). | Update `vexbridge_client.py` help text to `(30-40 recommended; 40 Hz max)` when Phase 2 files are next opened for revision. |
| **AUD-3E-5** | Info / Low (Fail-closed refinement) | `stadia_vexbridge.py:347-349, 370-371` | Serial errors during `estop()` or `arm()` log the error while remaining in `SAFE_STOP` (fail-closed) and rely on the same-tick `_harvest_brain_lines()` RX error (`404-408`) to close the dead fd. Calling `_handle_serial_failure()` directly on `ConnectionError`/`OSError` there would make dead-fd cleanup immediate in all 3 TX paths. | Route `ConnectionError`/`OSError` in `estop()`/`arm()` paths through `_handle_serial_failure()` (while keeping `TimeoutError` non-fatal). |
| **AUD-4** *(carried)* | Low (Accepted) | `brain_protocol.py:69, 109, 122, 300` | Lock-free `rx_in_handler` stdout guard retained because `_thread.allocate_lock()` deadlocks VEX IQ2 MicroPython `Thread`s (`0` failures across >27,000 frames). | Retain as documented IQ2 platform constraint. |

---

## 6. Archival Disposition & Stop Condition

- **Archival Verdict:** **SUITABLE FOR ARCHIVAL AS `v0.3.0-rc1` (NON-ACTUATING RELEASE CANDIDATE)**, anchored by `VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256` (`16/16` SHA-256 verified) and `VEXBRIDGE_v0.3.0-rc1_RELEASE_NOTES.md`.
- **Recommendation Prior to Third-Party Distribution:** Apply the non-safety polish patch `v0.3.0-rc2` / `v0.3.1` (`AUD-3E-1` through `AUD-3E-5`) so test runners and diagnostic defaults work out-of-the-box on any macOS machine and `requirements.txt` is bundled.
- **Stop Condition:** Audit complete. No motor integration, physical driving, Bluetooth support, or additional controller features have been started.
