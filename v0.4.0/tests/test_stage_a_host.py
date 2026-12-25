#!/usr/bin/env python3
"""
VEXBridge 0.4.0 (Stage A) — Host-Only & End-to-End Host<->Mocked-Brain Tests

Hardware-independent verification of:
  1. Hardened `find_iq2_user_port()` via `ioreg` VID/PID IOCalloutDevice binding.
  2. Non-blocking serial TX (`IXON=0/IXOFF=0`, <= 50 ms TimeoutError on stall, no 0x13 hang).
  3. `\\nS\\n` E-stop recovery framing on `estop()`, `close()`, and `ACK_TIMEOUT`.
  4. Default 30.0 Hz rate & CLI `--allow-40hz` guard.
  5. Exact 300 ms `ACK_TIMEOUT` lifecycle (10 s READY hold, 150 ms ACK reset, >= 300 ms trip, re-entry).
  6. Brain reboot (`EVT READY SAFE_STOP ...`) & unexpected `ERR NOT_ARMED` -> SAFE_STOP + ping resync.
  7. POSIX signal handler installation (`SIGINT`, `SIGTERM`, `SIGHUP`, `SIGTSTP`).
  8. Full End-to-End integration: StadiaVEXBridge <-> BrainController <-> Simulated PORT8/PORT5 Motors.
"""

import os
import signal
import subprocess
import sys
import termios
import time
from types import SimpleNamespace
from unittest.mock import patch

import _path_setup  # noqa: F401
import mock_vex

mock_vex.install_mock_vex()
import brain_drivetrain as bd  # noqa: E402
from stadia_input_mapper import (  # noqa: E402
    BTN_B,
    BTN_MENU,
    STADIA_EXPECTED_GUID,
    StadiaInputMapper,
    StadiaMapperConfig,
)
from stadia_safety import SAFETY_ACTIVE, SAFETY_READY, SAFETY_SAFE_STOP, SafetyController  # noqa: E402
from stadia_vexbridge import (  # noqa: E402
    BRIDGE_VERSION,
    DEFAULT_RATE_HZ,
    HOST_ACK_TIMEOUT_S,
    StadiaVEXBridge,
    install_shutdown_signals,
)
from vexbridge_client import BrainStat, VEXBridgeSerialClient, find_iq2_user_port  # noqa: E402


# Sample macOS `ioreg -p IOUSB -l -w 0` snippet containing BOTH an unrelated USB CDC
# device (/dev/cu.usbmodem999) AND the VEX IQ2 Brain (/dev/cu.usbmodem101, 103).
SAMPLE_IOREG_MULTI_CDC = """
+-o Root  <class IORegistryEntry>
  +-o AppleUSBXHCI Root Hub Simulation
    +-o Arduino Uno@01100000  <class IOUSBHostDevice>
    |   "idVendor" = 9025
    |   "idProduct" = 67
    |   +-o IOUSBHostInterface@0
    |       "IOCalloutDevice" = "/dev/cu.usbmodem999"
    +-o Vex Robotics IQ Brain@01200000  <class IOUSBHostDevice>
    |   "idVendor" = 10376
    |   "idProduct" = 512
    |   +-o IOUSBHostInterface@0
    |   |   "IOCalloutDevice" = "/dev/cu.usbmodem101"
    |   +-o IOUSBHostInterface@2
    |       "IOCalloutDevice" = "/dev/cu.usbmodem103"
"""


class FakeJoystick:
    def __init__(self, guid=STADIA_EXPECTED_GUID, instance_id=0):
        self._guid = guid
        self._id = instance_id
        self.axes = [0.0, 0.0, 0.0, 0.0, -1.0, -1.0]
        self.buttons = [0] * 17

    def init(self):
        pass

    def quit(self):
        pass

    def get_guid(self):
        return self._guid

    def get_name(self):
        return "Google Stadia Controller"

    def get_instance_id(self):
        return self._id

    def get_numaxes(self):
        return len(self.axes)

    def get_numbuttons(self):
        return len(self.buttons)

    def get_axis(self, idx):
        return self.axes[idx]

    def get_button(self, idx):
        return self.buttons[idx]


class FakePygame:
    JOYDEVICEADDED = 1541
    JOYDEVICEREMOVED = 1542
    JOYAXISMOTION = 1536
    JOYBUTTONDOWN = 1539
    JOYBUTTONUP = 1540

    def __init__(self, joysticks=None):
        self._joysticks = list(joysticks or [])
        self._events = []
        self.joystick = SimpleNamespace(
            init=lambda: None,
            quit=lambda: None,
            get_count=lambda: len(self._joysticks),
            Joystick=lambda i: self._joysticks[i],
        )
        self.event = SimpleNamespace(get=self._pop_events)

    def init(self):
        pass

    def quit(self):
        pass

    def _pop_events(self):
        ev = list(self._events)
        self._events.clear()
        return ev


class InProcessBrainSerialAdapter:
    """
    In-process serial adapter wiring `StadiaVEXBridge` directly to the real
    `brain_drivetrain.BrainController` + `DrivetrainInterface` + `MockMotor` (PORT8/PORT5)!
    Zero real hardware or OS serial ports are touched.
    """

    def __init__(self, max_speed_pct=30, slew_accel=0):
        self.fd = 42
        self.port_path = "/dev/mock.iq2.user"
        self.seq = 0
        self.raw_writes: list[str] = []
        self.suppress_drive_acks = False
        self.rx_lines: list[str] = []
        self.timer = mock_vex.MockTimer()
        self._build_brain(max_speed_pct, slew_accel)

    def _build_brain(self, max_speed_pct, slew_accel):
        self.max_speed_pct = max_speed_pct
        self.slew_accel = slew_accel
        cfg = dict(bd.DRIVETRAIN_CONFIG)
        cfg["max_speed_pct"] = max_speed_pct
        cfg["slew_accel_pct_per_sec"] = slew_accel
        self.drivetrain = bd.DrivetrainInterface(config=cfg, motor_cls=mock_vex.MockMotor)
        self.ring = bd.SpscLineRing()
        self.brain_out: list[str] = []
        self.ctrl = bd.BrainController(
            drivetrain=self.drivetrain,
            ring=self.ring,
            timer_ms_fn=self.timer.system,
            timer_us_fn=self.timer.system_high_res,
            stdout_write_fn=self._on_brain_stdout,
        )

    def _on_brain_stdout(self, text: str):
        for ln in text.splitlines():
            s = ln.strip()
            if not s:
                continue
            if self.suppress_drive_acks and s.startswith("OK D "):
                continue
            self.brain_out.append(s)
            self.rx_lines.append(s)

    def reboot_brain(self):
        """Simulate a mid-session Brain power cycle / reset."""
        self.timer.advance_ms(50)
        self._build_brain(self.max_speed_pct, self.slew_accel)

    def connect(self):
        self.fd = 42
        self.rx_lines.clear()

    def close(self, send_estop: bool = True):
        if self.fd is not None and send_estop:
            self.send_raw("\nS\n")
        self.fd = None

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def send_raw(self, text: str) -> float:
        if self.fd is None:
            raise ConnectionError("closed")
        self.raw_writes.append(text)
        for piece in text.splitlines(keepends=True):
            self.ring.push(piece, False)
        self.timer.advance_ms(10)
        self.ctrl.tick()
        return 0.05

    def read_lines(self, timeout: float = 0.0) -> list[str]:
        if self.fd is None:
            raise ConnectionError("closed")
        out = list(self.rx_lines)
        self.rx_lines.clear()
        return out

    def _wait_reply(self, prefixes: tuple[str, ...]) -> str:
        for i, ln in enumerate(self.rx_lines):
            if ln.startswith(prefixes):
                return self.rx_lines.pop(i)
        raise TimeoutError(f"No reply matching {prefixes}")

    def ping(self, timeout: float = 0.5):
        self.send_raw("P\n")
        line = self._wait_reply(("STAT ",))
        p = line.split()
        stat = BrainStat(
            state=p[1], left=int(p[2]), right=int(p[3]), last_seq=int(p[4]),
            accepted=int(p[5]), rejected=int(p[6]), dropped=int(p[7]),
            wd_trips=int(p[8]), estops=int(p[9]), stop_reason=p[10],
            last_wd_ms=int(p[11]), bg_tick=int(p[12]), brain_ms=int(p[13]), raw=line,
        )
        if stat.last_seq > self.seq:
            self.seq = stat.last_seq
        return stat, 0.05, 1.0

    def arm(self, seq=None, timeout: float = 0.5):
        s = seq if seq is not None else self.next_seq()
        self.send_raw(f"A {s}\n")
        line = self._wait_reply(("OK A ", "ERR "))
        return line, 0.05, 1.0

    def estop(self, timeout: float = 0.5):
        self.send_raw("\nS\n")
        line = self._wait_reply(("OK S ", "ERR "))
        return line, 0.05, 1.0


def run_all() -> dict:
    results = []

    def rec(tid: int, name: str, passed: bool, detail: str = "") -> None:
        results.append({"id": tid, "name": name, "passed": bool(passed), "detail": detail})
        status = "PASS" if passed else "FAIL"
        print(f"  [{status}] H{tid:02d} {name}: {detail}")

    # 1. ioreg VID/PID port binding ignores unrelated /dev/cu.usbmodem999, sorts numerically (109 < 1011), refuses Comm
    found_user = find_iq2_user_port(ioreg_output=SAMPLE_IOREG_MULTI_CDC)
    ioreg_109_1011 = SAMPLE_IOREG_MULTI_CDC.replace("usbmodem101", "usbmodem109").replace("usbmodem103", "usbmodem1011")
    found_numeric = find_iq2_user_port(ioreg_output=ioreg_109_1011)
    refused_comm = False
    try:
        find_iq2_user_port(explicit_port="/dev/cu.usbmodem101", ioreg_output=SAMPLE_IOREG_MULTI_CDC)
    except ValueError:
        refused_comm = True
    refused_missing = False
    try:
        find_iq2_user_port(ioreg_output='+-o Arduino "idVendor" = 9025 "IOCalloutDevice" = "/dev/cu.usbmodem999"')
    except FileNotFoundError:
        refused_missing = True
    rec(1, "find_iq2_user_port binds VID/PID IOCalloutDevice, numeric sort, ignores other CDC, refuses Comm",
        found_user == "/dev/cu.usbmodem103" and found_numeric == "/dev/cu.usbmodem1011" and refused_comm and refused_missing,
        f"user={found_user} numeric={found_numeric} refused_comm={refused_comm} refused_missing={refused_missing}")

    # 2. Non-blocking serial TX: bounded <= 50 ms TimeoutError on BlockingIOError stall & \nS\n framing
    c = VEXBridgeSerialClient.__new__(VEXBridgeSerialClient)
    c.fd = 99
    c.tx_timeout_s = 0.040
    c.rx_buf = ""
    c.events = []
    c.seq = 0
    stalled_ok = False
    t0 = time.perf_counter()
    with patch("os.write", side_effect=BlockingIOError), patch("select.select", return_value=([], [], [])):
        try:
            c.send_raw("D 10 10 1\n")
        except TimeoutError:
            stalled_ok = True
    stall_ms = (time.perf_counter() - t0) * 1000.0
    # Verify estop() sends "\nS\n" and close() sends "\nS\n"
    sent_payloads: list[str] = []
    with patch.object(c, "send_raw", side_effect=lambda txt, **kw: (sent_payloads.append(txt), 0.1)[1]), \
         patch.object(c, "wait_for_prefix", return_value=("OK S SAFE_STOP 0 0 10 100", time.perf_counter())):
        c.estop()
    with patch.object(c, "send_raw", side_effect=lambda txt, **kw: (sent_payloads.append(txt), 0.1)[1]), \
         patch("os.close"):
        c.close(send_estop=True)
    # Verify spurious BlockingIOError in read_lines() does NOT raise false EOF,
    # and wait_for_prefix() preserves trailing lines from the same read chunk
    c.fd = 99
    c._pending_rx_lines = []
    with patch("select.select", return_value=([99], [], [])), patch("os.read", side_effect=BlockingIOError):
        spurious_lines = c.read_lines(timeout=0.0)
    with patch("select.select", return_value=([99], [], [])), \
         patch("os.read", return_value=b"STAT SAFE_STOP 0 0 0 0 0 0 0 0 BOOT 0 0 100\nEVT READY SAFE_STOP 0 0 100\n"):
        matched, _ = c.wait_for_prefix(("STAT ",), timeout=0.05)
    preserved = c.read_lines(timeout=0.0)
    rec(2, "Non-blocking TX <=60 ms stall, '\\nS\\n' framing, BlockingIOError safe, wait_for_prefix preserves tail",
        stalled_ok and stall_ms <= 60.0 and sent_payloads == ["\nS\n", "\nS\n"]
        and spurious_lines == [] and matched.startswith("STAT ") and preserved == ["EVT READY SAFE_STOP 0 0 100"],
        f"stalled={stalled_ok} elapsed={stall_ms:.1f}ms payloads={sent_payloads} preserved={preserved}")

    # 3. Default 30.0 Hz rate & CLI --allow-40hz guard
    script = os.path.join(_path_setup.HOST_DIR, "stadia_vexbridge.py")
    r_reject40 = subprocess.run([sys.executable, script, "--rate", "40"], capture_output=True, text=True)
    r_help = subprocess.run([sys.executable, script, "--help"], capture_output=True, text=True)
    rec(3, "Default rate is 30.0 Hz, BRIDGE_VERSION==0.4.0, CLI rejects --rate 40 without --allow-40hz",
        DEFAULT_RATE_HZ == 30.0 and BRIDGE_VERSION == "0.4.0" and r_reject40.returncode == 2 and "--allow-40hz" in r_help.stdout,
        f"default={DEFAULT_RATE_HZ} ver={BRIDGE_VERSION} rc40={r_reject40.returncode}")

    # 4. Exact 300 ms ACK_TIMEOUT lifecycle: 10 s READY hold -> Tick 1 ok, 150 ms ACK resets, >= 300 ms trips
    joy = FakeJoystick()
    pg = FakePygame([joy])
    mapper = StadiaInputMapper(config=StadiaMapperConfig(), pygame_module=pg)
    safety = SafetyController(initial_state=SAFETY_SAFE_STOP)
    adapter = InProcessBrainSerialAdapter()
    bridge = StadiaVEXBridge(mapper=mapper, safety=safety, client=adapter, rate_hz=30.0, ack_timeout_s=HOST_ACK_TIMEOUT_S)
    bridge.initialize_session()
    t = 10.0
    # Arm via Menu
    joy.buttons[BTN_MENU] = 1
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 0
    assert safety.state == SAFETY_READY
    # Hold READY for 10 full seconds without deflecting stick -> must stay READY (0 false ACK_TIMEOUT)
    t += 10.0
    bridge.step(now=t)
    hold_ok = (safety.state == SAFETY_READY and bridge.metrics.ack_timeouts == 0)
    # Deflect stick -> READY -> ACTIVE at t=20.0; suppress drive ACKs
    adapter.suppress_drive_acks = True
    joy.axes[1] = -0.6
    bridge.step(now=t)
    tick1_ok = (safety.state == SAFETY_ACTIVE and bridge.metrics.ack_timeouts == 0)
    # Wait 150 ms (< 300 ms) and restore ACKs -> timer resets cleanly
    t += 0.150
    adapter.suppress_drive_acks = False
    bridge.step(now=t)
    reset_ok = (safety.state == SAFETY_ACTIVE and bridge.metrics.ack_timeouts == 0)
    # Suppress ACKs again and advance 310 ms -> MUST trip SAFE_STOP("ACK_TIMEOUT") + fire-and-forget "\nS\n"
    adapter.suppress_drive_acks = True
    writes_before = len(adapter.raw_writes)
    t += 0.150
    bridge.step(now=t)
    t += 0.160  # 310 ms since last matched ACK
    bridge.step(now=t)
    sent_after_trip = adapter.raw_writes[writes_before:]
    trip_ok = (
        safety.state == SAFETY_SAFE_STOP
        and safety.last_reason == "ACK_TIMEOUT"
        and bridge.metrics.ack_timeouts == 1
        and "\nS\n" in sent_after_trip
        and adapter.ctrl.state == bd.STATE_SAFE_STOP
    )
    # No further D frames sent after trip
    d_count_before = bridge.metrics.drives_sent
    t += 0.100
    bridge.step(now=t)
    no_more_d = (bridge.metrics.drives_sent == d_count_before)
    rec(4, "Exact 300 ms ACK_TIMEOUT: 10 s READY hold, 150 ms reset, >=300 ms trip + '\\nS\\n'",
        hold_ok and tick1_ok and reset_ok and trip_ok and no_more_d,
        f"hold={hold_ok} t1={tick1_ok} reset={reset_ok} trip={trip_ok} no_d={no_more_d}")

    # 5. Mid-session Brain reboot (EVT READY SAFE_STOP) forces SAFE_STOP & resyncs seq on next Menu re-arm
    joy = FakeJoystick()
    pg = FakePygame([joy])
    mapper = StadiaInputMapper(config=StadiaMapperConfig(), pygame_module=pg)
    safety = SafetyController(initial_state=SAFETY_SAFE_STOP)
    adapter = InProcessBrainSerialAdapter()
    bridge = StadiaVEXBridge(mapper=mapper, safety=safety, client=adapter, rate_hz=30.0)
    bridge.initialize_session()
    t = 1.0
    joy.buttons[BTN_MENU] = 1
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 0
    joy.axes[1] = -0.5
    t += 0.05
    bridge.step(now=t)
    assert safety.state == SAFETY_ACTIVE and adapter.drivetrain.left_motor.is_spinning
    # Simulate Brain reboot mid-ACTIVE (emits EVT READY SAFE_STOP ...; motors stop)
    d_before_reboot = bridge.metrics.drives_sent
    adapter.reboot_brain()
    t += 0.04
    bridge.step(now=t)
    reboot_reason = safety.last_reason
    reboot_caught = (
        safety.state == SAFETY_SAFE_STOP
        and reboot_reason == "BRAIN_RESET"
        and bridge.metrics.drives_sent == d_before_reboot  # 0 stale D sent on reboot tick!
        and not adapter.drivetrain.left_motor.is_spinning
    )
    # Center sticks and press Menu -> host pings to resync & re-arms cleanly
    joy.axes[1] = 0.0
    t += 0.05
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 1
    t += 0.05
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 0
    rearm_after_reboot = (safety.state == SAFETY_READY and adapter.ctrl.state == bd.STATE_READY)
    rec(5, "Mid-session Brain reboot forces host SAFE_STOP (0 stale D, 0 spin) & Menu re-arms cleanly",
        reboot_caught and rearm_after_reboot,
        f"caught={reboot_caught} reboot_reason={reboot_reason} rearmed={rearm_after_reboot}")

    # 6. POSIX signal handlers register SIGINT, SIGTERM, SIGHUP, SIGTSTP
    registered = []
    with patch("signal.signal", side_effect=lambda sig, fn: registered.append(int(sig))):
        installed = install_shutdown_signals(lambda _s, _f: None)
    expected = {int(signal.SIGINT), int(signal.SIGTERM), int(signal.SIGHUP), int(signal.SIGTSTP)}
    rec(6, "install_shutdown_signals registers SIGINT, SIGTERM, SIGHUP, and SIGTSTP",
        expected.issubset(set(registered)) and expected.issubset(set(installed)),
        f"installed={installed}")

    # 7. Full End-to-End Integration: Stadia sticks -> 30 Hz D -> PORT8/PORT5 motors -> E-stop -> Motor unplug
    joy = FakeJoystick()
    pg = FakePygame([joy])
    mapper = StadiaInputMapper(config=StadiaMapperConfig(), pygame_module=pg)
    safety = SafetyController(initial_state=SAFETY_SAFE_STOP)
    adapter = InProcessBrainSerialAdapter(max_speed_pct=30, slew_accel=0)
    bridge = StadiaVEXBridge(mapper=mapper, safety=safety, client=adapter, rate_hz=30.0)
    bridge.initialize_session()
    t = 1.0
    # Startup disarmed
    assert safety.state == SAFETY_SAFE_STOP and adapter.ctrl.state == bd.STATE_SAFE_STOP
    # Arm via Menu
    joy.buttons[BTN_MENU] = 1
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 0
    # Forward + right curve: LY = -1.0 (fwd=+1.0), RX = +0.54 (turn=+0.5 after 0.08 deadband)
    joy.axes[1] = -1.0
    joy.axes[2] = 0.54
    t += 0.05
    bridge.step(now=t)
    l_vel = adapter.drivetrain.left_motor.spin_vel
    r_vel = adapter.drivetrain.right_motor.spin_vel
    curve_ok = (
        adapter.drivetrain.left_motor.port == mock_vex.Ports.PORT8
        and adapter.drivetrain.right_motor.port == mock_vex.Ports.PORT5
        and adapter.drivetrain.left_motor.is_spinning
        and adapter.drivetrain.right_motor.is_spinning
        and l_vel == 30
        and 10 <= r_vel <= 18  # Proportional right curve preserved (< 30)!
    )
    # Press B E-stop -> immediate BRAKE halt on both motors
    joy.buttons[BTN_B] = 1
    t += 0.01
    bridge.step(now=t)
    joy.buttons[BTN_B] = 0
    estop_ok = (
        safety.state == SAFETY_SAFE_STOP
        and adapter.ctrl.state == bd.STATE_SAFE_STOP
        and not adapter.drivetrain.left_motor.is_spinning
        and not adapter.drivetrain.right_motor.is_spinning
        and adapter.drivetrain.left_motor.last_stop_mode == mock_vex.BrakeType.BRAKE
    )
    # Re-arm, drive, then unplug PORT5 motor -> Brain stops PORT8 (COAST) and host catches ERR NOT_ARMED
    joy.axes[1] = 0.0
    joy.axes[2] = 0.0
    t += 0.05
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 1
    t += 0.05
    bridge.step(now=t)
    joy.buttons[BTN_MENU] = 0
    joy.axes[1] = -0.8
    t += 0.05
    bridge.step(now=t)
    assert adapter.drivetrain.left_motor.is_spinning
    adapter.drivetrain.right_motor._installed = False
    t += 0.05
    bridge.step(now=t)
    unplug_e2e_ok = (
        adapter.ctrl.state == bd.STATE_SAFE_STOP
        and adapter.ctrl.stop_reason == "MOTOR_FAULT"
        and not adapter.drivetrain.left_motor.is_spinning
        and safety.state == SAFETY_SAFE_STOP
    )
    summary = bridge.shutdown()
    rec(7, "End-to-End Host<->Brain<->PORT8/PORT5: curve scale, B E-stop, motor unplug, shutdown",
        curve_ok and estop_ok and unplug_e2e_ok and summary["version"] == "0.4.0",
        f"curve=({l_vel},{r_vel}) estop={estop_ok} unplug={unplug_e2e_ok}")

    passed = sum(1 for r in results if r["passed"])
    failed = len(results) - passed
    return {"suite": "test_stage_a_host", "total": len(results), "passed": passed, "failed": failed, "tests": results}


if __name__ == "__main__":
    print("=== VEXBridge 0.4.0 Stage A Host & E2E Integration Tests ===")
    summary = run_all()
    print(f"Result: {summary['passed']}/{summary['total']} PASS (failed={summary['failed']})")
    raise SystemExit(0 if summary["failed"] == 0 else 1)
