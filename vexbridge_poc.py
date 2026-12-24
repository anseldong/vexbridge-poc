#!/usr/bin/env python3
"""
VEXBridge Phase 1 Hardware Communication Proof of Concept (macOS)

Demonstrates programmatically executing Python function calls on a running
VEX IQ 2nd Generation Brain over BOTH discovered transports:

  1. WebSocket mode (`--mode ws`, default):
     Connects to the VEX VS Code Extension's built-in WebSocket server
     (`vexrobotics.vexcode.WebsocketServer.Enable = Enable`, bound to 127.0.0.1:7071).
     Auto-discovers the VS Code extension host `instanceId` via `/query`, then
     opens the two-way user-port pipe at `/device?id=<instanceId>`.

  2. Direct USB Serial mode (`--mode serial`):
     Opens the Brain's USB CDC-ACM User Port directly (`/dev/cu.usbmodem*`) at
     115200 8N1 with XON/XOFF flow control (matching the VEX extension's
     internal `serialport` configuration), bypassing VS Code completely.
     Requires VS Code's `EnableUserTerminal` to be Disabled (or VS Code closed).

Metrics measured per request:
  - tx_ms:  Host-side transmission latency (time for ws.send() or os.write() + tcdrain())
  - rtt_ms: Full request-response round-trip latency until Brain ACK line is received

Usage:
    python3 vexbridge_poc.py --mode ws --discover-only
    python3 vexbridge_poc.py --mode ws --benchmark 25
    python3 vexbridge_poc.py --mode serial --port /dev/cu.usbmodem103 --benchmark 25
"""

import argparse
import asyncio
import glob
import json
import os
import re
import select
import statistics
import sys
import termios
import time
from dataclasses import dataclass
from typing import Optional

ACK_RE = re.compile(r"VEXBRIDGE_ACK\s+(\d+)\s+(\d+)\s+(\d+)\s+(\S+)")


@dataclass
class CallResult:
    seq: int
    ok: bool
    tx_ms: float
    rtt_ms: float
    call_count: Optional[int] = None
    bg_tick: Optional[int] = None
    label: Optional[str] = None
    error: Optional[str] = None


def parse_ack(buf: str, expected_seq: int) -> Optional[tuple[int, int, str]]:
    """Return (call_count, bg_tick, label) if full ACK line for expected_seq is in buf."""
    for line in buf.splitlines():
        m = ACK_RE.search(line)
        if m and int(m.group(1)) == expected_seq:
            return int(m.group(2)), int(m.group(3)), m.group(4)
    return None


def summarize_results(tag: str, results: list[CallResult], wall_s: float) -> dict:
    ok_results = [r for r in results if r.ok]
    failed = [r for r in results if not r.ok]
    rtts = [r.rtt_ms for r in ok_results]
    txs = [r.tx_ms for r in ok_results]
    ticks = [r.bg_tick for r in ok_results if r.bg_tick is not None]
    counts = [r.call_count for r in ok_results if r.call_count is not None]

    def stats(vals: list[float]) -> dict:
        if not vals:
            return {}
        s = sorted(vals)
        p95_idx = min(len(s) - 1, int(len(s) * 0.95))
        return {
            "min_ms": round(min(s), 3),
            "median_ms": round(statistics.median(s), 3),
            "mean_ms": round(statistics.mean(s), 3),
            "stdev_ms": round(statistics.stdev(s), 3) if len(s) > 1 else 0.0,
            "p95_ms": round(s[p95_idx], 3),
            "max_ms": round(max(s), 3),
        }

    rtt_stats = stats(rtts)
    tx_stats = stats(txs)
    rate_hz = len(ok_results) / wall_s if wall_s > 0 else 0.0

    summary = {
        "transport": tag,
        "total_requests": len(results),
        "succeeded": len(ok_results),
        "failed": len(failed),
        "wall_seconds": round(wall_s, 3),
        "achieved_hz": round(rate_hz, 2),
        "tx_latency": tx_stats,
        "rtt_latency": rtt_stats,
        "call_count_start": counts[0] if counts else None,
        "call_count_end": counts[-1] if counts else None,
        "bg_tick_start": ticks[0] if ticks else None,
        "bg_tick_end": ticks[-1] if ticks else None,
        "bg_heartbeat_advanced": (ticks[-1] > ticks[0]) if len(ticks) >= 2 else False,
    }

    print(f"\n[{tag}] === Benchmark Summary ({len(ok_results)}/{len(results)} succeeded, {len(failed)} failed) ===")
    print(f"[{tag}] Wall time: {wall_s:.3f} s  |  Achieved sequential rate: {rate_hz:.2f} req/s")
    if tx_stats:
        print(
            f"[{tag}] TX latency  : "
            f"min={tx_stats['min_ms']:.3f} ms, median={tx_stats['median_ms']:.3f} ms, "
            f"mean={tx_stats['mean_ms']:.3f} ms, stdev={tx_stats['stdev_ms']:.3f} ms, "
            f"p95={tx_stats['p95_ms']:.3f} ms, max={tx_stats['max_ms']:.3f} ms"
        )
    if rtt_stats:
        print(
            f"[{tag}] Full RTT    : "
            f"min={rtt_stats['min_ms']:.3f} ms, median={rtt_stats['median_ms']:.3f} ms, "
            f"mean={rtt_stats['mean_ms']:.3f} ms, stdev={rtt_stats['stdev_ms']:.3f} ms, "
            f"p95={rtt_stats['p95_ms']:.3f} ms, max={rtt_stats['max_ms']:.3f} ms"
        )
    if ticks:
        print(
            f"[{tag}] Brain state : call_count {counts[0]} -> {counts[-1]}, "
            f"bg_tick {ticks[0]} -> {ticks[-1]} (heartbeat active: {summary['bg_heartbeat_advanced']})"
        )
    return summary


# ---------------------------------------------------------------------------
# Transport 1: VEX VS Code Extension Built-in WebSocket Bridge
# ---------------------------------------------------------------------------

async def discover_vscode_instance_id(host: str, port: int, timeout: float = 3.0) -> tuple[str, dict]:
    """Query the VEX extension WebSocket server for the active VS Code instanceId."""
    import websockets

    query_url = f"ws://{host}:{port}/vexrobotics.vexcode/query"
    async with websockets.connect(query_url, open_timeout=timeout) as ws:
        await ws.send(json.dumps({"command": "Selected Device"}))
        raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
        resp = json.loads(raw)
        result = resp.get("result") or {}
        instance_id = result.get("instanceId")
        if not instance_id:
            raise RuntimeError(
                f"No selected VEX device reported by VS Code WebSocket server: {resp}"
            )
        print(
            f"[WS] Discovered device: {result.get('platform')} {result.get('device')} "
            f"(bootMode={result.get('bootMode')}, vid={result.get('vid')}, "
            f"pid={result.get('pid')}, instanceId={instance_id})"
        )
        return str(instance_id), result


async def run_ws_poc(
    host: str,
    port: int,
    instance_id: Optional[str],
    benchmark_n: int,
    discover_only: bool,
    heartbeat_wait_s: float,
    timeout: float,
) -> int:
    import websockets

    if not instance_id:
        instance_id, _ = await discover_vscode_instance_id(host, port)

    device_url = f"ws://{host}:{port}/vexrobotics.vexcode/device?id={instance_id}"
    print(f"[WS] Connecting to {device_url} ...")

    async with websockets.connect(device_url, open_timeout=3.0) as ws:
        print("[WS] Connected to Brain user-port pipe!")
        if discover_only:
            return 0

        async def drain(duration: float = 0.15) -> str:
            out = ""
            end = time.perf_counter() + duration
            while time.perf_counter() < end:
                try:
                    chunk = await asyncio.wait_for(ws.recv(), timeout=max(0.01, end - time.perf_counter()))
                    out += chunk.decode("utf-8", errors="replace") if isinstance(chunk, bytes) else chunk
                except asyncio.TimeoutError:
                    break
            return out

        async def call_test_ping(seq: int, label: str) -> CallResult:
            expr = f'test_ping({seq}, "{label}")\r\n'
            t0 = time.perf_counter()
            await ws.send(expr)
            t_tx = time.perf_counter()
            tx_ms = (t_tx - t0) * 1000.0

            buf = ""
            deadline = t0 + timeout
            while time.perf_counter() < deadline:
                rem = max(0.01, deadline - time.perf_counter())
                try:
                    chunk = await asyncio.wait_for(ws.recv(), timeout=rem)
                except asyncio.TimeoutError:
                    break
                if isinstance(chunk, bytes):
                    chunk = chunk.decode("utf-8", errors="replace")
                buf += chunk
                if "\n" in buf:
                    parsed = parse_ack(buf, seq)
                    if parsed is not None:
                        rtt_ms = (time.perf_counter() - t0) * 1000.0
                        cc, bt, lbl = parsed
                        return CallResult(seq=seq, ok=True, tx_ms=tx_ms, rtt_ms=rtt_ms, call_count=cc, bg_tick=bt, label=lbl)
            return CallResult(
                seq=seq,
                ok=False,
                tx_ms=tx_ms,
                rtt_ms=(time.perf_counter() - t0) * 1000.0,
                error=f"Timeout waiting for ACK {seq}; received={buf!r}",
            )

        # Drain any stale banner/output and send bare CR to ensure clean REPL prompt
        await ws.send("\r\n")
        await drain(0.2)

        # Phase 1B: Two distinct parameterized calls without restarting Brain program
        r1 = await call_test_ping(1, "hello")
        if not r1.ok:
            print(f"[WS] Call 1 FAILED: {r1.error}", file=sys.stderr)
            return 1
        print(
            f"[WS] Call 1 OK: seq={r1.seq}, call_count={r1.call_count}, bg_tick={r1.bg_tick}, "
            f"label={r1.label} (tx={r1.tx_ms:.3f} ms, rtt={r1.rtt_ms:.3f} ms)"
        )

        if heartbeat_wait_s > 0:
            await asyncio.sleep(heartbeat_wait_s)

        r2 = await call_test_ping(2, "second")
        if not r2.ok:
            print(f"[WS] Call 2 FAILED: {r2.error}", file=sys.stderr)
            return 1
        print(
            f"[WS] Call 2 OK: seq={r2.seq}, call_count={r2.call_count}, bg_tick={r2.bg_tick}, "
            f"label={r2.label} (tx={r2.tx_ms:.3f} ms, rtt={r2.rtt_ms:.3f} ms)"
        )
        print(
            f"[WS] Heartbeat verification between Call 1 & Call 2: "
            f"bg_tick {r1.bg_tick} -> {r2.bg_tick} "
            f"({'ACTIVE' if (r2.bg_tick or 0) > (r1.bg_tick or 0) else 'NOT ADVANCED'})"
        )

        # Phase 1C: Sequential latency benchmark
        if benchmark_n > 0:
            bench_results: list[CallResult] = []
            t_wall0 = time.perf_counter()
            for i in range(1, benchmark_n + 1):
                seq = 100 + i
                res = await call_test_ping(seq, "bench")
                bench_results.append(res)
                if not res.ok:
                    print(f"[WS] Bench #{i} (seq={seq}) FAILED: {res.error}", file=sys.stderr)
            wall_s = time.perf_counter() - t_wall0
            summary = summarize_results("WS", bench_results, wall_s)
            print("[WS] JSON_SUMMARY=" + json.dumps(summary))
            if summary["failed"] > 0:
                return 1
        return 0


# ---------------------------------------------------------------------------
# Transport 2: Direct USB CDC-ACM Serial Port (Zero external deps on macOS)
# ---------------------------------------------------------------------------

def autodetect_iq2_user_port() -> str:
    """Find candidate macOS /dev/cu.usbmodem* ports (IQ2 exposes two: comm=lower, user=higher)."""
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if not ports:
        raise FileNotFoundError("No /dev/cu.usbmodem* devices found. Is the VEX IQ2 Brain connected?")
    return ports[-1]


def open_serial_posix(port: str, baud: int = 115200) -> int:
    """Open a macOS USB CDC serial port at 115200 8N1 with XON/XOFF using stdlib termios."""
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = termios.IGNPAR | termios.IXON | termios.IXOFF
    attrs[1] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0
    baud_const = getattr(termios, f"B{baud}")
    attrs[4] = baud_const
    attrs[5] = baud_const
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def run_serial_poc(
    port: Optional[str],
    benchmark_n: int,
    heartbeat_wait_s: float,
    timeout: float,
) -> int:
    port_path = port or autodetect_iq2_user_port()
    print(f"[SERIAL] Opening {port_path} at 115200 8N1 (XON/XOFF)...")
    fd = open_serial_posix(port_path, 115200)
    try:
        def drain(duration: float = 0.15) -> str:
            out = ""
            end = time.perf_counter() + duration
            while time.perf_counter() < end:
                rem = max(0.01, end - time.perf_counter())
                rlist, _, _ = select.select([fd], [], [], rem)
                if rlist:
                    data = os.read(fd, 4096)
                    if data:
                        out += data.decode("utf-8", errors="replace")
            return out

        def call_test_ping(seq: int, label: str) -> CallResult:
            payload = f'test_ping({seq}, "{label}")\r\n'.encode("utf-8")
            t0 = time.perf_counter()
            written = 0
            while written < len(payload):
                written += os.write(fd, payload[written:])
            termios.tcdrain(fd)
            t_tx = time.perf_counter()
            tx_ms = (t_tx - t0) * 1000.0

            buf = ""
            deadline = t0 + timeout
            while time.perf_counter() < deadline:
                rem = max(0.01, deadline - time.perf_counter())
                rlist, _, _ = select.select([fd], [], [], rem)
                if rlist:
                    data = os.read(fd, 4096)
                    if data:
                        buf += data.decode("utf-8", errors="replace")
                        if "\n" in buf:
                            parsed = parse_ack(buf, seq)
                            if parsed is not None:
                                rtt_ms = (time.perf_counter() - t0) * 1000.0
                                cc, bt, lbl = parsed
                                return CallResult(
                                    seq=seq, ok=True, tx_ms=tx_ms, rtt_ms=rtt_ms,
                                    call_count=cc, bg_tick=bt, label=lbl,
                                )
            return CallResult(
                seq=seq,
                ok=False,
                tx_ms=tx_ms,
                rtt_ms=(time.perf_counter() - t0) * 1000.0,
                error=f"Timeout waiting for ACK {seq}; received={buf!r}",
            )

        # Sync prompt and drain any leftover bytes
        os.write(fd, b"\r\n")
        drain(0.2)

        r1 = call_test_ping(1, "hello")
        if not r1.ok:
            print(f"[SERIAL] Call 1 FAILED: {r1.error}", file=sys.stderr)
            return 1
        print(
            f"[SERIAL] Call 1 OK: seq={r1.seq}, call_count={r1.call_count}, bg_tick={r1.bg_tick}, "
            f"label={r1.label} (tx={r1.tx_ms:.3f} ms, rtt={r1.rtt_ms:.3f} ms)"
        )

        if heartbeat_wait_s > 0:
            time.sleep(heartbeat_wait_s)

        r2 = call_test_ping(2, "second")
        if not r2.ok:
            print(f"[SERIAL] Call 2 FAILED: {r2.error}", file=sys.stderr)
            return 1
        print(
            f"[SERIAL] Call 2 OK: seq={r2.seq}, call_count={r2.call_count}, bg_tick={r2.bg_tick}, "
            f"label={r2.label} (tx={r2.tx_ms:.3f} ms, rtt={r2.rtt_ms:.3f} ms)"
        )
        print(
            f"[SERIAL] Heartbeat verification between Call 1 & Call 2: "
            f"bg_tick {r1.bg_tick} -> {r2.bg_tick} "
            f"({'ACTIVE' if (r2.bg_tick or 0) > (r1.bg_tick or 0) else 'NOT ADVANCED'})"
        )

        if benchmark_n > 0:
            bench_results: list[CallResult] = []
            t_wall0 = time.perf_counter()
            for i in range(1, benchmark_n + 1):
                seq = 200 + i
                res = call_test_ping(seq, "bench")
                bench_results.append(res)
                if not res.ok:
                    print(f"[SERIAL] Bench #{i} (seq={seq}) FAILED: {res.error}", file=sys.stderr)
            wall_s = time.perf_counter() - t_wall0
            summary = summarize_results("SERIAL", bench_results, wall_s)
            print("[SERIAL] JSON_SUMMARY=" + json.dumps(summary))
            if summary["failed"] > 0:
                return 1
        return 0
    finally:
        os.close(fd)


def main() -> int:
    parser = argparse.ArgumentParser(description="VEXBridge IQ2 Phase 1 Communication PoC")
    parser.add_argument(
        "--mode",
        choices=["ws", "serial"],
        default="ws",
        help="Transport: 'ws' (VS Code extension WebSocket) or 'serial' (direct USB CDC)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="WebSocket host (default: 127.0.0.1)")
    parser.add_argument("--port-ws", type=int, default=7071, help="WebSocket port (default: 7071)")
    parser.add_argument("--instance-id", default=None, help="Override VS Code extension host PID")
    parser.add_argument("--port", default=None, help="Serial device path (e.g. /dev/cu.usbmodem103)")
    parser.add_argument(
        "--discover-only",
        action="store_true",
        help="(WS mode) Only verify discovery and device pipe connection",
    )
    parser.add_argument(
        "--heartbeat-wait",
        type=float,
        default=0.6,
        help="Seconds to wait between Call 1 and Call 2 to verify background heartbeat progression",
    )
    parser.add_argument("--timeout", type=float, default=2.0, help="Per-call ACK timeout in seconds")
    parser.add_argument(
        "--benchmark",
        type=int,
        default=0,
        help="Run N sequential round-trip calls after the 2-call PoC to measure latency",
    )
    args = parser.parse_args()

    try:
        if args.mode == "ws":
            return asyncio.run(
                run_ws_poc(
                    args.host,
                    args.port_ws,
                    args.instance_id,
                    args.benchmark,
                    args.discover_only,
                    args.heartbeat_wait,
                    args.timeout,
                )
            )
        else:
            return run_serial_poc(args.port, args.benchmark, args.heartbeat_wait, args.timeout)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
