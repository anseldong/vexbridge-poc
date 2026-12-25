# VEXBridge Phase 4 — Reference-Based Drivetrain Design (`PORT8` / `PORT5`)

**Document ID:** `VEXBRIDGE-P4-REF-DRV-001`  
**Status:** Design Specification Only (Planning Only — Not Authorized for Implementation or Physical Testing)  
**Hardware Reference:** Original Robot `main.py` (`L20–L21`, `L47–L66`) & `PHASE4_ROBOT_HARDWARE_INVENTORY.md`  
**Host Input Reference:** Frozen `release/vexbridge-0.3.1/stadia_input_mapper.py` (`L64–L141`)  
**Date:** 2026-12-24  

---

## 1. Actual Drivetrain Hardware Configuration (`PORT8` & `PORT5`)

Inspection of the reference robot program (`main.py:L19–L32`) established that the physical robot uses a **2-motor differential drivetrain**, NOT the `PORT1`/`PORT6` placeholder ports previously used as an example in `PHASE4A Rev 2.1` §6.1:

| Channel | Smart Port | Reference Code (`main.py`) | Reference `reversed` Flag | Physical Verification Status |
|---|---|---|---|---|
| **Left Drive** | **`Ports.PORT8`** | `left_motor = Motor(Ports.PORT8, True)` (`L20`) | `True` | **`[PHYSICAL UNVERIFIED]`** — Must trace cable & verify wheel rotation on blocks |
| **Right Drive** | **`Ports.PORT5`** | `right_motor = Motor(Ports.PORT5, False)` (`L21`) | `False` | **`[PHYSICAL UNVERIFIED]`** — Must trace cable & verify wheel rotation on blocks |

> [!CAUTION]
> **DO NOT USE `PORT1` OR `PORT6` FOR DRIVETRAIN:** On this robot (`main.py:L27–L29`), `PORT1` (`left_catapult`) and `PORT6` (`right_catapult`) are the **dual-motor catapult**. `PORT9` is the **conveyor belt** and `PORT10` is the **L4 lift**. Any Stage A drivetrain configuration MUST reference ONLY `PORT8` and `PORT5`.

### What Code Configuration Does NOT Prove (`[PHYSICAL UNVERIFIED]`)
`Motor(Ports.PORT8, True)` and `Motor(Ports.PORT5, False)` in `main.py` are **software clues**, not physical proof. Before any floor driving:
1. Cables may have been moved since `9/20/2026` → requires end-to-end physical trace.
2. External gear-stage parity (odd vs. even gear meshes) and physical motor-housing orientation determine actual forward wheel rotation → requires elevated-block polarity test.
3. Gear ratio (e.g., `1:1` vs `2:1` speed vs `1:2` torque) and wheel circumference (`mm`) are absent from `main.py` → must be physically measured to estimate real robot speed and stopping distance.

---

## 2. Analysis & Classification of Original `main.py` Arcade-Drive Behavior

In the reference program (`main.py:L47–L66`):
```text
# Reference behavior observed in main.py:L47-L66 (NOT copied into execution):
#   left_motor.set_stopping(BRAKE); right_motor.set_stopping(BRAKE)
#   dead_band = 5
#   while True:
#       axis_a_pos = controller.axisA.position()   # [-100, +100] Left stick Y
#       axis_c_pos = controller.axisC.position()   # [-100, +100] Right stick X
#       if abs(axis_a_pos) + abs(axis_c_pos) > dead_band:
#           left_motor.set_velocity(axis_a_pos + axis_c_pos, PERCENT)
#           right_motor.set_velocity(axis_a_pos - axis_c_pos, PERCENT)
#       else:
#           left_motor.set_velocity(0, PERCENT)
#           right_motor.set_velocity(0, PERCENT)
#       left_motor.spin(FORWARD)
#       right_motor.spin(FORWARD)
#       wait(20, MSEC)
```

### Behavior Classification Table (Preserve / Adapt / Defer / Exclude)

| Reference `main.py` Behavior | Line Ref | Classification | Decision & Technical Reason |
|---|---|---|---|
| **2-motor direct `Motor` control (`PORT8` left, `PORT5` right)** | `L20–L21` | **Preserve Conceptually** | Directly matches `DrivetrainInterface` without VEX `DriveTrain` limitations (`vex.py:4757–5050` `[VEX DOCS]`). |
| **Split-arcade axis roles & mixing sign (`L = fwd + turn`, `R = fwd - turn`)** | `L53–L58` | **Preserve Conceptually** | Matches `stadia_input_mapper.py:L114–L124` (`left = clamp(fwd + turn)`, `right = clamp(fwd - turn)`) **identically in sign convention** `[VEXBRIDGE TESTED]`! |
| **Reference polarity (`PORT8 reversed=True`, `PORT5 reversed=False`)** | `L20–L21` | **Adapt (Treat as Candidate Default Pending Physical Check)** | Use as the candidate config in `DrivetrainInterface`, but lock ONLY after elevated-block verification (`+fwd` spins both wheels forward, `+turn` turns clockwise/right). |
| **Intended `BrakeType.BRAKE` drivetrain stopping mode** | `L48–L49` | **Preserve & Fix Execution** | Reference intended `BRAKE` on neutral, but never called `.stop()`! New design actually invokes `stop(BrakeType.BRAKE)` on zero commands, `READY`, E-stop, and watchdog. |
| **Unclamped `axisA ± axisC` (`±200%`) velocity math** | `L57–L58` | **Adapt (Fix via Host Clamping + Brain Proportional Scaling)** | Host `mix_arcade_drive()` clamps to `[-100, +100]` `[VEXBRIDGE TESTED]`; Brain applies proportional scaling (`scale_speed_pct`) so low-speed caps preserve turning curvature `[ENGINEERING PROPOSAL]`. |
| **Manhattan deadband `abs(a) + abs(c) > 5`** | `L50, L56` | **Exclude (Use Host Per-Axis Deadband `0.08`)** | `stadia_input_mapper.py:L90–L108` already provides per-axis `0.08` deadband with smooth linear rescaling `[0.08, 1.0] -> [0.0, 1.0]` verified against Stadia rev. A hardware `[VEXBRIDGE TESTED]`. |
| **Calling `set_velocity(0, PERCENT)` + `spin(FORWARD)` at neutral** | `L60–L64` | **Exclude (Replace With Per-Side `stop(BRAKE)`)** | Calling `spin(..., 0, PERCENT)` leaves active velocity PID energized and bypasses `BrakeType.BRAKE` `[VEX DOCS]`. Any side with `out_side == 0` MUST call `stop(BrakeType.BRAKE)` `[ENGINEERING PROPOSAL]`. |
| **Two-step `set_velocity()` then `spin(FORWARD)`** | `L57–L64` | **Adapt (Single Atomic `spin(dir, abs_pct, VelocityUnits.PERCENT)`)** | Single call passing explicit `DirectionType.FORWARD`/`REVERSE`, `abs(pct) > 0`, and explicit `VelocityUnits.PERCENT` avoids VEX IQ2's default `VelocityUnits.RPM` pitfall (`vex.py:2043` `[VEX DOCS]`). |
| **Dedicated `50 Hz` `Thread(drive)` reading VEX `Controller()`** | `L17, L47–L66, L205` | **Exclude** | Replaced entirely by single-threaded Brain `main()` driven by validated USB CDC commands from macOS Stadia host. |
| **No torque cap, no slew limit, no `installed()`, no startup disarm, no watchdog** | — | **Adapt (Add Proportionate Safety Layer)** | Required by VEXBridge safety architecture for safe bring-up and unattended-failure containment. |

---

## 3. End-to-End Input Mapping & Sign Convention Alignment

| Operator Action on Stadia Controller | `stadia_input_mapper.py` (`[VEXBRIDGE TESTED]`) | Wire Frame (`D <L> <R> <seq>`) | Brain Scaled Output (`cap=30%`) | `DrivetrainInterface` Action (`PORT8` Left / `PORT5` Right) | Expected Physical Robot Motion (`[PHYSICAL UNVERIFIED]`) |
|---|---|---|---|---|---|
| **Left Stick Up (Full)** | `axis 1 = -1.0` → `fwd = +1.0`, `turn = 0.0` | `D 100 100 <seq>` | `(+30, +30)` | `L: spin(FWD, 30, PERCENT)`<br>`R: spin(FWD, 30, PERCENT)` | Straight forward |
| **Left Stick Down (Full)** | `axis 1 = +1.0` → `fwd = -1.0`, `turn = 0.0` | `D -100 -100 <seq>` | `(-30, -30)` | `L: spin(REV, 30, PERCENT)`<br>`R: spin(REV, 30, PERCENT)` | Straight reverse |
| **Right Stick Right (Full)** | `axis 2 = +1.0` → `fwd = 0.0`, `turn = +1.0` | `D 100 -100 <seq>` | `(+30, -30)` | `L: spin(FWD, 30, PERCENT)`<br>`R: spin(REV, 30, PERCENT)` | Point turn clockwise (right) |
| **Right Stick Left (Full)** | `axis 2 = -1.0` → `fwd = 0.0`, `turn = -1.0` | `D -100 100 <seq>` | `(-30, +30)` | `L: spin(REV, 30, PERCENT)`<br>`R: spin(FWD, 30, PERCENT)` | Point turn counter-clockwise (left) |
| **Forward + Slight Right Arc** | `fwd = +0.70`, `turn = +0.30` | `D 100 40 <seq>` | **`(+30, +12)`** *(2.5:1 preserved!)* | `L: spin(FWD, 30, PERCENT)`<br>`R: spin(FWD, 12, PERCENT)` | Smooth right-curving arc |
| **Single-Wheel Pivot Right** | `fwd = +0.50`, `turn = +0.50` | `D 100 0 <seq>` | **`(+30, 0)`** | `L: spin(FWD, 30, PERCENT)`<br>**`R: stop(BRAKE)`** | Pivot around braked right wheel |
| **Sticks Released (Neutral)** | `|axes| <= 0.08` → `fwd = 0.0`, `turn = 0.0` | `D 0 0 <seq>` | **`(0, 0)`** | **`stop_all(BRAKE)`** *(0-tick slew bypass)* | Immediate controlled stop |

---

## 4. Direction, Speed Scaling, Torque Limiting & Slew Considerations

1. **Symmetric Proportional Speed Scaling (`[ENGINEERING PROPOSAL]`):**
   - Never hard-clamp left and right independently (hard clamping `(+100, +40)` to `30%` yields `(+30, +30)`, turning a right curve into a straight collision!).
   - Integer formula (zero floating-point allocation on IQ2 MicroPython):
     ```text
     scale_speed_pct(pct, cap):
       if pct == 0 or cap <= 0: return 0
       mag = min(cap, (abs(pct) * cap + 50) // 100)
       return +mag if pct > 0 else -mag
     ```
   - **Echo Convention (`OK D`):** `OK D <seq> ACTIVE <scaled_l> <scaled_r> <proc_us> <brain_ms>` echoes the Brain-applied scaled target percentages so the host HUD and telemetry logs reflect actual applied speed (and equals raw `(L, R)` when `max_speed_pct == 100`). *(Open decision `OD-01` in `ARCHITECTURE_DECISION_RECORD.md` if human prefers raw echo instead.)*
2. **Staged Speed & Torque Caps (`[ENGINEERING PROPOSAL]`):**
   - Bring-up / low-speed floor testing: `max_speed_pct = 30`, `max_torque_pct = 40`.
   - Full-envelope floor testing (only after low-speed passes): step `max_speed_pct` `50 -> 75 -> 100`, raising `max_torque_pct` only as needed.
   - `set_max_torque(max_torque_pct, PERCENT)` and `set_stopping(BrakeType.BRAKE)` MUST be applied both at Brain boot (`INIT`) **and** on every successful `A <seq>` re-arm, defending against a replugged Smart Motor resetting its internal MSP430 RAM to `100%` torque / `COAST` `[PHYSICAL UNVERIFIED]`.
3. **Lightweight Asymmetric `dt_ms` Slew Limiting (`[ENGINEERING PROPOSAL]`):**
   - Because this chassis carries an L4 lift and catapult (higher Center of Gravity than a flat drivebase `[PHYSICAL UNVERIFIED]`), instantaneous `-100% <-> +100%` step reversals can cause wheel slip or pitch.
   - Use measured wrap-safe tick delta `dt_ms` (clamped `[1, 100] ms`): accelerate away from `0` at `200%/s`, decelerate toward `0` (including braking half of reversals) at `>= 800%/s` (`<= 125 ms` from `100%` to `0%`), and **bypass slew completely (`0` ticks)** on `D 0 0`, E-stop, watchdog, and hardware faults.
4. **Stopping Mode Rules (`[VEX DOCS]` + `[ENGINEERING PROPOSAL]`):**
   - **NEVER use `BrakeType.HOLD` on drivetrain wheels** (active PID hold can buzz, fight manual rescue, and draw stall current).
   - Use **`BrakeType.BRAKE`** for `D 0 0`, per-side zero pivots, `READY`, E-stop, watchdog, and `RX_OVERFLOW`.
   - Use **`BrakeType.COAST`** for boot `INIT`, `MOTOR_FAULT` (single motor unplugged), `RX_FAULT`, and top-level `try/finally` exception cleanup.

---

## 5. Proposed Brain-Side `DrivetrainInterface` Contract (Conceptual Design Only)

*Note: This is an interface contract specification — NO executable Python file or motor import is created during planning.*

```text
Configuration Schema (Candidate — locked ONLY after physical trace & human sign-off):
  DRIVETRAIN_CONFIG:
    left_port         = Ports.PORT8    # Reference main.py:L20 — MUST physically trace!
    left_reversed     = True           # Reference main.py:L20 — MUST verify on blocks!
    right_port        = Ports.PORT5    # Reference main.py:L21 — MUST physically trace!
    right_reversed    = False          # Reference main.py:L21 — MUST verify on blocks!
    max_speed_pct     = 30             # Stage A bring-up ceiling (stepped up only after floor pass)
    max_torque_pct    = 40             # Stage A bring-up torque cap
    slew_accel_pct_s  = 200            # Accel away from 0 (0 disables slew if desired)
    slew_decel_pct_s  = 800            # Fast decel toward 0

DrivetrainInterface Methods (Called EXCLUSIVELY by Brain main() thread):
  1. __init__(config):
       - Validates left_port != right_port and neither port is in FORBIDDEN_AUX_PORTS {1, 6, 9, 10}.
       - Instantiates Motor(left_port, left_reversed) and Motor(right_port, right_reversed).
       - Calls configure_all(stop_mode=BrakeType.COAST).
  2. configure_all(stop_mode=BrakeType.BRAKE):
       - For each drive motor (PORT8, PORT5):
           m.set_max_torque(max_torque_pct, PERCENT)
           m.set_stopping(stop_mode)
           m.stop(stop_mode)
  3. all_installed() -> bool:
       - Returns (left_motor.installed() and right_motor.installed()).
       - Polled every main() tick if Stage 2 timing probe shows 2 * t_inst_us <= 600 us, else 20 Hz.
  4. apply_drive(out_l: int, out_r: int):
       - Per-side independent dispatch:
           If out_l == 0: left_motor.stop(BrakeType.BRAKE)
           Else:          left_motor.spin(FORWARD if out_l > 0 else REVERSE, abs(out_l), VelocityUnits.PERCENT)
           If out_r == 0: right_motor.stop(BrakeType.BRAKE)
           Else:          right_motor.spin(FORWARD if out_r > 0 else REVERSE, abs(out_r), VelocityUnits.PERCENT)
       - Refreshes non-zero spin commands on value change and at >= 10 Hz heartbeat.
  5. stop_all(mode=BrakeType.BRAKE):
       - Loops over [left_motor, right_motor] inside per-motor try/except calling m.stop(mode)
         so an exception on one motor never prevents stopping the other.
```

---

*End of Drivetrain Design (`VEXBRIDGE-P4-REF-DRV-001`). Design and documentation only; zero code written and zero hardware accessed.*
