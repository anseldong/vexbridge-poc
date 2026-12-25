# VEXBridge 0.4.0 (Stage A) — Hardware-Independent Test Results

**Build Version:** `0.4.0` (Stage A — `PORT8`/`PORT5` Drivetrain Foundation)  
**Test Execution Date:** 2026-12-24  
**Environment:** macOS (Apple Silicon) · Python `3.13.5` · `pygame 2.6.1` (`SDL 2.28.4`)  
**Execution Scope:** **100% Hardware-Independent (Host-Only, Mocked Brain, Simulated Motors, Static AST, & Regression). ZERO physical Brain or physical motor tests were performed.**

---

## 1. Exact Summary Table

| # | Suite File | Scope / Execution Domain | Passed | Failed | Total | Status |
|---|---|---|---:|---:|---:|---|
| 1 | `tests/test_stage_a_static.py` | Static AST, syntax, forbidden-port (`PORT1,6,9,10`), prohibited API, `rx_loop` ownership, non-blocking serial check | 7 | 0 | 7 | **PASS** |
| 2 | `tests/test_stage_a_brain.py` | Mocked Brain (`brain_drivetrain.py`): SPSC ring, `D`/`S`/`A`/`P` protocol, `PORT8`/`PORT5` simulated motors, scaling, slew, watchdog, timer wrap, motor unplug, same-batch E-stop | 13 | 0 | 13 | **PASS** |
| 3 | `tests/test_stage_a_host.py` | Stage A Host unit tests (`ioreg` binding, non-blocking TX, `\nS\n`, `30 Hz` CLI guard, `300 ms` `ACK_TIMEOUT`, reboot `EVT READY`, `SIGINT/SIGTERM/SIGHUP/SIGTSTP`) + End-to-End `StadiaVEXBridge <-> BrainController <-> PORT8/PORT5` integration | 7 | 0 | 7 | **PASS** |
| 4 | `tests/test_phase3b_host.py` | Ported `v0.3.1` Regression: Stadia input mapper, deadband, arcade mixing, trigger guard, E-stop, re-arm, disconnect | 12 | 0 | 12 | **PASS** |
| 5 | `tests/test_phase3c_faults.py` | Ported `v0.3.1` Regression: Host fault injection & safety state transitions | 15 | 0 | 15 | **PASS** |
| 6 | `tests/test_phase3d_hardening.py` | Ported `v0.3.1` Regression: Serial error containment, idempotent shutdown, capture uniqueness, bounded in-flight ACKs | 20 | 0 | 20 | **PASS** |
| 7 | `tests/test_phase3f_patch.py` | Ported `v0.3.1` Regression: Portability, CWD-independent `/tmp` execution, zero hardcoded paths, pinned requirements, CLI rate help | 10 | 0 | 10 | **PASS** |
| | **TOTAL (`v0.4.0` Suite)** | **7/7 Suites (Executed From `/tmp`)** | **84** | **0** | **84** | **PASS** |

---

## 2. Frozen Baseline Verification (`release/vexbridge-0.3.1/` & `v0.3.0-rc1`)

Verified completely untouched alongside `v0.4.0`:
- `VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256`: **16/16 OK**
- `VEXBRIDGE_v0.3.1_MANIFEST.sha256`: **18/18 OK**
- Immutable `release/vexbridge-0.3.1/` standalone test suite executed from `/tmp`: **57/57 PASS** (`12 + 15 + 20 + 10 = 57`, `0` failures)

---

## 3. Key Behaviors Verified in Simulation

- **Stage A Port Safety (`test_stage_a_static.py` S03–S04, `test_stage_a_brain.py` B01–B02):** `brain_drivetrain.py` references ONLY `Ports.PORT8` and `Ports.PORT5` (zero AST or text occurrences of `PORT1`, `PORT6`, `PORT9`, `PORT10`, `Controller`, `buttonCheck`, `play_sound`, `HOLD`, `DriveTrain`, or `_thread`). `DrivetrainInterface` raises `ValueError` if given catapult/conveyor/lift/duplicate ports.
- **Single-Threaded Ownership (`S05`, `B07`, `B12`):** `rx_loop` only reads and enqueues into `SpscLineRing`; `BrainController` solely owns state, watchdog, `DrivetrainInterface`, and `stdout`. Same-batch `[D, S]` causes `0` motor spin and `0` spurious `ERR`; `[A, S]` lands in `SAFE_STOP`; `[S, A]` returns `ERR ESTOP_PREEMPT`.
- **Motor Control & Conditioning (`B03`–`B06`, `B11`, `H07`):** Boot strictly `SAFE_STOP("BOOT")` (`COAST`, `0` spin); `A <seq>` re-applies `40%` torque cap & `BRAKE` after simulated replug; proportional scaling preserves `2.5:1` / `2:1` curves (`(+100, +40) -> (+30, +12)`); per-side zero (`(+100, 0)` and `(0, 0)`) calls `stop(BRAKE)` and never `spin(..., 0, PERCENT)`; asymmetric `dt_ms` slew accelerates at `200%/s`, decelerates at `800%/s`, and bypasses slew on `D 0 0` / stop; unplugging `PORT5` halts `PORT8` (`COAST`) and blocks re-arm (`ERR HW_FAULT`) until restored.
- **Host Transport & Deadman (`S07`, `H01`–`H06`):** `find_iq2_user_port()` binds `VID 0x2888/PID 0x0200` `IOCalloutDevice` nodes ignoring unrelated USB CDC devices and refusing Comm port; `IXON=0/IXOFF=0` and zero `tcdrain()`; `BlockingIOError` stall raises `TimeoutError` within `<= 60 ms`; `estop()`, `close()`, and `ACK_TIMEOUT` transmit `"\nS\n"`; default rate `30.0 Hz` with CLI `--allow-40hz` gate; `300 ms` `ACK_TIMEOUT` has zero false trips after `10 s` `READY` hold, resets on `150 ms` ACK, and halts on `>= 300 ms` silence; Brain reboot (`EVT READY`) forces host `SAFE_STOP` and resyncs via `P\n` on next Menu press; `SIGINT`, `SIGTERM`, `SIGHUP`, `SIGTSTP` registered cleanly.

---

## 4. What Is NOT Verified Yet

Physical IQ2 Brain runtime timing/concurrency, live USB CDC `IXON=0`/no-`tcdrain()` behavior, physical cable routing (`PORT8`/`PORT5` vs. `PORT1`/`PORT6`), physical wheel direction, actual motor unplug debounce latency, and floor stopping distances remain **unverified** and require separate human authorization before any hardware connection.
