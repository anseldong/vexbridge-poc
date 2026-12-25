# VEXBridge Phase 4 — Mechanism Integration Plan (Conveyor, L4 Lift, Catapult)

**Document ID:** `VEXBRIDGE-P4-REF-MECH-001`  
**Status:** Stage B/C Planning Only (Excluded From Stage A MVP; Not Authorized for Implementation or Physical Testing)  
**Hardware Reference:** Original Robot `main.py` (`L23–L44`, `L69–L165`, `L206–L222`) & `PHASE4_ROBOT_HARDWARE_INVENTORY.md`  
**Stadia Mapping Reference:** `STADIA_CONTROLLER_MAPPING.md` (`17` verified buttons `0..16`, `6` axes `0..5`)  
**Date:** 2026-12-24  

---

## 1. Stage A Policy: Keep Mechanisms Out of the First Working Version

All three non-drivetrain subsystems (`PORT9` conveyor, `PORT10` L4 lift, `PORT1`/`PORT6` catapult) are **explicitly excluded from Stage A (Drivetrain Foundation)**:
- **Zero software references:** Stage A Brain firmware never imports or constructs `Motor` objects for `PORT1`, `PORT6`, `PORT9`, or `PORT10`, and never instantiates `Controller()` or `brain.buttonCheck`.
- **Mandatory Stage A mechanical safing (Physical Pre-Condition):**
  1. De-tension / unload catapult elastics (`PORT1`, `PORT6`) so zero stored spring energy exists.
  2. Rest L4 lift (`PORT10`) fully down on its mechanical lower stop (confirming no pinch or wheel/tether clearance issue when unpowered).
  3. Confirm conveyor belt (`PORT9`) is clear of loose debris/objects.
  4. Power **OFF** the VEX IQ Wireless Controller.
  5. *(Recommended for bench & low-speed floor bring-up)* Physically unplug Smart Cables from `PORT1, PORT6, PORT9, PORT10` and secure cable ends clear of wheels (`OD-03`).

---

## 2. Behavior Classification of Existing Mechanisms (From Reference `main.py`)

| Subsystem & Ports | Observed `main.py` Behavior (`[OBSERVED IN CODE]`) | Classification | Rationale |
|---|---|---|---|
| **Conveyor Belt** (`PORT9`, `reversed=True`) | `buttonRUp` toggles forward latch (`conveyor_on`); holding `buttonRDown` overrides to `REVERSE` (`100%`); otherwise `stop()` (default `COAST`) (`L24, L69–L84, L214`). | **Preserve Conceptually / Adapt to `main()` (Stage B1)** | Simple, low-energy, stateless-plus-1-boolean behavior. Easy to run inside `main()` with zero extra threads; only needs `SAFE_STOP` interlock (auto-clears `conveyor_on = False` on E-stop/watchdog/disconnect!). |
| **L4 Lift** (`PORT10`, `reversed=False`) | Two-step calibration records `upper` & `lower` encoder degrees (`L153–L165`), then `buttonFUp` toggles between `"up"` and `"down"` using `spin_to_position(..., DEGREES)` (`HOLD`, `100%`, `1 s` timeout, `L127–L151`). | **Adapt Significantly (Stage B2)** | **Preserve:** 2-position upper/lower degree setpoints, `1 s` jam timeout, `HOLD` during armed operation (if needed to hold load). **Fix/Exclude:** Remove zero-yield infinite loop (`L137–L142`), replace blocking `spin_to_position(..., wait=True)` with non-blocking `wait=False` (`vex.py:2089` `[VEX DOCS]`), replace `brain.buttonCheck` (`L222`) & `print()` (`L160, L164`), and define safe behavior on `SAFE_STOP` (`HOLD` vs `BRAKE`/`COAST` — `[PHYSICAL UNVERIFIED]`). |
| **Dual-Motor Catapult** (`PORT1` `False`, `PORT6` `True` `MotorGroup`) | `buttonLUp` runs `load_catapult()` (`HOLD`, `REVERSE` `100%`, `3 s` blind wait + unyielding `while left_catapult.velocity() > 10` stall check → `stop()`, `L87–L108`). `buttonLDown` runs `fire_catapult()` (`print()`, `REVERSE`, `2 s` wait → auto-calls `load_catapult()`, `L110–L123`). | **Adapt Significantly & Gate Strictly (Stage B3)** | **Preserve:** Dual-motor opposing polarity (`PORT1=False, PORT6=True`), explicit `"not ready" -> "loading" -> "loaded" -> "firing"` state sequence. **Fix/Exclude:** Remove `3 s`/`2 s` blocking `wait()` calls (would starve supervisor & watchdog!), remove unyielding no-timeout spin-wait (`L103–L104`), fix signed `velocity()` check (`abs(velocity())` + hard timeout), remove `print()` (`L117`), and add explicit **operator fire-safety interlock** (never auto-fire on boot/reconnect; cancel loading cleanly on E-stop!). |
| **`screen_refresh()` (`50 Hz` LCD)** | Full `clear_screen()` + 5 rows every `20 ms` (`L168–L202`). | **Exclude** | Starves IQ2 CPU (`~6.3 ms`/print `[VEXBRIDGE TESTED]`) and overwrites VEXBridge safety HUD. Replace with compact `5 Hz` 2-row status line in `main()`. |
| **`Controller()` wireless radio & `brain.buttonCheck`** | VEX IQ Controller (`L17, L214–L219`) & `brain.buttonCheck` (`L222`). | **Exclude** | Replaced by Stadia controller through VEXBridge; `buttonCheck` crashed `IQ2_1_0_0_21` in Phase 2 `[VEXBRIDGE TESTED]`. |

---

## 3. Recommended Stage B Inclusion Order & Independence Analysis

Mechanisms should be added **one subsystem at a time**, strictly ordered from **lowest hazard & simplest control** to **highest stored energy & highest complexity** — ONLY after Stage A drivetrain passes all verification gates:

### Step B1 (First): Conveyor Belt (`PORT9`)
- **Why First:** Single motor, no stored elastic energy, no gravity drop, no encoder calibration, uses `COAST`/`BRAKE` stop cleanly.
- **Independence from Drivetrain:** Command state (`OFF` / `FWD` / `REV`) is **event-driven / latched** and does NOT require `30 Hz` continuous streaming — only a change-of-state command when pressed/toggled, while still obeying Brain `SAFE_STOP` (E-stop, watchdog, disconnect, or `PORT9.installed() == False` immediately sets `conveyor_on = False` and calls `conveyor_belt.stop(COAST)`).
- **Proposed Stadia Mapping:**
  - `R1` (`BTN_R1 = 10`, rising edge) → Toggle Conveyor Forward ON/OFF (mirrors VEX `buttonRUp`).
  - `A` (`BTN_A = 0`, hold) or `R2` (`AXIS_R2 = 5 > 0.0`, guarded by `TriggerInitGuard`) → Momentary Conveyor Reverse (mirrors VEX `buttonRDown`). *(Using digital `A` avoids analog trigger complexity; `R2` mirrors right-shoulder ergonomics.)*

### Step B2 (Second): L4 Lift (`PORT10`)
- **Why Second:** Single motor, moderate hazard (pinch + potential gravity drop when unpowered), requires non-blocking position control and calibration replacement.
- **Independence from Drivetrain:** Position target (`"up"` / `"down"`) is discrete/event-driven, independent of continuous drive frames, **EXCEPT** it MUST be gated by Brain armed state (`READY`/`ACTIVE`) and must run **non-blocking** (`spin_to_position(..., wait=False)` `[VEX DOCS]` monitored by `main()` with a `1000 ms` wall-clock timeout) so it never stalls the `10 ms` supervisor or `250 ms` watchdog!
- **Proposed Stadia Mapping:**
  - `D-Pad Up` (`BTN_DPAD_UP = 11`) → Lift Up; `D-Pad Down` (`BTN_DPAD_DOWN = 12`) → Lift Down *(clearer and safer than a single blind toggle; or `Y` `BTN_Y = 3` if operator prefers `buttonFUp` toggle parity)*.
  - Calibration (replacing `brain.buttonCheck`): Explicit host calibration command (`Options` `BTN_OPTIONS = 4` or CLI key while disarmed/calibration mode) OR fixed relative degree travel from known bottom mechanical stop (`[PHYSICAL UNVERIFIED]` — requires measuring exact travel degrees!).
- **Stopping & Fault Behavior (`[PHYSICAL UNVERIFIED]`):** During normal armed hold, `BrakeType.HOLD` preserves original behavior. On E-stop/watchdog/disconnect, decide via physical test whether `BrakeType.BRAKE` (passive resistance, zero active PID fight) or `COAST` is safer so a raised lift descends controllably without slamming.

### Step B3 (Last): Dual-Motor Catapult (`PORT1`, `PORT6`)
- **Why Last:** **Highest hazard** (2 coupled motors, stored elastic/spring mechanical energy, potential projectile launch, high battery inrush current).
- **Independence from Drivetrain:** Completely discrete state machine (`IDLE -> LOADING -> LOADED -> FIRING -> COOLDOWN`), driven by `main()`'s `10 ms` tick using timestamp elapsed checks (replacing blocking `wait(3000)` / `wait(2000)` and unyielding `while` spin-wait!).
- **Critical Safety & Engineering Requirements for Stage B3:**
  1. **Keep Individual `Motor` References Alongside/Instead of `MotorGroup`:** Official IQ2 SDK confirms `MotorGroup` has **no `.installed()` method** and reads `.velocity()`/`.temperature()` only from `_motors[0]` (`vex.py:4314–4730` `[VEX DOCS]`). Checking both `left_catapult.installed()` and `right_catapult.installed()` prevents twisting the catapult shaft with only one motor powered!
  2. **Hard Loading Timeout & Signed Velocity Fix:** Replace `while left_catapult.velocity() > 10:` with non-blocking `abs(left_catapult.velocity(RPM))` check (after ramp-up window) PLUS a hard maximum loading timeout (e.g., `<= 4.5 s` `[ENGINEERING PROPOSAL]`) so a broken band or sensor cannot stall motors indefinitely.
  3. **Deliberate Fire Separation:** Never auto-fire on boot or reconnect. Map `L1` (`BTN_L1 = 9`) = Load Catapult (mirrors `buttonLUp`), and `X` (`BTN_X = 2`) or `L2` (`AXIS_L2 = 4`, `TriggerInitGuard`-gated) = Fire Catapult (mirrors `buttonLDown`, physically separated from `B` `BTN_B = 1` E-stop!). Also decide whether auto-reload after firing (`main.py:L123`) should remain automatic or become manual `L1` press (`OD-04`).
  4. **E-Stop Behavior:** On E-stop/watchdog/fault, immediately abort any active load/fire sequence, command `stop(COAST)` or `stop(BRAKE)` (based on physical rebound inspection `[PHYSICAL UNVERIFIED]`), and mark `catapult_state = "not ready"` so manual verification is required.

---

## 4. Proposed Unified Stadia Controller Button Map (Stage A vs. Stage B/C)

| Stadia Control (`STADIA_CONTROLLER_MAPPING.md`) | Stage A (Drivetrain Only) | Stage B/C (Full Robot Proposal) | Original VEX IQ Equivalent (`main.py`) |
|---|---|---|---|
| **Left Stick Y (`axis 1`, inverted)** | Forward / Reverse | Forward / Reverse | `axisA` (`L53`) |
| **Right Stick X (`axis 2`)** | Turn Left / Right | Turn Left / Right | `axisC` (`L54`) |
| **`B` (`BTN_B = 1`)** | **PRIMARY E-STOP (Locked)** | **PRIMARY E-STOP (Stops ALL 6 motors!)** | *(New safety control)* |
| **`Stadia` (`BTN_STADIA = 5`)** | **BACKUP E-STOP (Locked)** | **BACKUP E-STOP (Stops ALL 6 motors!)** | *(New safety control)* |
| **`Menu` (`BTN_MENU = 6`)** | **EXPLICIT RE-ARM (Centered sticks)** | **EXPLICIT RE-ARM (Centered sticks)** | *(New safety control)* |
| **`R1` (`BTN_R1 = 10`)** | Unused | Toggle Conveyor Forward (B1) | `buttonRUp` (`L214`) |
| **`A` (`BTN_A = 0`) or `R2` (`axis 5`)** | Unused | Hold Conveyor Reverse (B1) | `buttonRDown` (`L73`) |
| **`D-Pad Up / Down` (`11` / `12`) or `Y` (`3`)** | Unused | L4 Lift Up / Down (B2) | `buttonFUp` (`L219`) |
| **`Options` (`BTN_OPTIONS = 4`)** | Unused | L4 Lift Calibration Step (B2) | `brain.buttonCheck` (`L222`) |
| **`L1` (`BTN_L1 = 9`)** | Unused | Load Catapult (B3) | `buttonLUp` (`L216`) |
| **`X` (`BTN_X = 2`) or `L2` (`axis 4`)** | Unused | Fire Catapult (B3) | `buttonLDown` (`L217`) |

---

## 5. Stage B Protocol Extension Note (Deferred — NOT Part of Stage A)

- **Stage A uses ZERO protocol changes** (established `D`, `S`, `A`, `P` only).
- When Stage B is later designed and explicitly approved, mechanism commands can be added cleanly as a single additive, low-rate command family (e.g., `X <subsys> <action> <seq>\n` → `OK X ...`, rejected with `ERR NOT_ARMED` whenever Brain is in `SAFE_STOP` and never refreshing the drivetrain watchdog, OR carrying a dedicated arming check) — keeping the `30 Hz` `D <L> <R> <seq>` fast path completely unchanged!

## 6. Unresolved Mechanism Questions Requiring Physical Inspection Before Stage B

1. **Conveyor (`PORT9`):** Does `PORT9` jam easily under load, requiring a `set_max_torque()` limit or stall-current guard? `[PHYSICAL UNVERIFIED]`
2. **L4 Lift (`PORT10`):** What is the exact mechanical travel range (degrees) between hard stops? Does the lift slam down when `PORT10` switches from `HOLD` to `COAST` vs. `BRAKE`? Can fixed relative travel from bottom stop eliminate manual 2-press calibration after every reboot? `[PHYSICAL UNVERIFIED]`
3. **Catapult (`PORT1`, `PORT6`):** What is the exact physical mechanism (slip-gear, ratchet, or rubber-band stall)? What is the sign and magnitude of `left_catapult.velocity(RPM)` during loading? What is the peak battery voltage sag (`mV`) when `PORT1`+`PORT6` wind simultaneously with drivetrain motion? Does `stop(COAST)` vs. `stop(BRAKE)` cause unsafe catapult arm rebound? `[PHYSICAL UNVERIFIED]`

---

*End of Mechanism Integration Plan (`VEXBRIDGE-P4-REF-MECH-001`). Design and documentation only; zero code written and zero hardware accessed.*
