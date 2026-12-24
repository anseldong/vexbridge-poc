# VEXBridge PoC — Harmless VEX IQ 2nd Gen Brain Test Program
# Download this to a slot on the VEX IQ 2nd Gen Brain and run it.
# NO motors or actuators are touched — safe for desk testing.
#
# Because `#vex:disable=repl` is NOT set, once top-level initialization finishes,
# the VEX IQ2 MicroPython VM drops into the interactive REPL (`>>> `) on the
# USB User Port while keeping all defined functions, globals, and background
# threads alive in memory.

from vex import *

brain = Brain()

call_count = 0
last_seq = -1
bg_tick = 0


def test_ping(seq, label="ok"):
    """Harmless test function callable from the Interactive Terminal / VEXBridge."""
    global call_count, last_seq
    call_count += 1
    last_seq = seq

    brain.screen.set_cursor(2, 1)
    brain.screen.print("Calls: " + str(call_count) + "        ")
    brain.screen.set_cursor(3, 1)
    brain.screen.print("Seq: " + str(seq) + " " + str(label) + "      ")

    # Structured reply printed over the USB User Serial Port
    # Format: VEXBRIDGE_ACK <seq> <call_count> <bg_tick> <label>
    print("VEXBRIDGE_ACK", seq, call_count, bg_tick, label)


def heartbeat_loop():
    """Demonstrates that a background thread keeps running while REPL commands execute."""
    global bg_tick
    while True:
        bg_tick += 1
        brain.screen.set_cursor(5, 1)
        brain.screen.print("BG tick: " + str(bg_tick) + "     ")
        wait(200, MSEC)


brain.screen.clear_screen()
brain.screen.set_cursor(1, 1)
brain.screen.print("VEXBridge PoC Ready")
print("VEXBRIDGE_READY")

# Start background thread, then let main script return so the REPL becomes active
Thread(heartbeat_loop)
