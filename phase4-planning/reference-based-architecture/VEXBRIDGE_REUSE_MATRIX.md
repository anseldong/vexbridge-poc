# VEXBridge Phase 4 — `v0.3.1` Reuse Matrix

**Document ID:** `VEXBRIDGE-P4-REF-REUSE-001`  
**Status:** Design Specification Only (Planning Only — Zero Files Modified; `v0.3.1` Preserved Immutable)  
**Authoritative Baseline:** `release/vexbridge-0.3.1/` (`18/18` SHA-256 verified, `57/57` host tests PASS) & Slot 7 `brain_protocol.py`  
**Hardware Reference:** Original Robot `main.py` (`222` lines, preserved untouched in its own Brain slot)  
**Date:** 2026-12-24  

---

## 1. Strict Immutability Rule

The following artifacts **MUST NEVER BE MODIFIED** during Phase 4 or any subsequent stage:
- `release/vexbridge-0.3.0-rc1/` (`VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256`, `16/16 OK`)
- `release/vexbridge-0.3.1/` (`VEXBRIDGE_v0.3.1_MANIFEST.sha256`, `18/18 OK`)
- Root `brain_protocol.py` and IQ2 Brain **Slot 7 (`vexbridge_poc`)**
- Original robot `main.py` (both source file and whichever IQ2 Brain slot currently hosts it)

All Stage A implementation work (once explicitly approved by a human) will live in a **new isolated release/working directory** (e.g., `release/vexbridge-0.4.0/` or dedicated `v0.4/` branch/folder) and deploy to a **dedicated empty IQ2 Brain slot**.

---

## 2. Complete Component Reuse & Adaptation Matrix

### 2.1 Components Preserved Untouched (Immutable Reference / Rollback)

| Asset | Current Location | Disposition | Purpose |
|---|---|---|---|
| Frozen `v0.3.1` Release Package (all 18 files) | `release/vexbridge-0.3.1/` | **Untouched (Immutable)** | Authoritative baseline & instant host rollback. |
| Frozen `v0.3.0-rc1` Release Package (all 16 files) | `release/vexbridge-0.3.0-rc1/` | **Untouched (Immutable)** | Historical release record. |
| Placeholder Brain Protocol | `brain_protocol.py` (IQ2 Brain Slot 7) | **Untouched (Immutable)** | Instant non-actuating Brain rollback for serial diagnostics. |
| Original Robot Competition Program | Supplied `main.py` (Existing Brain Slot) | **Untouched (Reference Only)** | Hardware/behavior reference & instant rollback to VEX IQ wireless controller operation. |

### 2.2 Existing `v0.3.1` Components Reused Unchanged (Stage A)

| Component / Module | Key Symbols (`release/vexbridge-0.3.1/`) | Reuse Scope | Why No Changes Needed in Stage A |
|---|---|---|---|
| **`stadia_input_mapper.py`** | `STADIA_EXPECTED_GUID`, `StadiaMapperConfig`, `apply_deadband` (`L90`), `mix_arcade_drive` (`L111`), `are_sticks_centered` (`L127`), `TriggerInitGuard` (`L143`), `StadiaInputMapper` (`L212`) | **Reuse 100% Unchanged** | Split-arcade mixing (`L=fwd+turn`, `R=fwd-turn`), `0.08` deadband, Y-invert, GUID lock, and disconnect zeroing already match both Stadia rev. A and reference `main.py` drive conventions `[VEXBRIDGE TESTED]`. *(Only extended later in Stage B if auxiliary mechanism buttons are exposed in `ControllerSnapshot`.)* |
| **`stadia_diagnostic.py`** | Diagnostic wizard & HID capture tool | **Reuse 100% Unchanged** | Hardware controller verification utility `[VEXBRIDGE TESTED]`. |
| **`requirements.txt`** | `pygame==2.6.1` | **Reuse 100% Unchanged** | Reproducible macOS Python `3.13.5` environment `[VEXBRIDGE TESTED]`. |
| **Established 4-Command Wire Protocol** | `D <L> <R> <seq>\n`, `S\n`, `A <seq>\n`, `P\n` → `OK D`, `OK S`, `OK A`, `STAT` (14 tokens), `ERR`, `EVT WATCHDOG_STOP` | **Reuse 100% Unchanged in Stage A** | Proven over `24,000/24,000` frames in `v0.3.1` `[VEXBRIDGE TESTED]`. Zero protocol breakage required to safely drive `PORT8`/`PORT5`! |

### 2.3 Existing `v0.3.1` Components Reused With Targeted, Proportionate Adaptation (Stage A)

| Component | Exact Symbols Adapted (`release/vexbridge-0.3.1/`) | Targeted Stage A Changes | Failure Mode Addressed |
|---|---|---|---|
| **`vexbridge_client.py`** | `find_iq2_user_port` (`L32`), `connect` (`L139`), `send_raw` (`L177`), `estop` (`L291`) | 1. Bind `VID 0x2888 / PID 0x0200` via `ioreg` to its exact 2 `IOCalloutDevice` nodes (instead of `ports[-1]`).<br>2. Set `IXON=0, IXOFF=0` (`IGNPAR` only) & remove unbounded `termios.tcdrain()`.<br>3. Enforce bounded `<= 50 ms` `select()` write loop in `send_raw()`.<br>4. Transmit `"\nS\n"` in `estop()` (flushes any dangling partial line without changing protocol) & `"\n"` on connect.<br>5. Keep `BrainStat`, `DriveAck`, `ping()`, `arm()`, `send_drive()`, `check_port_uncontested()` unchanged! | Wrong port on multi-CDC Mac; stalled USB TX blocking E-stop; partial write concatenating onto `"S\n"`. |
| **`stadia_safety.py`** | `SafetyController` (`L51`), `force_safe_stop` (`L88`), `update` (`L94`) | **Minimal / Optional:** Core 6-priority state machine (`SAFE_STOP` / `READY` / `ACTIVE`, E-stop > disconnect > centered fresh Menu) stays **100% unchanged** `[VEXBRIDGE TESTED]`. Accepts existing string reason codes (`"ACK_TIMEOUT"`, `"BRAIN_NOT_ARMED"`) via existing `force_safe_stop(reason)` without altering state logic! | Preserves all 12 verified `v0.3.1` host safety invariants. |
| **`stadia_vexbridge.py`** | `StadiaVEXBridge.__init__` (`L158`), `_harvest_brain_lines` (`L223`), `step` (`L292`), `shutdown` (`L425`), `main` (`L673`) | 1. Default publishing rate **`30.0 Hz`** (up to `40.0 Hz` via explicit CLI flag after endurance proof).<br>2. Initialize `300 ms` `ACK_TIMEOUT` strictly on `READY -> ACTIVE`, reset on matched `OK D`, clear on exit; on timeout force `SAFE_STOP("ACK_TIMEOUT")` + fire-and-forget `"\nS\n"` (`<= 50 ms`).<br>3. On unexpected `ERR NOT_ARMED` while `READY`/`ACTIVE` (e.g., Brain rebooted or `MOTOR_FAULT`), immediately latch `SAFE_STOP("BRAIN_NOT_ARMED")` and run `P\n` (`STAT`) to resync `seq` & report Brain `reason` before next Menu `A <seq>`.<br>4. Trap `SIGHUP` and `SIGTSTP` (`Ctrl-Z`) alongside `SIGINT`/`SIGTERM` into existing idempotent `shutdown()`. | `40 Hz` FIFO margin with motors; silent Brain blind streaming; mid-session Brain reset; terminal suspend mid-drive. |
| **Host Test Suite (`57` cases)** | `test_phase3b_host.py`, `test_phase3c_faults.py`, `test_phase3d_hardening.py`, `test_phase3f_patch.py` | Copy/port into new working directory with portable import path & `BRIDGE_VERSION == "0.4.0"` + explicit `rate_hz=40.0` where legacy timing tests expect `40 Hz`, preserving all 57 safety scenarios (`0` regressions) while leaving `release/vexbridge-0.3.1/` untouched. | Prevents regressions in proven host safety behavior. |

### 2.4 New Components Required (Stage A MVP)

| New Component | Target Location (Post-Approval Only) | Purpose & Scope |
|---|---|---|
| **Standalone Brain Drivetrain Program** (e.g., `brain_drivetrain.py` — ~220–260 LOC) | Deployed to a **dedicated empty IQ2 Brain slot** (NOT Slot 7, NOT original `main.py` slot) | Single-file IQ2 MicroPython program containing: (1) 8-slot lock-free `SpscLineRing` + `rx_loop` producer; (2) single-threaded `BrainController` implementing unchanged `D`/`S`/`A`/`P` protocol, `SAFE_STOP("BOOT")`, wrap-safe `250 ms` watchdog, same-batch `"S"` immediate stop, proportional speed scaling, and lightweight `dt_ms` slew; (3) `DrivetrainInterface` bound strictly to verified **`PORT8` (left)** and **`PORT5` (right)** (`configure_all()` on boot & `A`, per-side zero `stop(BRAKE)`, `installed()`, `try/finally: stop_all(COAST)`). |
| **Stage A Host & Mocked Brain Test Suite** (e.g., `test_stage_a.py`) | New working directory `tests/` | Unit tests for `SpscLineRing`, `BrainController`, mocked `DrivetrainInterface`, `C3-01` same-batch E-stop, proportional scaling, per-side zero `stop(BRAKE)`, wrap-safe timer, `300 ms` `ACK_TIMEOUT`, `"\nS\n"` framing, `ioreg` port binding, `SIGHUP`/`SIGTSTP`, and **static AST audit** proving zero references to `PORT1`, `PORT6`, `PORT9`, `PORT10`, `Controller`, `buttonCheck`, or `play_sound`. |

### 2.5 Future New Components (Deferred to Stage B/C Only)

| Future Component | Stage | Purpose |
|---|---|---|
| `ConveyorController` (`PORT9`), `LiftController` (`PORT10`), `CatapultController` (`PORT1`/`PORT6`) | Stage B1 / B2 / B3 | Non-blocking, single-threaded mechanism handlers ticked inside Brain `main()`, strictly gated by `SAFE_STOP`. |
| Extended `ControllerSnapshot` mechanism button fields & additive host-to-Brain mechanism command | Stage B | Exposes verified Stadia buttons (`R1`, `A`/`R2`, `D-Pad`, `L1`, `X`/`L2`, `Options`) without touching `B`/`Stadia` E-stop, `Menu` Re-Arm, or the `30 Hz` `D` fast path. |

---

*End of VEXBridge Reuse Matrix (`VEXBRIDGE-P4-REF-REUSE-001`). Design and documentation only; zero code written and `v0.3.1` untouched.*
