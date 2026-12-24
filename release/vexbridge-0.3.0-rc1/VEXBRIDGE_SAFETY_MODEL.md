# VEXBridge — Safety Model (`v0.3.0-rc1`)

**Scope:** Non-actuating release candidate (placeholder Brain variables `target_left`, `target_right` only). No motors or actuators are connected. This document defines the defense-in-depth safety model for independent pre-motor review.

---

## 1. Defense-in-Depth Safety Layers

VEXBridge separates safety into **three independent layers** so no single host, controller, or USB failure can leave the Brain accepting stale commands or remaining in `ACTIVE`:

### Layer 1 — Host-Side Safety (`stadia_input_mapper.py`, `stadia_safety.py`, `stadia_vexbridge.py`)
- **Fail-disarmed startup (AUD-6):** Host **always** initializes in `SAFE_STOP (INIT_DISARMED)`, even if the Brain reports `READY` on startup. If the Brain was left `ACTIVE`, host immediately sends `S\n`.
- **Strict controller identity:** Only SDL2 GUID `030068bad11800000094000000016800` is accepted; unexpected controllers are rejected and ignored.
- **E-Stop priority:** Button 1 (`B`), Button 5 (`Stadia`), and independent host keyboard (`Space`, `s`, `e`, `Esc`) override all drive inputs and re-arm attempts in the same tick, immediately sending `S\n` and forcing host `SAFE_STOP`.
- **Explicit deliberate re-arm:** Transitioning `SAFE_STOP → READY` requires ALL of:
  1. No E-stop active,
  2. Recognized Stadia controller connected,
  3. Fresh rising edge on Button 6 (`Menu`) — holding Menu never repeats re-arm,
  4. All four analog stick axes (`LX`, `LY`, `RX`, `RY`) within `<= 0.08` of center,
  5. Brain acknowledgment `OK A <seq> READY`.
- **Zero-output post-arm hold:** In `READY`, zero drive frames are transmitted and outputs stay `(0, 0)` until the operator intentionally deflects a drive stick beyond the `0.08` deadband.
- **Disconnect & reconnect containment:** Controller `JOYDEVICEREMOVED` (or HID read error) immediately zeroes all inputs, resets trigger/button state, sends `S\n`, and halts drive publishing. Reconnecting (`JOYDEVICEADDED`) stays strictly in `SAFE_STOP`.
- **Serial failure containment (AUD-1):** Any `OSError` / `ConnectionError` on serial TX or RX inside `step()` immediately forces host `SAFE_STOP (SERIAL_ERROR)`, clears pending ACKs, closes the dead descriptor without faking an E-stop, and prevents all future `D` publication.
- **Clean idempotent shutdown (AUD-2/3):** `shutdown()` forces host `SAFE_STOP (SHUTDOWN_ESTOP)`, transmits a single `S\n` when the port is open (recording failure honestly if TX fails), closes the port without duplicate `S\n`, and is safe to invoke multiple times.

### Layer 2 — Brain-Side Protocol & State Machine (`brain_protocol.py`)
- **Authoritative Brain states:** `INIT → READY ↔ ACTIVE → SAFE_STOP`.
- **Input validation:** Strictly rejects malformed lines, lines exceeding 64 bytes (`ERR LINE_TOO_LONG`), non-integers, out-of-range drive values (`[-100, 100]`), `seq < 1`, duplicates (`ERR DUPLICATE_SEQ`), and stale sequences (`ERR STALE_SEQ`).
- **Defense-in-depth `SAFE_STOP` lock:** Even if a buggy host sent a valid fresh `D` frame while Brain is in `SAFE_STOP` or `INIT`, Brain rejects it (`ERR NOT_ARMED`), keeps `target_left = 0, target_right = 0`, and requires an explicit fresh `A <seq>` (`seq > last_valid_seq`) to enter `READY (0, 0)`.
- **No watchdog refresh from invalid traffic or pings:** Malformed, out-of-range, duplicate, stale, and `P\n` messages **never** update `last_valid_drive_ms`.

### Layer 3 — Independent Brain Watchdog (`brain_protocol.py` main thread)
- Runs every `25 ms` on the Brain's main VEXos thread, completely decoupled from `rx_loop` (`sys.stdin.readline`).
- If `state == ACTIVE` and `(now_ms - last_valid_drive_ms) >= 250`, Brain immediately zeroes `target_left = 0`, `target_right = 0`, transitions to `SAFE_STOP (stop_reason = WATCHDOG)`, and emits `EVT WATCHDOG_STOP <elapsed_ms> <last_seq> <brain_ms>`.
- **Verified hardware timing guarantee:** **250–275 ms** (`250 ms` threshold + `0–25 ms` supervisor poll interval; observed `250–275 ms` across `SIGKILL`, spam, serial-drop, and physical USB unplug tests).

---

## 2. Failure Mode & Recovery Matrix

| Failure Condition | Primary Safety Response | Independent Fallback | Required Recovery Action |
|---|---|---|---|
| Operator presses `B` / `Stadia` / keyboard E-stop | Host sends `S\n` (~8–14 ms RTT) → host & Brain `SAFE_STOP (0, 0)` | Brain `SAFE_STOP` rejects any `D` (`ERR NOT_ARMED`) | Center all 4 stick axes + fresh `Menu` press (`A <seq>`) |
| Stadia USB cable unplugged | `JOYDEVICEREMOVED` → inputs zeroed → host sends `S\n` (~8.4 ms) → `SAFE_STOP` | Brain watchdog (`250–275 ms`) if USB serial also failed | Reconnect recognized Stadia GUID + center sticks + fresh `Menu` press |
| Unexpected controller plugged in | Rejected by GUID filter; host stays `SAFE_STOP`, 0 `D` frames | Brain stays `SAFE_STOP` | Connect authorized Stadia Controller rev. A |
| Serial TX/RX `OSError` or `EOF` | `step()` forces host `SAFE_STOP (SERIAL_ERROR)`, closes fd, 0 further `D` frames | Brain watchdog trips `SAFE_STOP` in `250–275 ms` | Re-establish USB connection, restart session, fresh `Menu` press |
| Host process killed (`SIGKILL`) or Mac freeze | Host cannot send `S\n` | Brain watchdog trips `SAFE_STOP` in `250–275 ms` (verified `250–267 ms`) | Restart host (`ping()` syncs `seq`), explicit `Menu` press |
| Physical Brain USB cable unplugged (on battery) | Host detects `Errno 6` (~147 ms) → `SAFE_STOP` | Brain watchdog trips `SAFE_STOP` in `250–275 ms` (verified `275 ms`) | Replug USB, restart host (`ping()` syncs `seq`), explicit `Menu` press |
| Malformed / out-of-range / stale command flood | Brain rejects with `ERR ...`; watchdog NOT refreshed | Brain watchdog trips `SAFE_STOP` in `250–275 ms` (verified `252–270 ms`) | Explicit fresh `A <seq>` (`seq > last_valid_seq`) |
| Host graceful shutdown (`q` / `Ctrl-C`) | Host transitions `SAFE_STOP`, sends 1 `S\n` (~8–10 ms), closes cleanly | Brain watchdog if `S\n` fails to deliver | New session starts disarmed; explicit `Menu` press required |

---

## 3. Known Limitations & Firmware Constraints

1. **No physical Brain-button E-stop on IQ2 VM `IQ2_1_0_0_21`:** `brain.buttonCheck` is defined in the VEX editor stub (`vex.py`) but does not exist at runtime (`hasattr(brain, "buttonCheck") == False`). Local physical stop currently relies on the Brain's built-in VEXos `X` (Stop Program) button, controller E-stops, keyboard E-stop, and the `250–275 ms` watchdog.
2. **64-byte USB CDC RX FIFO ceiling:** Multi-command bursts exceeding ~64 bytes can overrun the Brain RX buffer. Host enforces single-frame writes at `<= 40 Hz` (`max_commands_per_write = 1`).
3. **44 Hz ACKed throughput ceiling:** Sustained 50 Hz saturates the IQ2 Brain (~21.5 ms RTT). Host hard-caps publishing at `40.0 Hz`.
4. **Lock-free `rx_in_handler` stdout guard (`AUD-4`):** Retained as a documented VEX IQ2 MicroPython constraint because `_thread.allocate_lock()` deadlocks VEX `Thread`s. Zero occurrences across >27,000 verified frames.
5. **USB wired controller only:** Bluetooth Stadia mode is untested and intentionally out of scope.
6. **Non-actuating release candidate:** Motor APIs, slew-rate limiting, current/stall protection, and physical drivetrain testing have NOT yet been designed or approved.
