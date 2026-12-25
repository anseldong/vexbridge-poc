# VEXBridge 0.4.0 (Stage A Development Build — `PORT8`/`PORT5` Drivetrain)

**Status:** Hardware-Independent Development Build — **Verified in Simulation Only (NOT Physically Tested on Robot Hardware)**  
**Frozen Software Baseline (Untouched):** `../release/vexbridge-0.3.1/` & Brain Slot 7 `brain_protocol.py`  
**Hardware Reference (Untouched):** Original robot `main.py`  

---

## 1. Scope of This Build (Stage A — Drivetrain Foundation)

This development build implements a standalone VEX IQ Gen 2 drivetrain control program built on VEXBridge `v0.3.1`'s proven host architecture and established 4-command ASCII User Port wire protocol (`D`, `S`, `A`, `P`):

- **Drivetrain ONLY:**
  - **Left drive motor:** `Ports.PORT8` (reference `reversed=True` — must be physically verified on elevation blocks before floor driving)
  - **Right drive motor:** `Ports.PORT5` (reference `reversed=False` — must be physically verified on elevation blocks before floor driving)
- **Deferred Mechanisms (Explicitly Excluded From Stage A):**
  - `PORT1`, `PORT6` — Dual-motor catapult (**never referenced in Stage A code**)
  - `PORT9` — Conveyor belt (**never referenced in Stage A code**)
  - `PORT10` — L4 lift (**never referenced in Stage A code**)
  - `PORT2, 3, 4, 7, 11, 12` — Unreferenced (physical state unverified)

---

## 2. Directory Layout

```text
v0.4.0/
├── README.md                    # Setup, architecture summary, and limitations
├── TEST_RESULTS.md              # Exact hardware-independent test results (84/84 PASS)
├── MANIFEST.json                # SHA-256 development manifest for all v0.4.0 files
├── requirements.txt             # Pinned Python dependency (pygame==2.6.1)
├── brain/
│   └── brain_drivetrain.py      # Standalone IQ2 MicroPython Stage A program (PORT8/PORT5 only)
├── host/
│   ├── stadia_input_mapper.py   # Reused unchanged from v0.3.1
│   ├── stadia_safety.py         # Reused unchanged from v0.3.1
│   ├── stadia_diagnostic.py     # Reused unchanged from v0.3.1
│   ├── vexbridge_client.py      # Non-blocking TX (IXON=0, no tcdrain, <=50 ms), \nS\n, ioreg binding
│   └── stadia_vexbridge.py      # 30.0 Hz default, 300 ms ACK_TIMEOUT, EVT READY reset, SIGHUP/SIGTSTP
└── tests/
    ├── _path_setup.py           # Portable import path helper
    ├── mock_vex.py              # Hardware-independent simulated VEX IQ2 Motor/Brain/Timer module
    ├── test_stage_a_static.py   # Static AST, syntax, forbidden-port & rx_loop ownership audit (7 tests)
    ├── test_stage_a_brain.py    # Mocked Brain protocol, SPSC ring & PORT8/PORT5 motor tests (13 tests)
    ├── test_stage_a_host.py     # Host unit & full Host<->Mocked-Brain E2E integration tests (7 tests)
    ├── test_phase3b_host.py     # Ported v0.3.1 regression suite (12 tests)
    ├── test_phase3c_faults.py   # Ported v0.3.1 regression suite (15 tests)
    ├── test_phase3d_hardening.py# Ported v0.3.1 regression suite (20 tests)
    ├── test_phase3f_patch.py    # Ported v0.3.1 regression suite (10 tests)
    └── run_all_tests.py         # Runs all 7 suites (84 tests) from /tmp
```

---

## 3. Setup & Running Hardware-Independent Tests

### Environment
- macOS with Python `3.13.5` and `pygame==2.6.1`:
  ```bash
  pip install -r requirements.txt
  ```

### Run the Complete Test Suite (Zero Hardware Required)
```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/run_all_tests.py
```

### Run Individual Test Suites
```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/test_stage_a_static.py
PYTHONDONTWRITEBYTECODE=1 python3 tests/test_stage_a_brain.py
PYTHONDONTWRITEBYTECODE=1 python3 tests/test_stage_a_host.py
```

---

## 4. Key Implementation Details & Deviations From Earlier Planning

- **Unchanged Core Wire Protocol (`D`, `S`, `A`, `P`):** Preserves `v0.3.1`'s exact 4-command ASCII framing (`OK D`, `OK S`, `OK A`, 14-token `STAT`, `ERR`, `EVT WATCHDOG_STOP`, plus the existing `EVT READY` boot line already emitted by `brain_protocol.py`). No new wire commands (`C`/`M`/`EVT MOTOR_FAULT`) were introduced in Stage A.
- **Single-Threaded Brain Ownership:** `rx_loop` only reads bounded lines (`readline(65)`) and pushes to an 8-slot lock-free `SpscLineRing`. `BrainController` / `main()` exclusively owns command parsing, wrap-safe `250 ms` watchdog, same-batch `"S"` immediate stop, proportional speed scaling (`scale_speed_pct`), asymmetric `dt_ms` slew (`200%/s` accel, `800%/s` decel, `0`-tick neutral/stop bypass), `DrivetrainInterface` (`PORT8`/`PORT5`), and all `sys.stdout.write()` calls.
- **`OK D` Echo Convention:** `OK D` echoes the proportionally scaled target `(scaled_l, scaled_r)` so host HUD and logs reflect actual applied targets (equals raw `(L, R)` when `max_speed_pct == 100`).
- **Configurable Bring-Up Limits:** `DRIVETRAIN_CONFIG` defaults to `max_speed_pct = 30`, `max_torque_pct = 40`, and host defaults to **`30.0 Hz`** (`--allow-40hz` required in CLI for rates up to `40.0 Hz`).
- **Proportionate Simplifications (Documented Deviations From `Phase 4 Rev 2.1`):**
  - Deferred uncalibrated software battery/thermal runtime cutoffs (`6600/6000 mV`, `55/50 °C`) until real IQ2 battery/motor readings are collected during future authorized Brain-only and bench probes (IQ Smart Motors retain built-in MSP430 thermal/overcurrent protection).
  - Deferred additive `CFG`/`MSTAT` commands until Stage B mechanisms require protocol extensions.

---

## 5. Known Limitations & Unverified Physical Assumptions

**NO physical Brain deployment or physical motor testing has been performed.** Before any future physical bring-up (which requires explicit human approval):
1. **Physical Port & Polarity Verification:** End-to-end cable trace confirming `PORT8` = Left Drive, `PORT5` = Right Drive, and `PORT1`/`PORT6` = Catapult; elevated-block verification of `left_reversed=True` / `right_reversed=False` and gear-stage parity.
2. **Auxiliary Mechanism Safing:** Mechanically unload/de-tension the `PORT1`/`PORT6` catapult, lower the `PORT10` L4 lift to its bottom stop, power OFF the VEX IQ Wireless Controller, and select an empty Brain slot preserving both Slot 7 (`brain_protocol.py`) and the original `main.py` slot.
3. **Unverified IQ2 Runtime Behaviors:** Concurrent `sys.stdin.readline(65)` (`rx_loop`) + `sys.stdout.write()` (`main()`) thread safety on `IQ2_1_0_0_21`, actual `Motor` API µs costs and `installed()` unplug debounce latency, live `IXON=0`/no-`tcdrain()` USB CDC stability, `brain.timer` bit-width, and VEXos raw-crash motor stop behavior.

See [TEST_RESULTS.md](TEST_RESULTS.md) and [MANIFEST.json](MANIFEST.json) for full verification details.
