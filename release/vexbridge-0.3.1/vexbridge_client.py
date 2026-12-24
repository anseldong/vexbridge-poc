#!/usr/bin/env python3
"""
VEXBridge Phase 2 — Direct USB Serial Host Client (macOS)

Primary transport: Direct USB CDC-ACM User Port (`/dev/cu.usbmodem103`) at 115200 8N1 (XON/XOFF).
Never opens or touches the VEX System Communication port (`/dev/cu.usbmodem101`).

Features:
  - Latest-state publisher at up to 40 Hz (no queuing of stale drive commands).
  - Monotonically increasing sequence numbers synced from Brain via `P\n`.
  - Explicit re-arm (`A <seq>\n`), emergency stop (`S\n`), ping (`P\n`).
  - Handles missing ACKs, serial errors, and USB disconnection cleanly.
  - Interactive keyboard E-stop (`Space` / `s` / `e` / `q` / `Ctrl-C`) in CLI mode.
  - Sends `S\n` on clean shutdown, while relying on Brain's 250 ms watchdog for abrupt failure.
"""

import argparse
import glob
import os
import select
import signal
import statistics
import subprocess
import sys
import termios
import time
import tty
from dataclasses import dataclass, field
from typing import Optional


def find_iq2_user_port(explicit_port: Optional[str] = None) -> str:
    """
    Locate the VEX IQ 2nd Gen Brain USB User Port safely.
    On macOS, VEX IQ2 (VID 0x2888 / PID 0x0200) enumerates two CDC ports:
      - lower suffix (e.g. /dev/cu.usbmodem101): System Communication Port (DO NOT TOUCH)
      - higher suffix (e.g. /dev/cu.usbmodem103): User Port
    """
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if explicit_port:
        if len(ports) >= 2 and explicit_port == ports[0]:
            raise ValueError(
                f"Refusing to open {explicit_port}: appears to be the VEX Comm port (User port is {ports[-1]})."
            )
        if not os.path.exists(explicit_port):
            raise FileNotFoundError(f"Serial port not found: {explicit_port}")
        return explicit_port

    if len(ports) < 2:
        raise FileNotFoundError(
            f"Expected 2 /dev/cu.usbmodem* ports for VEX IQ2 (comm + user), found: {ports}"
        )
    # Verify IQ2 VID/PID via ioreg when possible
    try:
        out = subprocess.check_output(
            ["ioreg", "-p", "IOUSB", "-l", "-w", "0"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        if '"idVendor" = 10376' not in out or '"idProduct" = 512' not in out:
            raise RuntimeError("VEX IQ2 Brain (VID 0x2888, PID 0x0200) not detected in IOUSB registry.")
    except FileNotFoundError:
        pass
    return ports[-1]


def check_port_uncontested(port_path: str) -> None:
    """Refuse to open the serial port if another process already holds it (or its /dev/tty.* twin)."""
    tty_twin = port_path.replace("/dev/cu.", "/dev/tty.")
    try:
        res = subprocess.run(
            ["lsof", port_path, tty_twin],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            raise RuntimeError(
                f"Serial port {port_path} is currently held by another process:\n{res.stdout.strip()}"
            )
    except FileNotFoundError:
        pass


@dataclass
class BrainStat:
    state: str
    left: int
    right: int
    last_seq: int
    accepted: int
    rejected: int
    dropped: int
    wd_trips: int
    estops: int
    stop_reason: str
    last_wd_ms: int
    bg_tick: int
    brain_ms: int
    raw: str


@dataclass
class DriveAck:
    seq: int
    state: str
    left: int
    right: int
    proc_us: int
    brain_ms: int
    tx_ms: float
    rtt_ms: float
    raw: str


@dataclass
class PublishStats:
    sent: int = 0
    acked: int = 0
    missing_acks: int = 0
    errors: int = 0
    tx_ms: list[float] = field(default_factory=list)
    rtt_ms: list[float] = field(default_factory=list)
    proc_us: list[int] = field(default_factory=list)


class VEXBridgeSerialClient:
    """Direct USB CDC-ACM serial client for the VEXBridge Phase 2 protocol."""

    def __init__(self, port: Optional[str] = None, baud: int = 115200, check_lock: bool = True):
        self.port_path = find_iq2_user_port(port)
        self.baud = baud
        self.check_lock = check_lock
        self.fd: Optional[int] = None
        self.rx_buf = ""
        self.seq = 0
        self.events: list[str] = []

    def connect(self) -> None:
        if self.check_lock:
            check_port_uncontested(self.port_path)
        fd = os.open(self.port_path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            attrs = termios.tcgetattr(fd)
            attrs[0] = termios.IGNPAR | termios.IXON | termios.IXOFF
            attrs[1] = 0
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
            attrs[3] = 0
            baud_const = getattr(termios, f"B{self.baud}")
            attrs[4] = baud_const
            attrs[5] = baud_const
            attrs[6][termios.VMIN] = 0
            attrs[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            termios.tcflush(fd, termios.TCIOFLUSH)
        except Exception:
            os.close(fd)
            raise
        self.fd = fd
        self.rx_buf = ""
        self.drain_lines(0.05)

    def close(self, send_estop: bool = True) -> None:
        if self.fd is None:
            return
        if send_estop:
            try:
                self.send_raw("S\n")
            except OSError:
                pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.fd = None

    def send_raw(self, text: str) -> float:
        """Write raw string to serial port and return host TX duration in ms."""
        if self.fd is None:
            raise ConnectionError("Serial port is not open.")
        payload = text.encode("utf-8")
        t0 = time.perf_counter()
        written = 0
        while written < len(payload):
            try:
                n = os.write(self.fd, payload[written:])
                if n <= 0:
                    raise ConnectionError("Serial write returned 0 bytes (disconnected).")
                written += n
            except BlockingIOError:
                _, wlist, _ = select.select([], [self.fd], [], 0.05)
                if not wlist:
                    raise TimeoutError("Timed out waiting for serial TX buffer.")
        termios.tcdrain(self.fd)
        return (time.perf_counter() - t0) * 1000.0

    def read_lines(self, timeout: float = 0.0) -> list[str]:
        """Read complete newline-terminated lines from the Brain within timeout seconds."""
        if self.fd is None:
            raise ConnectionError("Serial port is not open.")
        lines: list[str] = []
        deadline = time.perf_counter() + timeout
        while True:
            rem = max(0.0, deadline - time.perf_counter())
            rlist, _, _ = select.select([self.fd], [], [], rem)
            if rlist:
                try:
                    data = os.read(self.fd, 4096)
                except BlockingIOError:
                    data = b""
                if data == b"":
                    raise ConnectionError("Serial port EOF (USB disconnected).")
                self.rx_buf += data.decode("utf-8", errors="replace")
                while "\n" in self.rx_buf:
                    line, self.rx_buf = self.rx_buf.split("\n", 1)
                    s = line.strip()
                    if s:
                        if s.startswith("EVT "):
                            self.events.append(s)
                        lines.append(s)
                if lines:
                    return lines
            if time.perf_counter() >= deadline:
                return lines

    def drain_lines(self, duration: float = 0.05) -> list[str]:
        """Drain any pending lines for up to duration seconds."""
        collected: list[str] = []
        end = time.perf_counter() + duration
        while time.perf_counter() < end:
            try:
                got = self.read_lines(timeout=min(0.01, max(0.0, end - time.perf_counter())))
                collected.extend(got)
            except ConnectionError:
                break
        return collected

    def wait_for_prefix(self, prefixes: tuple[str, ...], timeout: float = 0.5) -> tuple[str, float]:
        """Wait until a line starting with one of `prefixes` arrives; return (line, arrival_perf_counter)."""
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            rem = max(0.002, deadline - time.perf_counter())
            lines = self.read_lines(timeout=min(0.02, rem))
            t_now = time.perf_counter()
            for line in lines:
                if line.startswith(prefixes):
                    return line, t_now
        raise TimeoutError(f"Timed out waiting for response starting with {prefixes}")

    def ping(self, timeout: float = 0.5) -> tuple[BrainStat, float, float]:
        """Send P\\n, parse STAT telemetry, sync host sequence floor, return (stat, tx_ms, rtt_ms)."""
        t0 = time.perf_counter()
        tx_ms = self.send_raw("P\n")
        line, t1 = self.wait_for_prefix(("STAT ",), timeout=timeout)
        rtt_ms = (t1 - t0) * 1000.0
        parts = line.split()
        if len(parts) != 14:
            raise ValueError(f"Unexpected STAT format: {line!r}")
        stat = BrainStat(
            state=parts[1],
            left=int(parts[2]),
            right=int(parts[3]),
            last_seq=int(parts[4]),
            accepted=int(parts[5]),
            rejected=int(parts[6]),
            dropped=int(parts[7]),
            wd_trips=int(parts[8]),
            estops=int(parts[9]),
            stop_reason=parts[10],
            last_wd_ms=int(parts[11]),
            bg_tick=int(parts[12]),
            brain_ms=int(parts[13]),
            raw=line,
        )
        if stat.last_seq > self.seq:
            self.seq = stat.last_seq
        return stat, tx_ms, rtt_ms

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def arm(self, seq: Optional[int] = None, timeout: float = 0.5) -> tuple[str, float, float]:
        """Send explicit re-arm command A <seq>\\n."""
        s = seq if seq is not None else self.next_seq()
        t0 = time.perf_counter()
        tx_ms = self.send_raw(f"A {s}\n")
        line, t1 = self.wait_for_prefix(("OK A ", "ERR "), timeout=timeout)
        return line, tx_ms, (t1 - t0) * 1000.0

    def estop(self, timeout: float = 0.5) -> tuple[str, float, float]:
        """Send immediate emergency stop S\\n."""
        t0 = time.perf_counter()
        tx_ms = self.send_raw("S\n")
        line, t1 = self.wait_for_prefix(("OK S ", "ERR "), timeout=timeout)
        return line, tx_ms, (t1 - t0) * 1000.0

    def send_drive(
        self,
        left_pct: int,
        right_pct: int,
        seq: Optional[int] = None,
        wait_ack: bool = True,
        timeout: float = 0.2,
    ) -> tuple[Optional[DriveAck], Optional[str], float]:
        """Send D <left> <right> <seq>\\n; optionally wait for matching OK D or ERR line."""
        s = seq if seq is not None else self.next_seq()
        t0 = time.perf_counter()
        tx_ms = self.send_raw(f"D {left_pct} {right_pct} {s}\n")
        if not wait_ack:
            return None, None, tx_ms
        deadline = t0 + timeout
        while time.perf_counter() < deadline:
            rem = max(0.002, deadline - time.perf_counter())
            lines = self.read_lines(timeout=min(0.01, rem))
            t1 = time.perf_counter()
            for line in lines:
                if line.startswith(f"OK D {s} "):
                    parts = line.split()
                    ack = DriveAck(
                        seq=int(parts[2]),
                        state=parts[3],
                        left=int(parts[4]),
                        right=int(parts[5]),
                        proc_us=int(parts[6]),
                        brain_ms=int(parts[7]),
                        tx_ms=tx_ms,
                        rtt_ms=(t1 - t0) * 1000.0,
                        raw=line,
                    )
                    return ack, None, tx_ms
                if line.startswith("ERR "):
                    return None, line, tx_ms
        return None, "TIMEOUT", tx_ms


def run_publisher_demo(port: Optional[str], rate_hz: float, duration_s: float) -> int:
    """
    Simulated latest-state drive publisher (30–40 Hz recommended, 40 Hz max) with keyboard E-stop support.
    Press Space, 's', 'e', or 'q' (or Ctrl-C) at any time for immediate E-stop.
    """
    client = VEXBridgeSerialClient(port=port)
    client.connect()
    print(f"[CLIENT] Connected to {client.port_path} at {client.baud} baud")

    stop_requested = False

    def handle_sig(_sig, _frame):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGINT, handle_sig)
    signal.signal(signal.SIGTERM, handle_sig)

    stdin_is_tty = sys.stdin.isatty()
    old_tty = None
    if stdin_is_tty:
        old_tty = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())
        print("[CLIENT] Keyboard E-stop active: press [Space], [s], [e], or [q] to E-STOP")

    stats = PublishStats()
    period = 1.0 / rate_hz

    try:
        stat, _, _ = client.ping()
        print(f"[CLIENT] Initial Brain status: {stat.raw}")
        if stat.state == "SAFE_STOP":
            resp, _, rtt = client.arm()
            print(f"[CLIENT] Explicit re-arm -> {resp} ({rtt:.2f} ms)")

        # Latest-state target (always overwrites, never queues)
        latest_left, latest_right = 0, 0
        pending_sent: dict[int, float] = {}
        t_start = time.perf_counter()
        next_tick = t_start
        step = 0

        def harvest_acks(poll_s: float = 0.0) -> None:
            lines = client.read_lines(timeout=poll_s)
            t_rx = time.perf_counter()
            for ln in lines:
                if ln.startswith("OK D "):
                    parts = ln.split()
                    sq = int(parts[2])
                    pu = int(parts[6])
                    t0_s = pending_sent.pop(sq, None)
                    if t0_s is not None:
                        stats.acked += 1
                        stats.rtt_ms.append((t_rx - t0_s) * 1000.0)
                        stats.proc_us.append(pu)
                elif ln.startswith("ERR "):
                    stats.errors += 1
                    print(f"[CLIENT] Brain rejected command: {ln}")

        while not stop_requested and (time.perf_counter() - t_start) < duration_s:
            # Non-blocking keyboard E-stop check
            if stdin_is_tty:
                rlist, _, _ = select.select([sys.stdin], [], [], 0.0)
                if rlist:
                    ch = sys.stdin.read(1)
                    if ch in (" ", "s", "S", "e", "E", "q", "Q", "\x1b"):
                        resp, _, rtt = client.estop()
                        print(f"\n[CLIENT] KEYBOARD E-STOP -> {resp} ({rtt:.2f} ms)")
                        stop_requested = True
                        break

            now = time.perf_counter()
            if now < next_tick:
                try:
                    harvest_acks(min(0.002, next_tick - now))
                except (ConnectionError, OSError) as exc:
                    print(f"[CLIENT] Serial connection lost: {exc}")
                    break
                continue

            # Update latest simulated joystick setpoint (smooth triangle wave in [-60, 60])
            step += 1
            phase = (step % 40) - 20
            latest_left = int(phase * 3)
            latest_right = int(-phase * 3)

            stats.sent += 1
            try:
                sq = client.next_seq()
                t_send = time.perf_counter()
                tx_ms = client.send_raw(f"D {latest_left} {latest_right} {sq}\n")
                pending_sent[sq] = t_send
                stats.tx_ms.append(tx_ms)
                harvest_acks(0.0)
            except (ConnectionError, OSError) as exc:
                print(f"[CLIENT] Serial connection lost: {exc}")
                break

            next_tick += period
            # Drop missed schedule slots (latest-state semantics; never burst-catch-up)
            if next_tick < time.perf_counter():
                next_tick = time.perf_counter()

        # Drain trailing ACKs briefly
        drain_end = time.perf_counter() + 0.12
        while pending_sent and time.perf_counter() < drain_end:
            try:
                harvest_acks(0.005)
            except (ConnectionError, OSError):
                break
        stats.missing_acks = len(pending_sent)

        wall = time.perf_counter() - t_start
        print(
            f"\n[CLIENT] Published {stats.sent} cmds in {wall:.2f} s "
            f"({stats.sent / max(wall, 1e-6):.1f} Hz): "
            f"acked={stats.acked}, missing={stats.missing_acks}, errors={stats.errors}"
        )
        if stats.rtt_ms:
            print(
                f"[CLIENT] TX mean={statistics.mean(stats.tx_ms):.3f} ms | "
                f"Brain proc mean={statistics.mean(stats.proc_us):.1f} us | "
                f"RTT min={min(stats.rtt_ms):.2f}, med={statistics.median(stats.rtt_ms):.2f}, "
                f"mean={statistics.mean(stats.rtt_ms):.2f}, max={max(stats.rtt_ms):.2f} ms"
            )
        return 0
    finally:
        if old_tty is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_tty)
        client.close(send_estop=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="VEXBridge Phase 2 Direct Serial Host Client")
    parser.add_argument("--port", default=None, help="Explicit user serial port (e.g. /dev/cu.usbmodem103)")
    parser.add_argument("--rate", type=float, default=40.0, help="Publish rate in Hz (30-40 recommended; 40 Hz max)")
    parser.add_argument("--duration", type=float, default=5.0, help="Run duration in seconds")
    args = parser.parse_args()
    return run_publisher_demo(args.port, args.rate, args.duration)


if __name__ == "__main__":
    raise SystemExit(main())
