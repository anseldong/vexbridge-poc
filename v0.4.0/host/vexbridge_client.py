#!/usr/bin/env python3
"""
VEXBridge 0.4.0 — Direct USB Serial Host Client (macOS)

Primary transport: Direct USB CDC-ACM User Port (higher-numbered IQ2 IOCalloutDevice)
at 115200 8N1 (IXON=0, IXOFF=0; hardware USB bulk flow control).
Never opens or touches the VEX System Communication port (lower-numbered IQ2 node).

Stage A Updates (from v0.3.1):
  - Hardened IQ2 port discovery binding VID 0x2888 / PID 0x0200 directly to its
    two IOCalloutDevice nodes in ioreg (immune to unrelated USB CDC devices).
  - Non-blocking serial TX: IXON=0/IXOFF=0, removed unbounded termios.tcdrain(),
    enforced bounded <= 50 ms select() TX deadline.
  - E-stop recovery framing: estop() and close() transmit "\\nS\\n" so a prior
    partial frame can never concatenate onto and swallow "S\\n".
  - Default CLI publishing rate lowered to 30.0 Hz (40.0 Hz hard ceiling preserved).
  - Unchanged established v0.3.1 4-command ASCII wire protocol (D, S, A, P).
"""

import argparse
import glob
import os
import re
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

IQ2_USB_VID = 10376  # 0x2888 (VEX Robotics)
IQ2_USB_PID = 512    # 0x0200 (IQ Gen 2 Brain)
DEFAULT_RATE_HZ = 30.0
MAX_RATE_HZ = 40.0
DEFAULT_TX_TIMEOUT_S = 0.050  # 50 ms bounded non-blocking write deadline


def _port_sort_key(path: str) -> tuple[int, str]:
    """Sort /dev/cu.usbmodem<N> ports numerically by trailing suffix (so 109 < 1011)."""
    m = re.search(r"(\d+)$", path)
    return (int(m.group(1)), path) if m else (0, path)


def _extract_iq2_callout_ports(ioreg_output: str) -> list[str]:
    """
    Parse `ioreg -p IOUSB -l -w 0` text and return sorted IOCalloutDevice paths
    belonging specifically to the VEX IQ2 Brain (idVendor=10376, idProduct=512).
    """
    callout_re = re.compile(r'"IOCalloutDevice"\s*=\s*"([^"]+)"')
    lines = ioreg_output.splitlines()
    blocks: list[list[str]] = []
    cur: list[str] = []
    for ln in lines:
        if "+-o " in ln and cur:
            blocks.append(cur)
            cur = [ln]
        else:
            cur.append(ln)
    if cur:
        blocks.append(cur)

    # Identify top-level indentation of any node containing IQ2 VID & PID,
    # then collect IOCalloutDevice entries from that node and its subtree.
    ports: list[str] = []
    in_iq2_subtree = False
    iq2_indent = -1
    for blk in blocks:
        header = blk[0]
        indent = header.find("+-o ")
        text = "\n".join(blk)
        if in_iq2_subtree and indent <= iq2_indent:
            in_iq2_subtree = False
            iq2_indent = -1

        has_vid = f'"idVendor" = {IQ2_USB_VID}' in text
        has_pid = f'"idProduct" = {IQ2_USB_PID}' in text
        if has_vid and has_pid:
            in_iq2_subtree = True
            iq2_indent = indent

        if in_iq2_subtree:
            for match in callout_re.findall(text):
                if match not in ports:
                    ports.append(match)

    return sorted(ports, key=_port_sort_key)


def find_iq2_user_port(
    explicit_port: Optional[str] = None,
    ioreg_output: Optional[str] = None,
) -> str:
    """
    Locate the VEX IQ 2nd Gen Brain USB User Port safely.
    On macOS, VEX IQ2 (VID 0x2888 / PID 0x0200) enumerates two CDC ports:
      - lower suffix (e.g. /dev/cu.usbmodem101): System Communication Port (DO NOT TOUCH)
      - higher suffix (e.g. /dev/cu.usbmodem103): User Port
    """
    raw_ioreg = ioreg_output
    if raw_ioreg is None:
        try:
            raw_ioreg = subprocess.check_output(
                ["ioreg", "-r", "-c", "IOUSBHostDevice", "-l", "-w", "0"],
                stderr=subprocess.DEVNULL,
                text=True,
            )
        except FileNotFoundError:
            raw_ioreg = None

    iq2_ports = _extract_iq2_callout_ports(raw_ioreg) if raw_ioreg is not None else []

    if explicit_port:
        if len(iq2_ports) >= 2 and explicit_port == iq2_ports[0]:
            raise ValueError(
                f"Refusing to open {explicit_port}: VEX IQ2 Comm port (User port is {iq2_ports[-1]})."
            )
        if not iq2_ports:
            ports = sorted(glob.glob("/dev/cu.usbmodem*"), key=_port_sort_key)
            if len(ports) >= 2 and explicit_port == ports[0]:
                raise ValueError(
                    f"Refusing to open {explicit_port}: appears to be the VEX Comm port (User port is {ports[-1]})."
                )
        if not os.path.exists(explicit_port):
            raise FileNotFoundError(f"Serial port not found: {explicit_port}")
        return explicit_port

    if raw_ioreg is not None:
        if len(iq2_ports) != 2:
            raise FileNotFoundError(
                f"Expected exactly 2 VEX IQ2 IOCalloutDevice ports (comm + user), found: {iq2_ports}"
            )
        return iq2_ports[1]

    ports = sorted(glob.glob("/dev/cu.usbmodem*"), key=_port_sort_key)
    if len(ports) < 2:
        raise FileNotFoundError(
            f"Expected 2 /dev/cu.usbmodem* ports for VEX IQ2 (comm + user), found: {ports}"
        )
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
    """Direct USB CDC-ACM serial client for the VEXBridge 0.4.0 (v0.3.1 wire-compatible) protocol."""

    def __init__(
        self,
        port: Optional[str] = None,
        baud: int = 115200,
        check_lock: bool = True,
        tx_timeout_s: float = DEFAULT_TX_TIMEOUT_S,
    ):
        self.port_path = find_iq2_user_port(port)
        self.baud = baud
        self.check_lock = check_lock
        self.tx_timeout_s = tx_timeout_s
        self.fd: Optional[int] = None
        self.rx_buf = ""
        self._pending_rx_lines: list[str] = []
        self.seq = 0
        self.events: list[str] = []

    def connect(self) -> None:
        if self.check_lock:
            check_port_uncontested(self.port_path)
        fd = os.open(self.port_path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            attrs = termios.tcgetattr(fd)
            # IXON=0, IXOFF=0: prevent a stray 0x13 (XOFF) byte from freezing host TX
            attrs[0] = termios.IGNPAR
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
        self._pending_rx_lines = []
        # Flush any partial line left on Brain stdin from a prior session
        try:
            self.send_raw("\n")
        except (TimeoutError, OSError):
            pass
        self.drain_lines(0.05)

    def close(self, send_estop: bool = True) -> None:
        if self.fd is None:
            return
        if send_estop:
            try:
                self.send_raw("\nS\n")
            except (TimeoutError, OSError):
                pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.fd = None

    def send_raw(self, text: str, tx_timeout_s: Optional[float] = None) -> float:
        """
        Write raw ASCII string to serial port within a bounded non-blocking deadline.
        Never calls blocking termios.tcdrain(). Returns host TX duration in ms.
        """
        if self.fd is None:
            raise ConnectionError("Serial port is not open.")
        timeout_s = self.tx_timeout_s if tx_timeout_s is None else tx_timeout_s
        payload = text.encode("utf-8")
        t0 = time.perf_counter()
        deadline = t0 + timeout_s
        written = 0
        while written < len(payload):
            try:
                n = os.write(self.fd, payload[written:])
                if n <= 0:
                    raise ConnectionError("Serial write returned 0 bytes (disconnected).")
                written += n
            except BlockingIOError:
                rem = deadline - time.perf_counter()
                if rem <= 0.0:
                    raise TimeoutError(
                        f"Timed out waiting for serial TX buffer after {timeout_s * 1000.0:.1f} ms."
                    )
                _, wlist, _ = select.select([], [self.fd], [], rem)
                if not wlist:
                    raise TimeoutError(
                        f"Timed out waiting for serial TX buffer after {timeout_s * 1000.0:.1f} ms."
                    )
        return (time.perf_counter() - t0) * 1000.0

    def read_lines(self, timeout: float = 0.0) -> list[str]:
        """Read complete newline-terminated lines from the Brain within timeout seconds."""
        if self.fd is None:
            raise ConnectionError("Serial port is not open.")
        pending = getattr(self, "_pending_rx_lines", None)
        if pending:
            lines = list(pending)
            pending.clear()
            return lines
        lines: list[str] = []
        deadline = time.perf_counter() + timeout
        while True:
            rem = max(0.0, deadline - time.perf_counter())
            rlist, _, _ = select.select([self.fd], [], [], rem)
            if rlist:
                try:
                    data = os.read(self.fd, 4096)
                except BlockingIOError:
                    data = None
                if data is not None:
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
        """Wait until a line starting with one of `prefixes` arrives; preserve trailing lines."""
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            rem = max(0.002, deadline - time.perf_counter())
            lines = self.read_lines(timeout=min(0.02, rem))
            t_now = time.perf_counter()
            for idx, line in enumerate(lines):
                if line.startswith(prefixes):
                    trailing = lines[idx + 1 :]
                    if trailing:
                        if not hasattr(self, "_pending_rx_lines"):
                            self._pending_rx_lines = []
                        self._pending_rx_lines.extend(trailing)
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
        """
        Send immediate emergency stop prefixed with newline (`\\nS\\n`) so any partial
        prior frame on Brain stdin is flushed before `S` is parsed.
        """
        t0 = time.perf_counter()
        tx_ms = self.send_raw("\nS\n")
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
    Simulated latest-state drive publisher (30 Hz default, 40 Hz max) with keyboard E-stop support.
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
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, handle_sig)
    if hasattr(signal, "SIGTSTP"):
        signal.signal(signal.SIGTSTP, handle_sig)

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
            except (ConnectionError, TimeoutError, OSError) as exc:
                print(f"[CLIENT] Serial connection lost: {exc}")
                break

            next_tick += period
            if next_tick < time.perf_counter():
                next_tick = time.perf_counter()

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
    parser = argparse.ArgumentParser(description="VEXBridge 0.4.0 Direct Serial Host Client")
    parser.add_argument("--port", default=None, help="Explicit user serial port (e.g. /dev/cu.usbmodem103)")
    parser.add_argument(
        "--rate",
        type=float,
        default=DEFAULT_RATE_HZ,
        help=f"Publish rate in Hz ({DEFAULT_RATE_HZ:.0f} Hz default; {MAX_RATE_HZ:.0f} Hz max)",
    )
    parser.add_argument("--duration", type=float, default=5.0, help="Run duration in seconds")
    args = parser.parse_args()
    if args.rate <= 0.0 or args.rate > MAX_RATE_HZ:
        print(f"ERROR: --rate must be in (0, {MAX_RATE_HZ}] Hz (got {args.rate})", file=sys.stderr)
        return 2
    return run_publisher_demo(args.port, args.rate, args.duration)


if __name__ == "__main__":
    raise SystemExit(main())
