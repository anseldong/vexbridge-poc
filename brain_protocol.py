#vex:disable=repl
"""
VEXBridge Phase 2 — Compact Framed Stdin Protocol & Safety State Machine
Target: VEX IQ 2nd Generation Brain (VEXos 1.0.9.0, MicroPython v1.13)

SAFETY: Placeholder motor state variables only (target_left, target_right).
        NO motor or actuator APIs are imported or invoked.

Architecture (2 lock-free cooperative VEX Threads, tuned for VEXos RTOS quanta):
  1. rx_loop (Background Thread):
     Uses bounded C-level `sys.stdin.readline(MAX_LINE_LEN + 1)`.
     Inlined fast-path for `D <left> <right> <seq>` (never touches LCD).
     Sub-4 ms burst drive floods (>250 Hz) supersede prior setpoints and
     increment `dropped_count` so stale commands never accumulate.
  2. main (Main thread — Supervisor, 25 ms tick via VEX `wait(25, MSEC)`):
     - Enforces the 250 ms Brain-side watchdog independently of serial RX
       (trips reliably at 250-275 ms even on SIGKILL or physical USB disconnect).
     - Updates compact LCD telemetry at 5 Hz (every 200 ms, 2 compact rows)
       so LCD SPI transfers and thread wakeups minimally preempt RX.

Protocol (Host -> Brain, newline-terminated ASCII, max 64 bytes/line):
    D <left_pct> <right_pct> <seq>\n   Drive setpoint; ints in [-100, 100], seq > last_seq
    S\n                                Emergency stop -> SAFE_STOP immediately
    A <seq>\n                          Explicit re-arm (seq > last_seq) -> READY (0, 0)
    P\n                                Ping / telemetry query (does NOT refresh watchdog)

Responses (Brain -> Host):
    OK D <seq> <state> <left> <right> <proc_us> <brain_ms>\n
    OK S <state> <left> <right> <proc_us> <brain_ms>\n
    OK A <seq> <state> <proc_us> <brain_ms>\n
    STAT <state> <left> <right> <last_seq> <acc> <rej> <drp> <wd_trips> <estops> <reason> <last_wd_ms> <bg_tick> <brain_ms>\n
    ERR <CODE> <state> <seq_or_0> <proc_us> <brain_ms>\n
    EVT WATCHDOG_STOP <elapsed_ms> <last_seq> <brain_ms>\n
"""

import sys
from vex import Brain, FontType, Thread, wait, MSEC

# ---------------------------------------------------------------------------
# Constants & State Definitions
# ---------------------------------------------------------------------------

STATE_INIT = "INIT"
STATE_READY = "READY"
STATE_ACTIVE = "ACTIVE"
STATE_SAFE_STOP = "SAFE_STOP"

WATCHDOG_MS = 250
SUPERVISOR_TICK_MS = 25   # 40 Hz watchdog poll (trips at 250-275 ms, low preemption)
LCD_ROW_INTERVAL_MS = 100 # 2 compact rows x 100 ms = 200 ms -> 5 Hz full refresh
MAX_LINE_LEN = 64
BURST_COALESCE_US = 10000 # Commands arriving <10 ms apart (>100 Hz) count as burst

brain = Brain()

# Safety & placeholder actuator state (NO physical motors touched)
state = STATE_INIT
target_left = 0
target_right = 0
stop_reason = "BOOT"

# Sequence & watchdog tracking
last_valid_seq = 0
last_valid_drive_ms = 0
last_drive_rx_us = 0
last_wd_elapsed_ms = 0

# Lock-free stdout handoff guard (prevents concurrent sys.stdout.write)
rx_in_handler = False
pending_wd_evt = None

# Counters
accepted_count = 0
rejected_count = 0
dropped_count = 0
watchdog_trips = 0
estop_count = 0
bg_tick = 0


def parse_strict_int(token):
    """Parse base-10 integer strictly using C-level isdigit() (no Python loop)."""
    if not token:
        return None
    if token[0] == "-":
        return int(token) if len(token) > 1 and token[1:].isdigit() else None
    return int(token) if token.isdigit() else None


def enter_safe_stop(reason):
    """Zero placeholder outputs and transition to SAFE_STOP."""
    global state, target_left, target_right, stop_reason
    target_left = 0
    target_right = 0
    state = STATE_SAFE_STOP
    stop_reason = reason


def check_watchdog(now_ms, from_rx=False):
    """Check 250 ms watchdog. Emits EVT WATCHDOG_STOP without racing stdout."""
    global watchdog_trips, last_wd_elapsed_ms, pending_wd_evt
    if state == STATE_ACTIVE:
        elapsed = now_ms - last_valid_drive_ms
        if elapsed >= WATCHDOG_MS:
            watchdog_trips += 1
            last_wd_elapsed_ms = elapsed
            enter_safe_stop("WATCHDOG")
            evt = "EVT WATCHDOG_STOP {} {} {}\n".format(elapsed, last_valid_seq, now_ms)
            if from_rx or not rx_in_handler:
                sys.stdout.write(evt)
            else:
                pending_wd_evt = evt


def handle_line(raw_line, overflow=False):
    """Validate and process one protocol command line; never touches LCD."""
    global state, target_left, target_right, stop_reason
    global last_valid_seq, last_valid_drive_ms, last_drive_rx_us
    global accepted_count, rejected_count, dropped_count, estop_count
    global rx_in_handler, pending_wd_evt

    rx_in_handler = True
    try:
        t0_us = brain.timer.system_high_res()
        now_ms = brain.timer.system()

        if pending_wd_evt is not None:
            evt = pending_wd_evt
            pending_wd_evt = None
            sys.stdout.write(evt)

        if state == STATE_ACTIVE and (now_ms - last_valid_drive_ms) >= WATCHDOG_MS:
            check_watchdog(now_ms, from_rx=True)

        if overflow:
            rejected_count += 1
            proc_us = brain.timer.system_high_res() - t0_us
            sys.stdout.write("ERR LINE_TOO_LONG {} 0 {} {}\n".format(state, proc_us, now_ms))
            return

        line = raw_line.strip()
        if not line:
            return

        parts = line.split()
        cmd = parts[0]

        # --- Fast Path: Drive Command D <left_pct> <right_pct> <seq> ---
        if cmd == "D":
            if len(parts) != 4:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR MALFORMED {} 0 {} {}\n".format(state, proc_us, now_ms))
                return

            left_pct = parse_strict_int(parts[1])
            right_pct = parse_strict_int(parts[2])
            seq = parse_strict_int(parts[3])
            if left_pct is None or right_pct is None or seq is None:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR MALFORMED {} 0 {} {}\n".format(state, proc_us, now_ms))
                return

            if left_pct < -100 or left_pct > 100 or right_pct < -100 or right_pct > 100 or seq < 1:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR OUT_OF_RANGE {} {} {} {}\n".format(state, seq, proc_us, now_ms))
                return

            if state == STATE_SAFE_STOP or state == STATE_INIT:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR NOT_ARMED {} {} {} {}\n".format(state, seq, proc_us, now_ms))
                return

            if seq == last_valid_seq:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR DUPLICATE_SEQ {} {} {} {}\n".format(state, seq, proc_us, now_ms))
                return
            if seq < last_valid_seq:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR STALE_SEQ {} {} {} {}\n".format(state, seq, proc_us, now_ms))
                return

            if (
                state == STATE_ACTIVE
                and last_drive_rx_us != 0
                and (t0_us - last_drive_rx_us) < BURST_COALESCE_US
            ):
                dropped_count += 1

            target_left = left_pct
            target_right = right_pct
            last_valid_seq = seq
            last_valid_drive_ms = now_ms
            last_drive_rx_us = t0_us
            state = STATE_ACTIVE
            stop_reason = "NONE"
            accepted_count += 1

            proc_us = brain.timer.system_high_res() - t0_us
            sys.stdout.write(
                "OK D {} {} {} {} {} {}\n".format(
                    seq, state, target_left, target_right, proc_us, now_ms
                )
            )
            return

        # --- Emergency Stop: S ---
        if cmd == "S":
            if len(parts) != 1:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR MALFORMED {} 0 {} {}\n".format(state, proc_us, now_ms))
                return
            estop_count += 1
            accepted_count += 1
            enter_safe_stop("ESTOP")
            proc_us = brain.timer.system_high_res() - t0_us
            sys.stdout.write("OK S {} {} {} {} {}\n".format(state, target_left, target_right, proc_us, now_ms))
            return

        # --- Ping / Health & Telemetry: P (NEVER refreshes drive watchdog) ---
        if cmd == "P":
            if len(parts) != 1:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR MALFORMED {} 0 {} {}\n".format(state, proc_us, now_ms))
                return
            sys.stdout.write(
                "STAT {} {} {} {} {} {} {} {} {} {} {} {} {}\n".format(
                    state,
                    target_left,
                    target_right,
                    last_valid_seq,
                    accepted_count,
                    rejected_count,
                    dropped_count,
                    watchdog_trips,
                    estop_count,
                    stop_reason,
                    last_wd_elapsed_ms,
                    bg_tick,
                    now_ms,
                )
            )
            return

        # --- Explicit Re-Arm: A <seq> ---
        if cmd == "A":
            if len(parts) != 2:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR MALFORMED {} 0 {} {}\n".format(state, proc_us, now_ms))
                return
            seq = parse_strict_int(parts[1])
            if seq is None:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR MALFORMED {} 0 {} {}\n".format(state, proc_us, now_ms))
                return
            if seq < 1:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR OUT_OF_RANGE {} {} {} {}\n".format(state, seq, proc_us, now_ms))
                return
            if seq == last_valid_seq:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR DUPLICATE_SEQ {} {} {} {}\n".format(state, seq, proc_us, now_ms))
                return
            if seq < last_valid_seq:
                rejected_count += 1
                proc_us = brain.timer.system_high_res() - t0_us
                sys.stdout.write("ERR STALE_SEQ {} {} {} {}\n".format(state, seq, proc_us, now_ms))
                return

            last_valid_seq = seq
            target_left = 0
            target_right = 0
            state = STATE_READY
            stop_reason = "NONE"
            accepted_count += 1
            proc_us = brain.timer.system_high_res() - t0_us
            sys.stdout.write("OK A {} {} {} {}\n".format(seq, state, proc_us, now_ms))
            return

        # --- Unknown command ---
        rejected_count += 1
        proc_us = brain.timer.system_high_res() - t0_us
        sys.stdout.write("ERR MALFORMED {} 0 {} {}\n".format(state, proc_us, now_ms))
    finally:
        if pending_wd_evt is not None:
            evt = pending_wd_evt
            pending_wd_evt = None
            sys.stdout.write(evt)
        rx_in_handler = False


def rx_loop():
    """Dedicated stdin reader using bounded C-level readline(MAX_LINE_LEN + 1)."""
    while True:
        chunk = sys.stdin.readline(MAX_LINE_LEN + 1)
        if not chunk:
            wait(1, MSEC)
            continue
        if len(chunk) > MAX_LINE_LEN and not chunk.endswith("\n"):
            while True:
                rest = sys.stdin.readline(MAX_LINE_LEN)
                if not rest or rest.endswith("\n"):
                    break
            handle_line("", overflow=True)
        else:
            handle_line(chunk, overflow=False)


def main():
    global state, stop_reason, bg_tick

    enter_safe_stop("BOOT")
    state = STATE_READY
    stop_reason = "NONE"

    Thread(rx_loop)
    sys.stdout.write("EVT READY {} 0 0 {}\n".format(state, brain.timer.system()))

    # Main thread runs supervisor: 25 ms watchdog + 5 Hz compact LCD telemetry (1 row / 100 ms)
    brain.screen.clear_screen()
    brain.screen.set_font(FontType.MONO12)
    last_lcd_ms = brain.timer.system()
    row = 0

    while True:
        now_ms = brain.timer.system()

        # 1. Enforce 250 ms Brain-side watchdog
        check_watchdog(now_ms, from_rx=False)

        # 2. Compact 5 Hz LCD telemetry update (1 row every 100 ms = 5 Hz full refresh)
        if (now_ms - last_lcd_ms) >= LCD_ROW_INTERVAL_MS:
            last_lcd_ms = now_ms
            if row == 0:
                bg_tick += 1
                brain.screen.set_cursor(1, 1)
                brain.screen.print("{} L:{} R:{}     ".format(state, target_left, target_right))
            else:
                brain.screen.set_cursor(2, 1)
                brain.screen.print("S:{} A:{} R:{} W:{}   ".format(last_valid_seq, accepted_count, rejected_count, watchdog_trips))
            row = 1 - row

        wait(SUPERVISOR_TICK_MS, MSEC)


main()
