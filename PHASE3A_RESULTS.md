# VEXBridge — Phase 3A: Google Stadia Controller Diagnostics Results

**Date:** 2026-12-22  
**Status:** **PASSED** — Controller enumerated, all 6 axes and all 17 buttons empirically mapped, resting drift & trigger behavior characterized, and USB hot-plug disconnect/reconnect verified. No Brain protocol files or Phase 2 code were modified, and no commands were sent to the Brain.

---

## 1. Test Environment

| Component | Observed Configuration |
|---|---|
| **Host OS** | macOS (Apple Silicon / arm64) |
| **Python / Gamepad Stack** | Python `3.13.5`, `pygame 2.6.1`, `SDL 2.28.4` |
| **Controller Hardware** | `Google LLC` — `Stadia Controller rev. A` (USB-C wired) |
| **USB VID / PID / Rev** | `0x18D1` / `0x9400` / `0x0100` |
| **`pygame` Name & GUID** | `'Google Stadia Controller'` · `'030068bad11800000094000000016800'` |
| **Diagnostic Tool** | [stadia_diagnostic.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_diagnostic.py) |
| **Raw Empirical Capture** | [stadia_wizard_capture.json](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_wizard_capture.json) |
| **Full Mapping Reference** | [STADIA_CONTROLLER_MAPPING.md](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/STADIA_CONTROLLER_MAPPING.md) |

---

## 2. Requirements Verification Checklist

| # | Requirement | Status | Observed Evidence |
|---:|---|---|---|
| 1 | Enumerate all connected `pygame` joystick devices | **PASS** | `ControllerRegistry` scans all indices `0..get_count()-1` and handles `JOYDEVICEADDED`/`JOYDEVICEREMOVED` dynamically. |
| 2 | Record device name, GUID, axes, buttons, hats | **PASS** | Recorded `'Google Stadia Controller'`, GUID `030068bad11800000094000000016800`, `axes=6`, `buttons=17`, `hats=0`, `power=wired`. |
| 3 | Display every analog axis continuously | **PASS** | `--mode live` renders 20 Hz ASCII bar graphs, raw values, rest baselines, deltas, and session min/max for all 6 axes. |
| 4 | Display button press/release events | **PASS** | All 17 buttons (`0..16`) verified via `JOYBUTTONDOWN`/`JOYBUTTONUP`; zero duplicates, zero unmapped buttons. |
| 5 | Display trigger behavior including resting values | **PASS** | Discovered SDL2 pre-HID `0.0` quirk → true post-HID rest is **`-1.00000`**, full press **`+0.99997`** on Axis 4 (L2) and Axis 5 (R2). |
| 6 | Identify stick center values and drift | **PASS** | 2.5 s post-movement sampling measured **`0.00000` mean and `0.00000` peak-to-peak drift** across Axes 0–3; cross-axis motion deflection up to `0.071`–`0.134` informs the `0.08` deadband. |
| 7 | Detect controller disconnect and reconnect | **PASS** | Unplug triggered `JOYDEVICEREMOVED (instance_id=0)` (`active=0`); replug after **5.77 s** triggered `JOYDEVICEADDED (device_index=0, instance_id=2)` with zero crashes. |
| 8 | Handle multiple controllers without assuming index 0 | **PASS** | `ControllerRegistry` keys active devices by SDL `instance_id` (verified incrementing `0 → 2` on hot-plug) and supports `--name` / `--guid` filtering and multi-controller rendering. |
| 9 | Clean terminal interface with readable live values | **PASS** | ANSI live dashboard (`stadia_diagnostic.py`), plus `--mode rest`, `--mode capture`, and `--mode wizard`. |

---

## 3. Empirical Findings & Key Surprises

1. **SDL2 Pre-HID Trigger Initialization (`0.0 → -1.0` jump):**
   - In the initial `--mode rest` check (before touching any control), all 6 axes read `0.00000`.
   - On the very first physical stick push during the wizard (`left_stick_right`), the Stadia controller's first HID report snapped **Axis 4 (L2)** and **Axis 5 (R2)** from `0.0` to their real resting value **`-1.00000`** simultaneously with **Axis 0 (Left Stick X)** reaching `+0.99997`.
   - **Design action for Phase 3B:** Never trust uninitialized axis values on startup; require an explicit rising-edge Re-Arm press (`Menu` = button 6) with verified centered drive sticks before sending any non-zero drive commands. (And stick-based driving on Axes 1 & 3 / 2 avoids trigger rest-offset ambiguity altogether.)
2. **Stadia Button Indices Differ Substantially from Xbox Defaults:**
   - Face buttons: `A=0, B=1, X=2, Y=3`
   - Center buttons: `Options=4, Stadia=5, Menu=6, Capture=15, Assistant=16`
   - Stick clicks & bumpers: `L3=7, R3=8, L1=9, R1=10`
   - D-Pad: `Up=11, Down=12, Left=13, Right=14` (`hats = 0`)
3. **Stick Vertical Polarity Is Inverted:**
   - Pushing Left Stick Up (`axis 1`) or Right Stick Up (`axis 3`) yields **`-1.0`**. Phase 3B must invert Y axes so forward stick push commands positive forward velocity.
4. **Hot-Plug `instance_id` Changes Across Reconnects:**
   - Unplugging and replugging incremented SDL's `instance_id` from **`0` to `2`**. Phase 3B must track controllers dynamically by `instance_id` / GUID rather than caching `Joystick(0)` or assuming `instance_id == 0`, and must **immediately stop publishing + send `S\n`** on `JOYDEVICEREMOVED` and **never auto-rearm** on `JOYDEVICEADDED`.
5. **Clean Resting Center:**
   - Post-movement resting samples (2.5 s) showed exact `0.00000` mean and `0.00000` standard deviation on all 4 stick axes (and `-1.00000` on both triggers), indicating a clean built-in hardware deadzone. A configurable software deadband of `0.08` remains recommended to prevent accidental creep from light thumb contact.

---

## 4. Phase 2 Preservation Check

- `brain_protocol.py`: untouched
- `vexbridge_client.py`: untouched
- `phase2_fault_tests.py`: untouched
- Brain Slot 7 & all existing VEXcode project slots: untouched (no serial port opened during Phase 3A)

---

## 5. Readiness for Phase 3B

Phase 3A diagnostics are complete and verified on physical Stadia hardware. Ready to proceed to **Phase 3B (Stadia Controller Input Mapping, Safety Controls & 40 Hz VEXBridge Bench Integration — still with zero motors connected)** once approved.
