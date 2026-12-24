# Google Stadia Controller — Empirical macOS / `pygame` Mapping

**Verified On:** macOS (Apple Silicon) · Python `3.13.5` · `pygame 2.6.1` (`SDL 2.28.4`)  
**Connection:** USB-C wired (`Google LLC — Stadia Controller rev. A`)  
**Capture Source:** [stadia_wizard_capture.json](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_wizard_capture.json) via [stadia_diagnostic.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_diagnostic.py)

---

## 1. Device Identity & Descriptors

| Property | Observed Value |
|---|---|
| **USB Vendor Name** | `Google LLC` |
| **USB Product Name** | `Stadia Controller rev. A` |
| **USB VID / PID / bcdDevice** | `0x18D1` (`6353`) / `0x9400` (`37888`) / `0x0100` (`256`) |
| **`pygame` Name** | `Google Stadia Controller` |
| **SDL2 GUID** | `030068bad11800000094000000016800` |
| **Power Level** | `wired` |
| **Analog Axes** | `6` (indices `0..5`) |
| **Digital Buttons** | `17` (indices `0..16`) |
| **Hats (POV)** | `0` *(D-pad is exposed as 4 digital buttons `11..14`)* |

---

## 2. Analog Axes (All 6 Verified)

| Axis Index | Physical Control | Pre-HID Initial (SDL2) | True Post-HID Rest | Polarity / Sign Convention | Observed Range | Resting P2P Drift (2.5 s) |
|---:|---|---:|---:|---|---|---:|
| **0** | **Left Stick X** (Horizontal) | `0.00000` | `0.00000` | Right = `+1.0`, Left = `-1.0` | `[-0.016, +1.000]` *(pushed right)* | `0.00000` |
| **1** | **Left Stick Y** (Vertical) | `0.00000` | `0.00000` | **Up = `-1.0`**, Down = `+1.0` *(inverted)* | `[-1.000, +0.134]` *(pushed up)* | `0.00000` |
| **2** | **Right Stick X** (Horizontal) | `0.00000` | `0.00000` | Right = `+1.0`, Left = `-1.0` | `[-0.071, +1.000]` *(pushed right)* | `0.00000` |
| **3** | **Right Stick Y** (Vertical) | `0.00000` | `0.00000` | **Up = `-1.0`**, Down = `+1.0` *(inverted)* | `[-1.000, 0.000]` *(pushed up)* | `0.00000` |
| **4** | **Left Trigger (L2)** | **`0.00000`** *(synthetic!)* | **`-1.00000`** | Released = `-1.0`, Fully Pressed = `+1.0` | `[-1.000, +1.000]` | `0.00000` |
| **5** | **Right Trigger (R2)** | **`0.00000`** *(synthetic!)* | **`-1.00000`** | Released = `-1.0`, Fully Pressed = `+1.0` | `[-1.000, +1.000]` | `0.00000` |

### Critical Axis & Trigger Notes for Phase 3B
1. **Vertical stick inversion:** Pushing **Left Stick Up (`axis 1`)** and **Right Stick Up (`axis 3`)** produces **`-1.0`**. Drive mapping must negate Y axes (`forward = -axis_y`) so pushing forward commands positive drive percentage (`+100`).
2. **SDL2 Pre-HID Trigger Initialization Quirk (Safety-Critical!):** Before the controller transmits its first HID motion report, SDL2 initializes **all** axes to `0.0`, including triggers L2 (`axis 4`) and R2 (`axis 5`). On the very first HID packet, `axis 4` and `axis 5` immediately snap from `0.0` to their real resting value **`-1.0`**.
   - **Implication:** Any trigger mapping `(val + 1.0) / 2.0` would falsely read `50%` before the first HID report unless guarded by a "seen first HID event" / explicit re-arm gate. Using Sticks (`axis 1`, `axis 3` / `axis 2`) for drive avoids this completely, and requiring an explicit fresh Re-Arm button press guarantees no startup motion.
3. **Zero resting drift observed:** After movement and release, all 4 stick axes settled cleanly to `0.00000` with `0.00000` peak-to-peak jitter over 2.5 seconds (consistent with an internal hardware/firmware deadzone in the Stadia Controller rev. A). A software deadband of `0.08` in Phase 3B still provides generous margin against light thumb rest and cross-axis deflection (observed up to `0.071` on Axis 2 and `0.134` on Axis 1 during orthogonal stick pushes).

---

## 3. Digital Buttons (All 17 Verified — `0..16`, Zero Unmapped)

| Button Index | Physical Control | Group | Notes |
|---:|---|---|---|
| **0** | **A** | Face | Bottom face button |
| **1** | **B** | Face | Right face button *(recommended primary E-Stop)* |
| **2** | **X** | Face | Left face button |
| **3** | **Y** | Face | Top face button |
| **4** | **Options** (`...`) | Center / System | Three-dots button, upper-left of Stadia logo |
| **5** | **Stadia** (logo) | Center / System | Center Stadia logo button *(optional secondary E-Stop)* |
| **6** | **Menu** (`≡`) | Center / System | Three-lines button, upper-right of Stadia logo *(recommended Explicit Re-Arm)* |
| **7** | **L3** | Stick Click | Left thumbstick press |
| **8** | **R3** | Stick Click | Right thumbstick press |
| **9** | **L1** | Shoulder | Left bumper |
| **10** | **R1** | Shoulder | Right bumper |
| **11** | **D-Pad Up** | D-Pad | Exposed as button (`hats = 0`) |
| **12** | **D-Pad Down** | D-Pad | Exposed as button (`hats = 0`) |
| **13** | **D-Pad Left** | D-Pad | Exposed as button (`hats = 0`) |
| **14** | **D-Pad Right** | D-Pad | Exposed as button (`hats = 0`) |
| **15** | **Capture** | Center / System | Camera/square button, lower-right of Stadia logo |
| **16** | **Google Assistant** | Center / System | Dots icon button, lower-left of Stadia logo |

*Note how this differs from typical Xbox mappings on macOS (for example, L1/R1 are buttons `9`/`10`, L3/R3 are `7`/`8`, Options/Stadia/Menu are `4`/`5`/`6`, and D-Pad is buttons `11..14` with `hats=0`). Empirical discovery prevented multiple wrong-button bugs.*

---

## 4. Phase 3B Implemented Control Layout (`stadia_input_mapper.py`)

```json
{
  "guid": "030068bad11800000094000000016800",
  "name": "Google Stadia Controller",
  "drive_mode": "split_arcade",
  "forward_axis": 1,
  "forward_invert": true,
  "turn_axis": 2,
  "turn_invert": false,
  "deadband": 0.08,
  "rearm_center_threshold": 0.08,
  "trigger_rest_threshold": -0.80,
  "estop_primary_button": 1,
  "estop_backup_button": 5,
  "rearm_button": 6
}
```

- **Split-Arcade Drive:** Left Stick Y (`axis 1`, inverted so Up = `+1.0`) for forward/reverse + Right Stick X (`axis 2`, Right = `+1.0`) for turning, mixed via `left = clamp(fwd + turn, -1, 1)` and `right = clamp(fwd - turn, -1, 1)` into integer percentages `[-100, 100]`.
- **E-Stop (`B` = button 1 primary, `Stadia` = button 5 backup, plus host keyboard `Space`/`s`/`e`/`Esc`):** Immediately reachable without looking; overrides all drive/re-arm inputs.
- **Explicit Re-Arm (`Menu ≡` = button 6):** Recessed center button; requires all 4 stick axes within `<= 0.08` of center plus a fresh rising-edge button press.
- **Triggers (`L2` = axis 4, `R2` = axis 5):** Unmapped from drive in Phase 3B; guarded by `TriggerInitGuard` against SDL2's pre-HID `0.0` reading.
