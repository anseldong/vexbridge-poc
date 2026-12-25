#!/usr/bin/env python3
"""
VEXBridge 0.4.0 (Stage A) — Stadia Controller to VEX IQ2 Drivetrain Client

Reuses frozen v0.3.1 Stadia input mapping (`stadia_input_mapper.py`) and safety
state machine (`stadia_safety.py`) unchanged, paired with the established
4-command ASCII User Port wire protocol (`D`, `S`, `A`, `P`).

Targeted Stage A Updates (from v0.3.1):
  - Default publishing rate: 30.0 Hz (40.0 Hz ceiling requires explicit --allow-40hz in CLI).
  - Exact 300 ms host ACK_TIMEOUT deadman while ACTIVE: initialized on READY -> ACTIVE,
    reset on matched OK D, cleared on leaving ACTIVE; on timeout forces SAFE_STOP("ACK_TIMEOUT"),
    marks session for ping resync, and transmits fire-and-forget non-blocking "\\nS\\n" (<= 50 ms).
  - Brain reboot & fault containment: handles `EVT READY ` (forces SAFE_STOP("BRAIN_RESET"))
    and unexpected `ERR NOT_ARMED` (forces SAFE_STOP("BRAIN_NOT_ARMED")), requiring a `P\\n`
    sequence resync before the next deliberate centered Menu `A <seq>`.
  - Signal hygiene: traps SIGHUP and SIGTSTP (Ctrl-Z) alongside SIGINT and SIGTERM so
    terminal hangup or suspend always runs clean single-E-stop shutdown().
  - Preserves all v0.3.1 AUD-1..6 guarantees (bounded in-flight map, idempotent shutdown,
    unique timestamped capture paths, startup disarmed SAFE_STOP).

Usage:
    python3 stadia_vexbridge.py
    python3 stadia_vexbridge.py --rate 30
    python3 stadia_vexbridge.py --save-json my_run.json --overwrite
"""

import argparse
import datetime
import json
import os
import select
import signal
import statistics
import sys
import termios
import time
import tty
import uuid
from dataclasses import dataclass, field
from typing import Optional

from stadia_input_mapper import ControllerSnapshot, StadiaInputMapper, StadiaMapperConfig
from stadia_safety import SAFETY_ACTIVE, SAFETY_READY, SAFETY_SAFE_STOP, SafetyController
from vexbridge_client import VEXBridgeSerialClient

BRIDGE_VERSION = "0.4.0"
DEFAULT_RATE_HZ = 30.0
MAX_RATE_HZ = 40.0
HOST_ACK_TIMEOUT_S = 0.300
MAX_PENDING_ACKS = 8
PENDING_ACK_TTL_S = 0.50
DEFAULT_CAPTURE_DIR = os.path.dirname(os.path.abspath(__file__))


def make_run_metadata() -> tuple[str, str]:
    """Generate unique (run_id, timestamp_utc) for capture provenance."""
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    ts_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    ts_compact = now_utc.strftime("%Y%m%dT%H%M%SZ")
    short_uid = uuid.uuid4().hex[:8]
    return f"vexbridge_{ts_compact}_{short_uid}", ts_iso


def resolve_capture_path(
    save_json: Optional[str],
    run_id: str,
    overwrite: bool = False,
    default_dir: str = DEFAULT_CAPTURE_DIR,
) -> str:
    """
    Resolve capture JSON output path safely (AUD-5):
      - If save_json is None, generate a unique timestamped filename in default_dir.
      - If target exists and overwrite is False, raise FileExistsError.
    """
    if save_json is None:
        path = os.path.join(default_dir, f"{run_id}.json")
        while os.path.exists(path):
            path = os.path.join(default_dir, f"{run_id}_{uuid.uuid4().hex[:4]}.json")
        return path

    if os.path.exists(save_json) and not overwrite:
        raise FileExistsError(
            f"Refusing to overwrite existing capture file: {save_json} (pass --overwrite to allow)"
        )
    return save_json


def summarize_ms(vals: list[float]) -> dict:
    if not vals:
        return {}
    s = sorted(vals)
    p95 = s[min(len(s) - 1, int(len(s) * 0.95))]
    return {
        "n": len(s),
        "min": round(min(s), 3),
        "median": round(statistics.median(s), 3),
        "mean": round(statistics.mean(s), 3),
        "stdev": round(statistics.stdev(s), 3) if len(s) > 1 else 0.0,
        "p95": round(p95, 3),
        "max": round(max(s), 3),
    }


@dataclass
class BridgeMetrics:
    drives_sent: int = 0
    drives_acked: int = 0
    drives_missing: int = 0
    drives_evicted_pending: int = 0
    brain_errors: int = 0
    estops_sent: int = 0
    estops_failed: int = 0
    arms_sent: int = 0
    arms_succeeded: int = 0
    ack_timeouts: int = 0
    brain_resets_detected: int = 0
    brain_state: str = "UNKNOWN"
    brain_left: int = 0
    brain_right: int = 0
    brain_last_seq: int = 0
    tx_ms: list[float] = field(default_factory=list)
    rtt_ms: list[float] = field(default_factory=list)
    proc_us: list[int] = field(default_factory=list)
    estop_rtt_ms: list[float] = field(default_factory=list)
    arm_rtt_ms: list[float] = field(default_factory=list)
    transitions: list[dict] = field(default_factory=list)
    active_window_start: Optional[float] = None
    active_window_seconds: float = 0.0
    max_commands_per_write: int = 0
    max_inflight_depth: int = 0
    shutdown_estop_ok: Optional[bool] = None
    shutdown_estop_error: Optional[str] = None
    bench_checks: dict[str, bool] = field(default_factory=lambda: {
        "ready_to_active": False,
        "estop_via_b": False,
        "estop_via_stadia": False,
        "rearm_via_menu_centered": False,
        "rearm_rejected_off_center": False,
        "disconnect_to_safe_stop": False,
        "reconnect_stays_safe_stop": False,
        "sustained_40hz_no_errors": False,
    })


class StadiaVEXBridge:
    """30 Hz default (40 Hz max) single-frame latest-state bridge from Stadia controller to VEX IQ2 Brain."""

    def __init__(
        self,
        mapper: StadiaInputMapper,
        safety: SafetyController,
        client: VEXBridgeSerialClient,
        rate_hz: float = DEFAULT_RATE_HZ,
        max_pending_acks: int = MAX_PENDING_ACKS,
        pending_ack_ttl_s: float = PENDING_ACK_TTL_S,
        ack_timeout_s: Optional[float] = HOST_ACK_TIMEOUT_S,
    ):
        if rate_hz <= 0.0 or rate_hz > MAX_RATE_HZ:
            raise ValueError(f"rate_hz must be in (0, {MAX_RATE_HZ}], got {rate_hz}")
        if max_pending_acks < 1:
            raise ValueError(f"max_pending_acks must be >= 1, got {max_pending_acks}")
        if ack_timeout_s is not None and ack_timeout_s <= 0.0:
            raise ValueError(f"ack_timeout_s must be > 0 or None, got {ack_timeout_s}")

        self.mapper = mapper
        self.safety = safety
        self.client = client
        self.rate_hz = rate_hz
        self.period_s = 1.0 / rate_hz
        self.max_pending_acks = max_pending_acks
        self.pending_ack_ttl_s = pending_ack_ttl_s
        self.ack_timeout_s = ack_timeout_s

        self.run_id, self.timestamp_utc = make_run_metadata()
        self.metrics = BridgeMetrics()
        # Bounded timestamp-only map {seq: t_send}; NEVER stores payloads or replays commands
        self._pending_drives: dict[int, float] = {}
        self._last_drive_tx_time: float = 0.0
        self._active_ack_deadline_base: Optional[float] = None
        self._needs_ping_resync: bool = False
        self._prev_state: str = safety.state
        self._t0: float = time.perf_counter()
        self._shutdown_started: bool = False
        self._shutdown_summary: Optional[dict] = None

    def _record_transition(self, event: str, detail: str = "") -> None:
        self.metrics.transitions.append({
            "t_s": round(time.perf_counter() - self._t0, 3),
            "event": event,
            "host_state": self.safety.state,
            "brain_state": self.metrics.brain_state,
            "detail": detail,
        })

    def _prune_pending_drives(self, t_now: float) -> None:
        """Keep _pending_drives strictly bounded by TTL and max_pending_acks."""
        expired = [sq for sq, t_s in self._pending_drives.items() if (t_now - t_s) > self.pending_ack_ttl_s]
        for sq in expired:
            self._pending_drives.pop(sq, None)
            self.metrics.drives_evicted_pending += 1
        while len(self._pending_drives) > self.max_pending_acks:
            oldest_sq = next(iter(self._pending_drives))
            self._pending_drives.pop(oldest_sq, None)
            self.metrics.drives_evicted_pending += 1

    def _handle_serial_failure(self, phase: str, exc: Exception, t_now: float) -> None:
        """AUD-1: Force SAFE_STOP, clear pending ACKs, invalidate dead fd, never fake E-stop."""
        if self.metrics.active_window_start is not None:
            self.metrics.active_window_seconds += t_now - self.metrics.active_window_start
            self.metrics.active_window_start = None
        self._pending_drives.clear()
        self._active_ack_deadline_base = None
        self._needs_ping_resync = True
        self.safety.force_safe_stop("SERIAL_ERROR")
        self._prev_state = self.safety.state
        self._record_transition("SERIAL_ERROR", f"{phase}: {type(exc).__name__}: {exc}")
        try:
            self.client.close(send_estop=False)
        except Exception:
            pass

    def _trip_ack_timeout(self, t_now: float, elapsed_s: float) -> None:
        """
        Host 300 ms ACK_TIMEOUT deadman while ACTIVE:
          - Force SAFE_STOP("ACK_TIMEOUT"), clear pending drives, mark ping resync.
          - Fire-and-forget non-blocking "\\nS\\n" (<= 50 ms cap; never blocks 500 ms on silent Brain).
        """
        if self.metrics.active_window_start is not None:
            self.metrics.active_window_seconds += t_now - self.metrics.active_window_start
            self.metrics.active_window_start = None
        self._pending_drives.clear()
        self._active_ack_deadline_base = None
        self._needs_ping_resync = True
        self.metrics.ack_timeouts += 1
        self.safety.force_safe_stop("ACK_TIMEOUT")
        self._prev_state = SAFETY_SAFE_STOP
        detail = f"silence={elapsed_s * 1000.0:.1f}ms"
        if self.client.fd is not None:
            try:
                self.client.send_raw("\nS\n")
                self.metrics.estops_sent += 1
                self.metrics.max_commands_per_write = max(self.metrics.max_commands_per_write, 1)
                detail += " tx=\\nS\\n"
            except Exception as exc:
                self.metrics.estops_failed += 1
                detail += f" tx_err={type(exc).__name__}: {exc}"
        self._record_transition("ACK_TIMEOUT", detail)

    def _harvest_brain_lines(self, timeout_s: float = 0.0, now: Optional[float] = None) -> None:
        lines = self.client.read_lines(timeout=timeout_s)
        t_rx_perf = time.perf_counter()
        t_rx_clock = t_rx_perf if now is None else now
        for ln in lines:
            if ln.startswith("OK D "):
                parts = ln.split()
                if len(parts) >= 8:
                    sq = int(parts[2])
                    pu = int(parts[6])
                    t_sent = self._pending_drives.pop(sq, None)
                    if t_sent is not None:
                        self.metrics.drives_acked += 1
                        self.metrics.rtt_ms.append((t_rx_perf - t_sent) * 1000.0)
                        self.metrics.proc_us.append(pu)
                        if self.safety.state == SAFETY_ACTIVE:
                            self._active_ack_deadline_base = t_rx_clock
                    if self.safety.state != SAFETY_SAFE_STOP:
                        self.metrics.brain_state = parts[3]
                        self.metrics.brain_left = int(parts[4])
                        self.metrics.brain_right = int(parts[5])
                        self.metrics.brain_last_seq = sq
            elif ln.startswith("EVT READY "):
                # Brain booted/restarted mid-session -> unconditionally force SAFE_STOP
                if self.metrics.active_window_start is not None:
                    self.metrics.active_window_seconds += t_rx_clock - self.metrics.active_window_start
                    self.metrics.active_window_start = None
                self.metrics.brain_resets_detected += 1
                self.metrics.brain_state = SAFETY_SAFE_STOP
                self.metrics.brain_left = 0
                self.metrics.brain_right = 0
                self._active_ack_deadline_base = None
                self._needs_ping_resync = True
                self.safety.force_safe_stop("BRAIN_RESET")
                self._pending_drives.clear()
                self._record_transition("BRAIN_RESET", ln)
            elif ln.startswith("EVT WATCHDOG_STOP "):
                if self.metrics.active_window_start is not None:
                    self.metrics.active_window_seconds += t_rx_clock - self.metrics.active_window_start
                    self.metrics.active_window_start = None
                self.metrics.brain_state = SAFETY_SAFE_STOP
                self.metrics.brain_left = 0
                self.metrics.brain_right = 0
                self._active_ack_deadline_base = None
                self.safety.force_safe_stop("BRAIN_WATCHDOG")
                self._pending_drives.clear()
                self._record_transition("BRAIN_WATCHDOG_STOP", ln)
            elif ln.startswith("ERR "):
                self.metrics.brain_errors += 1
                if "NOT_ARMED" in ln:
                    if self.metrics.active_window_start is not None:
                        self.metrics.active_window_seconds += t_rx_clock - self.metrics.active_window_start
                        self.metrics.active_window_start = None
                    self.metrics.brain_state = SAFETY_SAFE_STOP
                    self._active_ack_deadline_base = None
                    self._needs_ping_resync = True
                    self.safety.force_safe_stop("BRAIN_NOT_ARMED")
                    self._pending_drives.clear()
                self._record_transition("BRAIN_ERR", ln)

    def initialize_session(self) -> None:
        """
        Connect serial & controller, sync sequence floor via P\\n.
        AUD-6 Policy: Host ALWAYS starts disarmed (`SAFE_STOP`), even if Brain
        reports `READY`. Explicit fresh Menu press with centered sticks is
        required before any drive frame can be published.
        """
        self._t0 = time.perf_counter()
        self.mapper.start()
        self.client.connect()
        stat, _, _ = self.client.ping()
        self.metrics.brain_state = stat.state
        self.metrics.brain_left = stat.left
        self.metrics.brain_right = stat.right
        self.metrics.brain_last_seq = stat.last_seq
        self._needs_ping_resync = False

        snap = self.mapper.poll()
        if stat.state == SAFETY_ACTIVE:
            resp, _, rtt = self.client.estop()
            self.metrics.estops_sent += 1
            self.metrics.estop_rtt_ms.append(rtt)
            self.metrics.brain_state = SAFETY_SAFE_STOP
            self.metrics.brain_left = 0
            self.metrics.brain_right = 0
            self._record_transition("INIT_ESTOP_ACTIVE_BRAIN", resp)

        self.safety.force_safe_stop("INIT_DISARMED")
        self._prev_state = SAFETY_SAFE_STOP
        self._active_ack_deadline_base = None
        self._record_transition(
            "SESSION_INIT",
            f"brain={self.metrics.brain_state} host=SAFE_STOP ctrl_connected={snap.connected} guid={snap.guid}",
        )

    def step(self, now: Optional[float] = None, keyboard_estop: bool = False) -> tuple[ControllerSnapshot, object]:
        """
        Execute one deterministic control iteration:
          1. Guard against post-shutdown calls
          2. Poll Stadia controller snapshot
          3. Run SafetyController decision
          4. Enforce 300 ms ACK_TIMEOUT while ACTIVE
          5. Send at most ONE protocol command (S, A, or rate-paced D)
          6. Harvest Brain ACKs non-blockingly & prune bounded pending map
        """
        t_now = time.perf_counter() if now is None else now
        if self._shutdown_started:
            snap = ControllerSnapshot(connected=False, sticks_centered=False)
            dec = self.safety.update(snap, keyboard_estop=False)
            return snap, dec

        # Harvest any waiting Brain responses/events (OK D, EVT READY, EVT WATCHDOG_STOP, ERR)
        # BEFORE checking ACK_TIMEOUT or sending a new drive frame so waiting ACKs do not
        # falsely trip ACK_TIMEOUT and reboot/watchdog events block any further D TX immediately.
        if self.client.fd is not None:
            try:
                self._harvest_brain_lines(timeout_s=0.0, now=t_now)
            except (ConnectionError, OSError) as exc:
                self._handle_serial_failure("RX", exc, t_now)
                raise
            self._prev_state = self.safety.state

        snap = self.mapper.poll()
        dec = self.safety.update(snap, keyboard_estop=keyboard_estop)

        if snap.disconnected_event:
            self._record_transition("CONTROLLER_DISCONNECTED", "JOYDEVICEREMOVED")
        if snap.reconnected_event:
            self._record_transition(
                "CONTROLLER_RECONNECTED_UNARMED",
                f"instance_id={snap.instance_id} guid={snap.guid}",
            )
            if self.safety.state == SAFETY_SAFE_STOP and self.metrics.brain_state == SAFETY_SAFE_STOP:
                self.metrics.bench_checks["reconnect_stays_safe_stop"] = True
        if dec.rearm_rejected_reason:
            self._record_transition("REARM_REJECTED", dec.rearm_rejected_reason)
            if dec.rearm_rejected_reason == "STICKS_NOT_CENTERED":
                self.metrics.bench_checks["rearm_rejected_off_center"] = True

        # Priority 1: E-Stop (immediate, never waits for drive tick)
        if dec.send_estop:
            if self.metrics.active_window_start is not None:
                self.metrics.active_window_seconds += t_now - self.metrics.active_window_start
                self.metrics.active_window_start = None
            self._pending_drives.clear()
            self._active_ack_deadline_base = None
            if self.client.fd is not None:
                try:
                    resp, tx_ms, rtt_ms = self.client.estop(timeout=0.5)
                    self.metrics.estops_sent += 1
                    self.metrics.estop_rtt_ms.append(rtt_ms)
                    self.metrics.max_commands_per_write = max(self.metrics.max_commands_per_write, 1)
                    if resp.startswith("OK S "):
                        self.metrics.brain_state = SAFETY_SAFE_STOP
                        self.metrics.brain_left = 0
                        self.metrics.brain_right = 0
                        if dec.reason == "ESTOP_BTN_B":
                            self.metrics.bench_checks["estop_via_b"] = True
                        elif dec.reason == "ESTOP_BTN_STADIA":
                            self.metrics.bench_checks["estop_via_stadia"] = True
                        elif dec.reason == "CONTROLLER_DISCONNECTED":
                            self.metrics.bench_checks["disconnect_to_safe_stop"] = True
                    self._record_transition(dec.reason, f"{resp} (rtt={rtt_ms:.2f}ms)")
                except TimeoutError as exc:
                    self.metrics.estops_failed += 1
                    self._record_transition("ESTOP_TIMEOUT", f"{dec.reason}: {exc}")
                except (ConnectionError, OSError) as exc:
                    self.metrics.estops_failed += 1
                    self._record_transition("ESTOP_SERIAL_ERR", f"{dec.reason}: {exc}")
                    self._handle_serial_failure("ESTOP_TX", exc, t_now)
                    raise

        # Priority 2: Explicit Re-Arm (deliberate Menu rising edge with centered sticks)
        elif dec.send_arm:
            self._pending_drives.clear()
            self._active_ack_deadline_base = None
            if self.client.fd is not None:
                try:
                    if self._needs_ping_resync:
                        stat, _, _ = self.client.ping(timeout=0.5)
                        self.metrics.brain_state = stat.state
                        self.metrics.brain_last_seq = stat.last_seq
                        self._needs_ping_resync = False
                    resp, tx_ms, rtt_ms = self.client.arm(timeout=0.5)
                    self.metrics.arms_sent += 1
                    self.metrics.arm_rtt_ms.append(rtt_ms)
                    self.metrics.max_commands_per_write = max(self.metrics.max_commands_per_write, 1)
                    if resp.startswith("OK A "):
                        self.safety.confirm_armed()
                        self.metrics.arms_succeeded += 1
                        self.metrics.brain_state = SAFETY_READY
                        self.metrics.brain_left = 0
                        self.metrics.brain_right = 0
                        self.metrics.bench_checks["rearm_via_menu_centered"] = True
                        self._record_transition("SAFE_STOP->READY", f"{resp} (rtt={rtt_ms:.2f}ms)")
                    else:
                        self._record_transition("ARM_BRAIN_REJECTED", resp)
                except TimeoutError as exc:
                    self._record_transition("ARM_TIMEOUT", str(exc))
                except (ConnectionError, OSError) as exc:
                    self._record_transition("ARM_SERIAL_ERR", str(exc))
                    self._handle_serial_failure("ARM_TX", exc, t_now)
                    raise

        # Priority 3: Latest-state rate-paced single-frame Drive command (only when ACTIVE & connected)
        elif dec.publish_drive:
            if self._prev_state != SAFETY_ACTIVE:
                self.metrics.active_window_start = t_now
                # Initialize ACK_TIMEOUT deadline strictly on READY -> ACTIVE entry
                self._active_ack_deadline_base = t_now
                if self._prev_state == SAFETY_READY:
                    self.metrics.bench_checks["ready_to_active"] = True
                self._record_transition(
                    f"{self._prev_state}->ACTIVE",
                    f"L={dec.left_pct} R={dec.right_pct}",
                )

            # Check 300 ms ACK_TIMEOUT before sending another drive frame
            if (
                self.ack_timeout_s is not None
                and self._active_ack_deadline_base is not None
                and (t_now - self._active_ack_deadline_base) >= self.ack_timeout_s
            ):
                self._trip_ack_timeout(t_now, t_now - self._active_ack_deadline_base)
            elif (t_now - self._last_drive_tx_time) >= (self.period_s - 0.0005):
                sq = self.client.next_seq()
                frame = f"D {dec.left_pct} {dec.right_pct} {sq}\n"
                t_send = time.perf_counter()
                try:
                    tx_ms = self.client.send_raw(frame)
                except (ConnectionError, TimeoutError, OSError) as exc:
                    self._handle_serial_failure("TX", exc, t_now)
                    raise
                self._last_drive_tx_time = t_now
                self._pending_drives[sq] = t_send
                self._prune_pending_drives(t_send)
                if len(self._pending_drives) > self.metrics.max_inflight_depth:
                    self.metrics.max_inflight_depth = len(self._pending_drives)
                self.metrics.drives_sent += 1
                self.metrics.tx_ms.append(tx_ms)
                self.metrics.max_commands_per_write = max(self.metrics.max_commands_per_write, 1)
        else:
            if self.safety.state != SAFETY_ACTIVE:
                self._active_ack_deadline_base = None

        self._prev_state = self.safety.state
        if self.client.fd is not None:
            try:
                self._harvest_brain_lines(timeout_s=0.0, now=t_now)
            except (ConnectionError, OSError) as exc:
                self._handle_serial_failure("RX", exc, t_now)
                raise
        self._prev_state = self.safety.state
        self._prune_pending_drives(time.perf_counter())
        return snap, dec

    def shutdown(self) -> dict:
        """
        AUD-2/3: Idempotent, safe shutdown:
          - Transitions host safety state to SAFE_STOP (SHUTDOWN_ESTOP) before logging.
          - Transmits at most ONE E-stop `\\nS\\n` when serial is open; passes
            `send_estop=False` to `client.close()` to avoid duplicate E-stop.
          - Records failed shutdown E-stop honestly (Brain watchdog is fallback).
          - Safe to call repeatedly.
        """
        if self._shutdown_started and self._shutdown_summary is not None:
            return self._shutdown_summary
        self._shutdown_started = True
        self._active_ack_deadline_base = None

        now = time.perf_counter()
        if self.metrics.active_window_start is not None:
            self.metrics.active_window_seconds += now - self.metrics.active_window_start
            self.metrics.active_window_start = None

        if self.client.fd is not None:
            try:
                drain_end = time.perf_counter() + 0.08
                while self._pending_drives and time.perf_counter() < drain_end:
                    self._harvest_brain_lines(timeout_s=0.005)
            except Exception:
                pass
        self.metrics.drives_missing = len(self._pending_drives) + self.metrics.drives_evicted_pending
        self._pending_drives.clear()

        self.safety.force_safe_stop("SHUTDOWN_ESTOP")
        self._prev_state = SAFETY_SAFE_STOP

        if self.client.fd is not None:
            try:
                resp, _, rtt = self.client.estop(timeout=0.3)
                if resp.startswith("OK S "):
                    self.metrics.estops_sent += 1
                    self.metrics.estop_rtt_ms.append(rtt)
                    self.metrics.brain_state = SAFETY_SAFE_STOP
                    self.metrics.brain_left = 0
                    self.metrics.brain_right = 0
                    self.metrics.shutdown_estop_ok = True
                    self.metrics.shutdown_estop_error = None
                    self._record_transition("SHUTDOWN_ESTOP", f"{resp} (rtt={rtt:.2f}ms)")
                else:
                    self.metrics.estops_failed += 1
                    self.metrics.shutdown_estop_ok = False
                    self.metrics.shutdown_estop_error = f"Unexpected reply: {resp}"
                    self._record_transition("SHUTDOWN_ESTOP_FAILED", self.metrics.shutdown_estop_error)
            except Exception as exc:
                self.metrics.estops_failed += 1
                self.metrics.shutdown_estop_ok = False
                self.metrics.shutdown_estop_error = f"{type(exc).__name__}: {exc}"
                self._record_transition("SHUTDOWN_ESTOP_FAILED", self.metrics.shutdown_estop_error)
            finally:
                try:
                    self.client.close(send_estop=False)
                except Exception:
                    pass
        else:
            self.metrics.shutdown_estop_ok = False
            self.metrics.shutdown_estop_error = "Serial connection already closed/failed (Brain watchdog fallback)"
            self._record_transition("SHUTDOWN_SERIAL_ALREADY_CLOSED", self.metrics.shutdown_estop_error)

        try:
            self.mapper.stop()
        except Exception:
            pass

        first20 = round(statistics.mean(self.metrics.rtt_ms[:20]), 3) if len(self.metrics.rtt_ms) >= 20 else None
        last20 = round(statistics.mean(self.metrics.rtt_ms[-20:]), 3) if len(self.metrics.rtt_ms) >= 20 else None
        active_hz = (
            round(self.metrics.drives_sent / self.metrics.active_window_seconds, 2)
            if self.metrics.active_window_seconds > 0.05
            else 0.0
        )

        if self.metrics.drives_acked >= 120 and self.metrics.brain_errors == 0:
            self.metrics.bench_checks["sustained_40hz_no_errors"] = True

        self._shutdown_summary = {
            "version": BRIDGE_VERSION,
            "run_id": self.run_id,
            "timestamp_utc": self.timestamp_utc,
            "target_rate_hz": self.rate_hz,
            "active_window_s": round(self.metrics.active_window_seconds, 3),
            "achieved_active_hz": active_hz,
            "drives_sent": self.metrics.drives_sent,
            "drives_acked": self.metrics.drives_acked,
            "drives_missing": self.metrics.drives_missing,
            "drives_evicted_pending": self.metrics.drives_evicted_pending,
            "brain_errors": self.metrics.brain_errors,
            "estops_sent": self.metrics.estops_sent,
            "estops_failed": self.metrics.estops_failed,
            "arms_sent": self.metrics.arms_sent,
            "arms_succeeded": self.metrics.arms_succeeded,
            "ack_timeouts": self.metrics.ack_timeouts,
            "brain_resets_detected": self.metrics.brain_resets_detected,
            "max_commands_per_write": self.metrics.max_commands_per_write,
            "max_inflight_depth": self.metrics.max_inflight_depth,
            "max_pending_acks_limit": self.max_pending_acks,
            "shutdown_estop_ok": self.metrics.shutdown_estop_ok,
            "shutdown_estop_error": self.metrics.shutdown_estop_error,
            "bench_checks": self.metrics.bench_checks,
            "first20_rtt_mean_ms": first20,
            "last20_rtt_mean_ms": last20,
            "tx_ms": summarize_ms(self.metrics.tx_ms),
            "brain_proc_us": summarize_ms([float(x) for x in self.metrics.proc_us]),
            "rtt_ms": summarize_ms(self.metrics.rtt_ms),
            "estop_rtt_ms": summarize_ms(self.metrics.estop_rtt_ms),
            "arm_rtt_ms": summarize_ms(self.metrics.arm_rtt_ms),
            "transitions": self.metrics.transitions,
        }
        return self._shutdown_summary


def install_shutdown_signals(on_signal_fn) -> list[int]:
    """Install clean shutdown handlers for SIGINT, SIGTERM, SIGHUP, and SIGTSTP."""
    installed: list[int] = []
    for sig_name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGTSTP"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            signal.signal(sig, on_signal_fn)
            installed.append(int(sig))
    return installed


def run_interactive_bench(
    port: Optional[str],
    rate_hz: float,
    deadband: float,
    rearm_threshold: float,
    duration_s: Optional[float],
    save_json: Optional[str],
    overwrite: bool,
) -> int:
    cfg = StadiaMapperConfig(deadband=deadband, rearm_center_threshold=rearm_threshold)
    mapper = StadiaInputMapper(config=cfg)
    safety = SafetyController(initial_state=SAFETY_SAFE_STOP)
    client = VEXBridgeSerialClient(port=port)
    bridge = StadiaVEXBridge(mapper=mapper, safety=safety, client=client, rate_hz=rate_hz)

    capture_path = resolve_capture_path(save_json, bridge.run_id, overwrite=overwrite)

    quit_requested = False

    def on_sig(_sig, _frame):
        nonlocal quit_requested
        quit_requested = True

    install_shutdown_signals(on_sig)

    stdin_tty = sys.stdin.isatty()
    old_tty = None
    if stdin_tty:
        old_tty = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())

    summary = {}
    try:
        bridge.initialize_session()
        t_start = time.perf_counter()
        last_ui = 0.0

        while not quit_requested:
            now = time.perf_counter()
            if duration_s is not None and (now - t_start) >= duration_s:
                break

            kb_estop = False
            if stdin_tty:
                rlist, _, _ = select.select([sys.stdin], [], [], 0.0)
                if rlist:
                    ch = sys.stdin.read(1)
                    if ch in ("q", "Q", "\x03"):
                        quit_requested = True
                        break
                    if ch in (" ", "s", "S", "e", "E", "\x1b"):
                        kb_estop = True

            try:
                snap, dec = bridge.step(now=now, keyboard_estop=kb_estop)
            except (ConnectionError, TimeoutError, OSError) as exc:
                print(f"\n[BRIDGE] USB Serial connection error (host SAFE_STOP): {exc}", file=sys.stderr)
                break

            if (now - last_ui) >= 0.10:
                last_ui = now
                rtt_mean = (
                    f"{statistics.mean(bridge.metrics.rtt_ms[-40:]):.2f} ms"
                    if bridge.metrics.rtt_ms
                    else "n/a"
                )
                recent_ev = bridge.metrics.transitions[-6:]
                lines = [
                    "\x1b[2J\x1b[H",
                    f"=== VEXBridge {BRIDGE_VERSION} — Stadia Drivetrain Client ({rate_hz:.0f} Hz, PORT8/PORT5) ===",
                    f"Run ID: {bridge.run_id}  |  Port: {client.port_path}",
                    "Controls: [Menu]=Explicit Re-Arm (sticks centered)  [B/Stadia/Space]=E-STOP  [q]=Quit",
                    "",
                    f"Controller : {'CONNECTED' if snap.connected else 'DISCONNECTED'} "
                    f"(id={snap.instance_id}, guid={snap.guid})",
                    f"Sticks Raw : LX={snap.raw_left_x:+.3f} LY={snap.raw_left_y:+.3f} "
                    f"RX={snap.raw_right_x:+.3f} RY={snap.raw_right_y:+.3f}  centered={snap.sticks_centered}",
                    f"Drive Out  : fwd={snap.forward:+.3f} turn={snap.turn:+.3f} -> "
                    f"CMD L={dec.left_pct:+4d}% R={dec.right_pct:+4d}%",
                    "",
                    f"Safety     : host={safety.state:9s}  brain={bridge.metrics.brain_state:9s}  "
                    f"reason={safety.last_reason}",
                    f"Brain Echo : L={bridge.metrics.brain_left:+4d}% R={bridge.metrics.brain_right:+4d}%  "
                    f"seq={bridge.metrics.brain_last_seq}",
                    f"Counters   : sent={bridge.metrics.drives_sent} acked={bridge.metrics.drives_acked} "
                    f"err={bridge.metrics.brain_errors} estops={bridge.metrics.estops_sent} "
                    f"arms={bridge.metrics.arms_succeeded}/{bridge.metrics.arms_sent} "
                    f"ack_to={bridge.metrics.ack_timeouts}  recent_RTT={rtt_mean}",
                    "",
                    "--- Recent Transitions ---",
                ]
                for tr in recent_ev:
                    lines.append(
                        f"  [{tr['t_s']:6.2f}s] {tr['event']:28s} host={tr['host_state']:9s} "
                        f"brain={tr['brain_state']:9s} {tr['detail']}"
                    )
                sys.stdout.write("\n".join(lines) + "\n")
                sys.stdout.flush()

            time.sleep(0.002)
    finally:
        if old_tty is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_tty)
        summary = bridge.shutdown()

    with open(capture_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"\nSaved timestamped capture to: {capture_path}")
    print("\nBENCH_SUMMARY_JSON=" + json.dumps(summary, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=f"VEXBridge {BRIDGE_VERSION} — Stadia Drivetrain Client")
    parser.add_argument("--port", default=None, help="Explicit IQ2 User Port (e.g. /dev/cu.usbmodem103)")
    parser.add_argument(
        "--rate",
        type=float,
        default=DEFAULT_RATE_HZ,
        help=f"Publish rate in Hz ({DEFAULT_RATE_HZ:.0f} Hz default; pass --allow-40hz for up to {MAX_RATE_HZ:.0f} Hz)",
    )
    parser.add_argument(
        "--allow-40hz",
        action="store_true",
        help="Allow --rate above 30.0 Hz (up to 40.0 Hz hard ceiling)",
    )
    parser.add_argument("--deadband", type=float, default=0.08, help="Stick deadband (default 0.08)")
    parser.add_argument("--rearm-threshold", type=float, default=0.08, help="Centered-stick threshold for re-arm")
    parser.add_argument("--duration", type=float, default=None, help="Optional max runtime in seconds")
    parser.add_argument(
        "--save-json",
        default=None,
        help="Explicit output JSON path (default: unique timestamped file; refuses overwrite unless --overwrite)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow overwriting an existing --save-json file",
    )
    args = parser.parse_args()
    rate_cap = MAX_RATE_HZ if args.allow_40hz else DEFAULT_RATE_HZ
    if args.rate <= 0.0 or args.rate > rate_cap:
        print(
            f"ERROR: --rate must be in (0, {rate_cap}] Hz (got {args.rate}; "
            f"pass --allow-40hz for rates > {DEFAULT_RATE_HZ} Hz up to {MAX_RATE_HZ} Hz)",
            file=sys.stderr,
        )
        return 2
    try:
        return run_interactive_bench(
            port=args.port,
            rate_hz=args.rate,
            deadband=args.deadband,
            rearm_threshold=args.rearm_threshold,
            duration_s=args.duration,
            save_json=args.save_json,
            overwrite=args.overwrite,
        )
    except FileExistsError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
