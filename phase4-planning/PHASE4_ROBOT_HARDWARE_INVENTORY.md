# VEXBridge Phase 4 — Original Robot Hardware & Software Inventory

**Document ID:** `VEXBRIDGE-P4-HW-INV-001`  
**Analysis Type:** Strictly Read-Only Reverse Engineering & Hardware/Software Inventory  
**Analyzed Source:** Supplied Original Robot `main.py` (`Author: anseldong`, `Created: 9/20/2026`, `222` lines, IQ2 MicroPython)  
**Comparison Baselines:** VEXBridge `v0.3.1` (frozen) & Phase 4 `Rev 2.1` Planning Package  
**Authorization State:** **READ-ONLY RESEARCH ONLY — NO SOURCE FILES MODIFIED, NO HARDWARE ACCESSED, NO IMPLEMENTATION AUTHORIZED**  
**Date:** 2026-12-24  

---

## Epistemic Provenance Legend

Every statement in this inventory is strictly separated by evidence class:
- **`[OBSERVED IN CODE]`** — Directly observed verbatim in the supplied `main.py` (with exact line numbers `L1`–`L222`).
- **`[DOC]`** — Confirmed from official VEX IQ Gen 2 Python SDK (`IQ2_1_0_0_21/vexiq2/stubs/vex.py`).
- **`[EVIDENCE]`** — Directly observed in VEXBridge Phases 1–3F hardware tests or frozen `v0.3.1` baseline.
- **`[UNKNOWN — MUST PHYSICALLY INSPECT]`** — Cannot be inferred from software alone; requires physical bench inspection or independent hardware verification before any motor integration.

---

## 1. Executive Hardware Summary

Contrary to the generic bare-drivebase template assumed in `PHASE4A Rev 2.1` §6.1, the supplied `main.py` controls a **6-motor multi-mechanism VEX IQ Gen 2 robot** comprising four distinct mechanical subsystems (`main.py:L19–L32`) **`[OBSERVED IN CODE]`**:

1. **Differential Drivetrain (2 Smart Motors):** `PORT8` (left) and `PORT5` (right).
2. **Dual-Motor Catapult (2 Smart Motors in a `MotorGroup`):** `PORT1` (left) and `PORT6` (right) — **STORED MECHANICAL ENERGY / PINCH HAZARD**.
3. **Conveyor Belt (1 Smart Motor):** `PORT9` — **ENTANGLEMENT / PINCH HAZARD**.
4. **L4 Lift (1 Smart Motor):** `PORT10` — **GRAVITY DROP / PINCH HAZARD** (uses `BrakeType.HOLD` and manual upper/lower degree bounds).

> [!CAUTION]
> **CRITICAL PORT COLLISION DISCOVERED:**  
> `PHASE4A Rev 2.1` §6.1 used `Ports.PORT1` and `Ports.PORT6` as its placeholder drivetrain example (`left: PORT1, right: PORT6`). On this actual robot (`main.py:L27–L29`), **`PORT1` and `PORT6` are the dual-motor CATAPULT (`left_catapult`, `right_catapult`)!** Accidentally deploying placeholder drivetrain ports onto this chassis would energize and fire/wind the catapult instead of driving the wheels.

---

## 2. Complete VEX IQ Gen 2 Smart Port Allocation Map (`PORT1`–`PORT12`)

| Smart Port | Code Identifier | Constructor (`main.py`) | Software `reversed` Flag | Subsystem | Stopping Mode Used in Code | Velocity / Torque Config in Code | Mechanical / Safety Hazard Class | Physical Status |
|---|---|---|---|---|---|---|---|---|
| **`PORT1`** | `left_catapult` | `Motor(Ports.PORT1, False)` (`L27`, in `catapult` `MotorGroup` `L29`) | `False` | **Catapult (Left)** | `HOLD` (`L96`) | `100%` (`L100, L104`), default `100%` torque | **CRITICAL — Stored energy / rebound / pinch** | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT2`** | *(none)* | Not instantiated | — | Unreferenced | — | — | Possible undocumented sensor/motor | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT3`** | *(none)* | Not instantiated | — | Unreferenced | — | — | Possible undocumented sensor/motor | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT4`** | *(none)* | Not instantiated | — | Unreferenced | — | — | Possible undocumented sensor/motor | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT5`** | `right_motor` | `Motor(Ports.PORT5, False)` (`L21`) | `False` | **Drivetrain (Right)** | `BRAKE` (`L49`, never called via `.stop()`) | `axisA - axisC` (`±200%` unclamped, `L58`), default `100%` torque | **HIGH — Chassis locomotion** | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT6`** | `right_catapult` | `Motor(Ports.PORT6, True)` (`L28`, in `catapult` `MotorGroup` `L29`) | `True` | **Catapult (Right)** | `HOLD` (`L96`) | `100%` (`L100, L104`), default `100%` torque | **CRITICAL — Stored energy / rebound / pinch** | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT7`** | *(none)* | Not instantiated | — | Unreferenced | — | — | Possible undocumented sensor/motor | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT8`** | `left_motor` | `Motor(Ports.PORT8, True)` (`L20`) | `True` | **Drivetrain (Left)** | `BRAKE` (`L48`, never called via `.stop()`) | `axisA + axisC` (`±200%` unclamped, `L57`), default `100%` torque | **HIGH — Chassis locomotion** | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT9`** | `conveyor_belt` | `Motor(Ports.PORT9, True)` (`L24`) | `True` | **Conveyor Belt** | Default `COAST` (`vex.py:1935` `[DOC]`; `.stop()` at `L78`) | `100%` (`L70`), default `100%` torque | **MEDIUM — Entanglement / pinch / projectile feed** | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT10`** | `l4_lift_motor` | `Motor(Ports.PORT10, False)` (`L32`) | `False` | **L4 Lift** | `HOLD` (`L129`), `timeout=1 s` (`L131`) | `100%` (`L130`), `spin_to_position()` (`L138, L141`), default `100%` torque | **HIGH — Gravity drop if unpowered / pinch / CoG shift** | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT11`** | *(none)* | Not instantiated | — | Unreferenced | — | — | Possible undocumented sensor/motor | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |
| **`PORT12`** | *(none)* | Not instantiated | — | Unreferenced | — | — | Possible undocumented sensor/motor | `[UNKNOWN — MUST PHYSICALLY INSPECT]` |

### Non-Port Peripherals & Sensors Observed in `main.py`

| Peripheral / Sensor | Code Reference | Usage Observed in `main.py` | Provenance |
|---|---|---|---|
| **VEX IQ Gen 2 Brain** | `brain=Brain()` (`L14`) | `brain.screen` (`L170–L200`) and `brain.buttonCheck.pressed(lift_calibrate)` (`L222`). No `brain.battery`, `brain.timer`, or `brain.play_sound` calls. | `[OBSERVED IN CODE]` |
| **VEX IQ Wireless Controller** | `controller = Controller()` (`L17`) | `axisA` (`L53`), `axisC` (`L54`), `buttonRDown.pressing()` (`L73`), `buttonRUp.pressed()` (`L214`), `buttonLUp.pressed()` (`L216`), `buttonLDown.pressed()` (`L217`), `buttonFUp.pressed()` (`L219`). | `[OBSERVED IN CODE]` |
| **External Smart Sensors** | *(None instantiated)* | **Zero** external sensors (Gyro/Inertial, Distance, Optical, Bumper, Touch LED) are instantiated in `main.py`. Only internal motor encoders are read: `left_catapult.velocity()` (`L103`) and `l4_lift_motor.position(DEGREES)` (`L158, L162`). | `[OBSERVED IN CODE]` |

---

## 3. Reconstructed Software Architecture of Original `main.py`

### 3.1 Concurrency, Threads & Event-Handler Topology

At module top-level (`L205–L222`), `main.py` unconditionally spawns **4 infinite background `Thread`s** and registers **5 asynchronous `Event` callbacks** sharing **7 unprotected global variables** (`L35–L44`) **`[OBSERVED IN CODE]`**:

```mermaid
flowchart TD
    subgraph TOP["Module Top-Level Init (main.py:L14-L44, L205-L222) — Immediate Execution, No Disarm"]
        INIT["Brain(), Controller(), 6 Motors, 1 MotorGroup,<br/>7 Global State Vars"]
    end

    subgraph THREADS["4 Background Infinite Threads (L205-L208)"]
        T1["drive_thread -> drive() (L47-L66)<br/>50 Hz (wait 20 ms) · reads axisA/axisC<br/>writes PORT8 & PORT5 every tick"]
        T2["conveyor_thread -> conveyor_belt_control() (L69-L80)<br/>50 Hz (wait 20 ms) · reads buttonRDown & conveyor_on<br/>writes PORT9 every tick"]
        T3["lift_thread -> l4_lift() (L127-L143)<br/>BUG: wait(20 ms) ONLY in 'need calibration'!<br/>Zero-yield tight loop once 'up' or 'down' -> PORT10"]
        T4["screen_thread -> screen_refresh() (L168-L202)<br/>50 Hz (wait 20 ms) · full clear_screen() + 5 rows LCD"]
    end

    subgraph EVENTS["5 Asynchronous Button Callbacks (L214-L222)"]
        E1["controller.buttonRUp -> turn_on_conveyor() (L82-L84)<br/>toggles global conveyor_on"]
        E2["controller.buttonLUp -> load_catapult() (L87-L108)<br/>blocking 3 s wait + unyielding velocity spin-wait -> PORT1, PORT6"]
        E3["controller.buttonLDown -> fire_catapult() (L110-L123)<br/>print() to stdout + blocking 2 s wait + chains load_catapult()"]
        E4["controller.buttonFUp -> lift_toggle() (L145-L151)<br/>toggles lift_state 'up' <-> 'down'"]
        E5["brain.buttonCheck -> lift_calibrate() (L153-L165)<br/>print() to stdout + captures PORT10 bounds (IQ2 Phase 2 crash risk!)"]
    end

    INIT --> T1 & T2 & T3 & T4 & E1 & E2 & E3 & E4 & E5
```

### 3.2 Movement-Control Functions Inventory

| Function (`main.py`) | Controlled Motor(s) | Exact Algorithm Observed (`[OBSERVED IN CODE]`) | Timing / Blocking Characteristics |
|---|---|---|---|
| `drive()` (`L47–L66`) | `left_motor` (`PORT8`), `right_motor` (`PORT5`) | Sets `BRAKE` once (`L48–L49`); `dead_band = 5` (`L50`). Reads `axisA` & `axisC` (`[-100, +100]` `[DOC]`). If `abs(a) + abs(c) > 5`: `left = a + c`, `right = a - c` (`PERCENT`, **unclamped up to `±200%`**); else sets `0%`. Always calls `spin(FORWARD)` on both motors (`L63–L64`) — **never calls `.stop()`**. | `50 Hz` (`wait(20, MSEC)` at `L66`). |
| `conveyor_belt_control()` (`L69–L80`) & `turn_on_conveyor()` (`L82–L84`) | `conveyor_belt` (`PORT9`) | Sets `100%` velocity once (`L70`). Priority: if `buttonRDown.pressing()` → `spin(REVERSE)`; elif `conveyor_on` (latched toggle on `buttonRUp`) → `spin(FORWARD)`; else `stop()` (default `COAST` `[DOC]`). | `50 Hz` (`wait(20, MSEC)` at `L80`). |
| `load_catapult()` (`L87–L108`) | `catapult` (`PORT1`, `PORT6`) | Re-entrancy guard `if catapult_is_loading or catapult_state == "loaded": return`. Sets `HOLD`, calls `spin(REVERSE)` **before** `set_velocity(100, PERCENT)` (`L97` uses default `50 RPM` briefly until `L100` `[DOC]`). Waits `3000 ms`, then loops `while left_catapult.velocity() > 10: catapult.set_velocity(100, PERCENT)` (**no `wait()`, no timeout!**), then `catapult.stop()` (holding via `HOLD`), sets `"loaded"`. | **Blocking >= 3.0 s** + unbounded zero-yield spin loop (`L103–L104`). |
| `fire_catapult(first_init=False)` (`L110–L123`) | `catapult` (`PORT1`, `PORT6`) | Guard: returns if loading, not `"loaded"`, or `first_init` is `True`. Writes `"firing"` to `sys.stdout` via `print()` (`L117`), calls `catapult.spin(REVERSE)`, waits `2000 ms`, then synchronously calls `load_catapult()` (total `>= 5.0 s` continuous blocking!). | **Blocking >= 5.0 s** + `stdout` write (`L117`). |
| `l4_lift()` (`L127–L143`), `lift_toggle()` (`L145–L151`), `lift_calibrate()` (`L153–L165`) | `l4_lift_motor` (`PORT10`) | Sets `HOLD`, `100%` velocity, `1 s` timeout (`L129–L131`). Starts in `"need calibration"`; two presses of `brain.buttonCheck` capture `upper` then `lower` `position(DEGREES)` (`print()` to `stdout` at `L160, L164`) and set `lift_state = "down"`. Once calibrated, loop repeatedly calls blocking `spin_to_position(..., DEGREES)` + `stop()` **without any `wait()`!** | **Zero-yield tight infinite loop** once calibrated (`L137–L142`)! |
| `screen_refresh()` (`L168–L202`) | `brain.screen` | Every `20 ms` (`50 Hz`), calls `set_font(MONO12)`, `clear_screen()`, `set_cursor(1, 1)`, and prints 2–5 lines of lift calibration status. | `50 Hz` full-screen LCD redraw (`~6.3 ms`/print measured on IQ2 `[EVIDENCE]`). |

### 3.3 Initialization, Shutdown, Error Handling & Existing Safety Mechanisms

- **Initialization (`L14–L44, L205–L222`):** Immediately instantiates all 6 motors, `Controller()`, and 4 background threads on script start. **No startup disarm state (`SAFE_STOP`), no hardware `installed()` check, no battery voltage check, no torque caps (`100%` default).** Note: `# fire_catapult(True)` at `L211` is commented out (and its `or first_init` guard at `L113` would cause an early return even if uncommented `[OBSERVED IN CODE]`).
- **Shutdown:** **NONE.** No `try/except/finally` block, no signal/exit handler, no motor `.stop()` on exception, no shutdown sequence; program runs indefinitely until VEXos terminates it (e.g., Brain hardware `X` button `[DOC]`).
- **Existing Safety / Guard Mechanisms Observed (Minimal):**
  1. `dead_band = 5` on Manhattan sum `abs(axisA) + abs(axisC)` (`L50, L56`).
  2. `catapult_is_loading` / `catapult_state` boolean/string guard against re-triggering load/fire (`L90, L113`) — unsynchronized across threads.
  3. `l4_lift_motor.set_timeout(1, SECONDS)` (`L131`) preventing `spin_to_position()` from stalling forever on a jammed lift (`vex.py:2012` `[DOC]`).
  4. Manual 2-step calibration gate (`lift_state = "need calibration"` at `L40`) preventing lift actuation until upper and lower bounds are recorded (`L156–L165`).
- **Missing Safety Mechanisms (Relative to VEXBridge Safety Model):** Zero watchdog, zero E-stop, zero USB/controller disconnect handling, zero motor `installed()` check, zero battery/thermal monitoring, zero torque/speed caps, zero slew limiting, zero exception handling.

### 3.4 Pre-Existing Defects & Runtime Hazards Observed in `main.py`

1. **Zero-Yield Tight Loop in `l4_lift()` (`L133–L143`):** `wait(20, MSEC)` is inside `if lift_state == "need calibration":` (`L134–L135`). Once calibrated (`"up"` or `"down"`), `spin_to_position()` returns immediately when already at target and `l4_lift()` spins `stop()`/`spin_to_position()` continuously with **zero `wait()`**, starving other IQ2 MicroPython `Thread`s.
2. **Unbounded Zero-Yield Spin-Wait & Signed-Velocity Ambiguity in `load_catapult()` (`L103–L104`):** `while left_catapult.velocity() > 10:` has no `wait()` and no timeout. Moreover, `catapult.spin(REVERSE)` (`L97`) is spinning in `REVERSE`; `Motor.velocity()` defaults to `RPM` (`vex.py:2212` `[DOC]`) and may return negative RPM in `REVERSE` (`[HYPOTHESIS]`), causing the loop to exit immediately after `3000 ms` regardless of actual stall!
3. **`drive()` Calls `spin(FORWARD)` at `0%` Instead of `stop(BRAKE)` (`L60–L64`):** `set_stopping(BRAKE)` (`L48–L49`) is never triggered because `.stop()` is never called in `drive()`.
4. **Unclamped Arcade Mixing (`L57–L58`):** `axisA ± axisC` ranges from `-200%` to `+200%`, distorting steering ratios whenever `|axisA| + |axisC| > 100`.
5. **Unverified `brain.buttonCheck` on `IQ2_1_0_0_21` (`L222`):** Phase 2 testing on this project's IQ2 Brain (`VEXOS_IQ2_1_0_9_0`, `IQ2_1_0_0_21`) observed `hasattr(brain, "buttonCheck") == False`, which crashed the watchdog thread (`PHASE2_RESULTS.md:L101` `[EVIDENCE]`). Whether `main.py:L222` runs cleanly on this Brain or was written for a different VM/untested path is `[UNKNOWN — MUST PHYSICALLY INSPECT]`.
6. **`50 Hz` Full-Screen LCD Redraw (`L168–L202`):** Calling `clear_screen()` + 5 `print()` calls every `20 ms` consumes heavy CPU time (`~6.3 ms` per print observed in Phase 2 `[EVIDENCE]`).
7. **`print()` Writing Directly to USB CDC `stdout` (`L117, L160, L164`):** Writes human-readable text onto the exact USB CDC stream VEXBridge uses for framing.

---

## 4. Explicit Unknowns Requiring Physical Inspection or Independent Verification (Task 6)

Software inspection of `main.py` **CANNOT** establish physical hardware truth. Every item below MUST be physically inspected or independently verified before Phase 4 implementation or testing:

| Unknown ID | Item | Why Code Alone Is Insufficient | Required Physical Inspection / Verification |
|---|---|---|---|
| **`PHY-01`** | **Physical Smart Port Wiring vs. `main.py`** | Cables may have been re-plugged since `9/20/2026`, or `main.py` may reflect an earlier/later build revision. | Trace every physical Smart Cable end-to-end from Brain `PORT1..PORT12` to its physical motor/sensor with Brain powered OFF; verify `PORT8` = Left Drive, `PORT5` = Right Drive, `PORT1/6` = Catapult, `PORT9` = Conveyor, `PORT10` = L4 Lift. |
| **`PHY-02`** | **Unused Ports (`PORT2, 3, 4, 7, 11, 12`)** | Unreferenced ports in `main.py` could still have sensors or motors physically plugged in. | Visually confirm whether `PORT2, 3, 4, 7, 11, 12` are physically empty or populated. |
| **`PHY-03`** | **Physical Mounting Orientation & Shaft Handedness** | `Motor(PORT8, True)` / `Motor(PORT5, False)` (`L20–L21`) suggests mirrored mounting, but motor housing orientation and gear stages determine true wheel rotation direction. | Inspect chassis mounting visually; confirm actual forward/reverse/left/right wheel motion on elevation blocks (`T4D-022`). |
| **`PHY-04`** | **Drivetrain Gear Ratio & Gear-Stage Parity** | `main.py` constructs `Motor(port, reversed)` with no gear ratio argument (`L20–L21`). An external gear train (e.g., `1:1`, `2:1`, `1:2`, odd vs. even gear stages) changes both wheel speed (`0.40` vs `0.80 m/s`) and direction parity. | Count gear teeth and gear mesh stages between `PORT8`/`PORT5` motor shafts and drive wheels; verify wheel-to-motor ratio. |
| **`PHY-05`** | **Wheel Configuration, Diameter & Traction** | `main.py` contains zero wheel geometry constants (`200 mm` omni vs. traction vs. balloon tires, 2WD vs. 4WD chained/geared wheels). | Measure wheel diameter/circumference (`mm`), count driven vs. passive/omni wheels, and record wheelbase width. |
| **`PHY-06`** | **Chassis Mass, Center of Gravity & Tip-Over Risk** | A 6-motor robot with an L4 lift and catapult has a much higher/asymmetric CoG than a flat drivebase, altering `BRAKE` pitch/tip-over stability. | Inspect physical balance point with lift lowered and catapult unloaded; evaluate tip-over sensitivity at low speed (`T4D-028`, `T4D-031`). |
| **`PHY-07`** | **Catapult Stored-Energy Mechanism (`PORT1`, `PORT6`)** | Code uses `HOLD` (`L96`) and stall-velocity loading (`L101–L104`), strongly suggesting rubber bands/elastics or a ratchet/slip-gear — exact mechanism is unknown. | Physically inspect catapult for rubber bands/springs/slip-gears; establish a mandatory **mechanical safing procedure** (unloading/removing elastics before VEXBridge drivetrain testing). |
| **`PHY-08`** | **L4 Lift Mechanical Behavior Under Unpowered `COAST` (`PORT10`)** | Code holds the lift with `BrakeType.HOLD` (`L129`). When VEXBridge runs without holding `PORT10`, a raised lift may fall under gravity or interfere with drivetrain motion. | Confirm lift rests stably at its mechanical lower hard stop when Brain is OFF (zero pinch/interference with wheels or tether). |
| **`PHY-09`** | **Smart Motor & Brain Firmware Versions (All 6 Motors)** | `main.py` does not record firmware versions; all 6 motors (especially `PORT8`, `PORT5`) must match `VEXOS_IQ2_1_0_9_0` (`C-11`). | Run VEXos Utility "Update All Components" check prior to Stage 2. |
| **`PHY-10`** | **Existing Brain Slot Occupancy & Preservation of `main.py`** | `PHASE1_RESULTS.md` noted pre-existing user slots (`1, 2, 4, 5, 6, 8`) alongside Slot 7 (`brain_protocol.py`); unknown which slot currently holds `main.py`. | Inspect Brain slot menu visually; record which slot holds `main.py` and select an **empty dedicated test slot** so BOTH `main.py` AND Slot 7 remain untouched. |
| **`PHY-11`** | **VEX IQ Wireless Controller Pairing & Power State** | `main.py` uses wireless `Controller()` (`L17`). Unknown if the VEX IQ Controller is currently paired/powered during bench work. | Confirm VEX IQ Wireless Controller is powered **OFF** during all VEXBridge tests (so no accidental dual-control or confusion exists). |
| **`PHY-12`** | **Actual Runtime Behavior of `brain.buttonCheck` (`L222`)** | `main.py:L222` calls `brain.buttonCheck.pressed(...)`, whereas `PHASE2_RESULTS.md:L101` observed `hasattr(brain, "buttonCheck") == False` on `IQ2_1_0_0_21`. | Verify non-destructively during Stage 1 read-only diagnostic (`T4D-012`); keep `buttonCheck` prohibited in Phase 4 MVP regardless. |

---

*End of Original Robot Hardware & Software Inventory (`VEXBRIDGE-P4-HW-INV-001`). Read-only analysis only; zero source files modified and zero hardware accessed.*
