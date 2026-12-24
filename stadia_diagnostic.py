#!/usr/bin/env python3
"""
VEXBridge Phase 3A — Google Stadia Controller Diagnostic Utility (macOS / pygame 2.6.1)

Standalone controller characterization tool. Does NOT touch serial ports or send
any commands to the VEX IQ Brain.

Features:
  - Enumerates all connected pygame joystick devices (tracks by SDL instance_id,
    never assumes device index 0; supports multiple simultaneous controllers).
  - Records device name, GUID, instance_id, axis/button/hat counts, power level.
  - Live ANSI terminal interface (`--mode live`, default) displaying:
      * Every analog axis continuously with bar graph, raw value, and min/max
      * Real-time button press/release events and currently held buttons
      * Trigger resting vs active values and stick drift telemetry
      * Live JOYDEVICEREMOVED / JOYDEVICEADDED disconnect & reconnect detection
  - Resting baseline & drift sampler (`--mode rest --duration 3.0`):
      * Samples all axes at 100 Hz while hands-off to measure center values,
        resting trigger values, and peak-to-peak stick drift.
  - Guided physical mapping capture (`--mode capture --duration 45`):
      * Logs every significant axis excursion (with sign/direction), every
        button press/release, and any disconnect/reconnect event with timestamps.
  - Interactive one-by-one mapping wizard (`--mode wizard`):
      * Prompts for each physical Stadia control and outputs verified JSON mapping.

Usage:
    python3 stadia_diagnostic.py                       # Live terminal dashboard
    python3 stadia_diagnostic.py --mode rest           # 3s resting drift & trigger check
    python3 stadia_diagnostic.py --mode capture        # Record live inputs / unplug-replug
    python3 stadia_diagnostic.py --mode wizard         # Guided per-control mapping
"""

import argparse
import json
import os
import select
import statistics
import sys
import termios
import time
import tty
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

# Allow pygame to read joystick events even when terminal/no SDL window has focus
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pygame  # noqa: E402


@dataclass
class ControllerState:
    instance_id: int
    device_index: int
    name: str
    guid: str
    num_axes: int
    num_buttons: int
    num_hats: int
    power_level: str
    joystick: pygame.joystick.Joystick
    axes: list[float] = field(default_factory=list)
    axis_min: list[float] = field(default_factory=list)
    axis_max: list[float] = field(default_factory=list)
    axis_rest: list[float] = field(default_factory=list)
    buttons: list[int] = field(default_factory=list)
    hats: list[tuple[int, int]] = field(default_factory=list)
    connected_at: float = field(default_factory=time.time)

    def refresh(self) -> None:
        self.axes = [self.joystick.get_axis(i) for i in range(self.num_axes)]
        for i, val in enumerate(self.axes):
            if val < self.axis_min[i]:
                self.axis_min[i] = val
            if val > self.axis_max[i]:
                self.axis_max[i] = val
        self.buttons = [self.joystick.get_button(i) for i in range(self.num_buttons)]
        self.hats = [self.joystick.get_hat(i) for i in range(self.num_hats)]

    def metadata_dict(self) -> dict:
        return {
            "instance_id": self.instance_id,
            "device_index": self.device_index,
            "name": self.name,
            "guid": self.guid,
            "num_axes": self.num_axes,
            "num_buttons": self.num_buttons,
            "num_hats": self.num_hats,
            "power_level": self.power_level,
        }


class ControllerRegistry:
    """Manages zero, one, or many connected pygame joysticks keyed by SDL instance_id."""

    def __init__(self, filter_name: Optional[str] = None, filter_guid: Optional[str] = None):
        self.filter_name = filter_name.lower() if filter_name else None
        self.filter_guid = filter_guid.lower() if filter_guid else None
        self.controllers: dict[int, ControllerState] = {}
        self.event_log: deque[str] = deque(maxlen=18)

    def _matches_filter(self, name: str, guid: str) -> bool:
        if self.filter_name and self.filter_name not in name.lower():
            return False
        if self.filter_guid and self.filter_guid != guid.lower():
            return False
        return True

    def add_device(self, device_index: int) -> Optional[ControllerState]:
        joy = pygame.joystick.Joystick(device_index)
        joy.init()
        iid = joy.get_instance_id()
        if iid in self.controllers:
            return self.controllers[iid]
        name = joy.get_name()
        guid = joy.get_guid()
        if not self._matches_filter(name, guid):
            return None
        num_axes = joy.get_numaxes()
        num_buttons = joy.get_numbuttons()
        num_hats = joy.get_numhats()
        try:
            power = joy.get_power_level()
        except Exception:
            power = "unknown"

        axes = [joy.get_axis(i) for i in range(num_axes)]
        cs = ControllerState(
            instance_id=iid,
            device_index=device_index,
            name=name,
            guid=guid,
            num_axes=num_axes,
            num_buttons=num_buttons,
            num_hats=num_hats,
            power_level=str(power),
            joystick=joy,
            axes=list(axes),
            axis_min=list(axes),
            axis_max=list(axes),
            axis_rest=list(axes),
            buttons=[joy.get_button(i) for i in range(num_buttons)],
            hats=[joy.get_hat(i) for i in range(num_hats)],
        )
        self.controllers[iid] = cs
        ts = time.strftime("%H:%M:%S")
        self.event_log.append(
            f"[{ts}] CONNECTED id={iid} idx={device_index} '{name}' (axes={num_axes}, btns={num_buttons}, hats={num_hats})"
        )
        return cs

    def remove_device(self, instance_id: int) -> Optional[ControllerState]:
        cs = self.controllers.pop(instance_id, None)
        ts = time.strftime("%H:%M:%S")
        if cs is not None:
            try:
                cs.joystick.quit()
            except Exception:
                pass
            self.event_log.append(f"[{ts}] DISCONNECTED id={instance_id} '{cs.name}'")
        else:
            self.event_log.append(f"[{ts}] DISCONNECTED id={instance_id}")
        return cs

    def scan_initial(self) -> list[ControllerState]:
        found = []
        for idx in range(pygame.joystick.get_count()):
            cs = self.add_device(idx)
            if cs is not None:
                found.append(cs)
        return found

    def pump_events(self) -> list[pygame.event.Event]:
        events = pygame.event.get()
        ts = time.strftime("%H:%M:%S")
        for ev in events:
            if ev.type == pygame.JOYDEVICEADDED:
                self.add_device(ev.device_index)
            elif ev.type == pygame.JOYDEVICEREMOVED:
                self.remove_device(ev.instance_id)
            elif ev.type == pygame.JOYBUTTONDOWN:
                cs = self.controllers.get(ev.instance_id)
                cname = cs.name if cs else f"id={ev.instance_id}"
                self.event_log.append(f"[{ts}] BTN DOWN  id={ev.instance_id} btn={ev.button:2d} ({cname})")
            elif ev.type == pygame.JOYBUTTONUP:
                cs = self.controllers.get(ev.instance_id)
                cname = cs.name if cs else f"id={ev.instance_id}"
                self.event_log.append(f"[{ts}] BTN UP    id={ev.instance_id} btn={ev.button:2d} ({cname})")
            elif ev.type == pygame.JOYHATMOTION:
                self.event_log.append(f"[{ts}] HAT       id={ev.instance_id} hat={ev.hat} val={ev.value}")
        for cs in list(self.controllers.values()):
            try:
                cs.refresh()
            except pygame.error:
                pass
        return events


def format_axis_bar(val: float, width: int = 24) -> str:
    """Render a [-1.0, +1.0] ASCII bar centered at 0.0."""
    clamped = max(-1.0, min(1.0, val))
    mid = width // 2
    pos = int(round((clamped + 1.0) / 2.0 * width))
    pos = max(0, min(width, pos))
    chars = [" "] * (width + 1)
    chars[mid] = "|"
    if pos > mid:
        for i in range(mid + 1, pos + 1):
            chars[i] = "#"
    elif pos < mid:
        for i in range(pos, mid):
            chars[i] = "#"
    chars[pos] = "*"
    return "[" + "".join(chars) + "]"


def classify_resting_axis(mean_val: float) -> str:
    if abs(mean_val) < 0.20:
        return "centered_stick (~0.0)"
    if mean_val <= -0.80:
        return "trigger_rest_neg1 (~-1.0)"
    if mean_val >= 0.80:
        return "trigger_rest_pos1 (~+1.0)"
    return f"unusual_rest ({mean_val:+.3f})"


# ---------------------------------------------------------------------------
# Mode 1: Resting Baseline & Drift Characterization
# ---------------------------------------------------------------------------

def run_rest_mode(reg: ControllerRegistry, duration_s: float) -> int:
    reg.scan_initial()
    if not reg.controllers:
        print("No matching controllers connected.")
        return 1

    print(f"=== Phase 3A Resting Baseline & Drift Sampling ({duration_s:.1f} s, 100 Hz) ===")
    print("Keep hands OFF all sticks, triggers, and buttons...")

    samples: dict[int, list[list[float]]] = {
        iid: [[] for _ in range(cs.num_axes)] for iid, cs in reg.controllers.items()
    }
    btn_samples: dict[int, list[int]] = {
        iid: [0] * cs.num_buttons for iid, cs in reg.controllers.items()
    }

    t0 = time.perf_counter()
    n_ticks = 0
    while (time.perf_counter() - t0) < duration_s:
        reg.pump_events()
        for iid, cs in reg.controllers.items():
            if iid not in samples:
                continue
            for a_idx, val in enumerate(cs.axes):
                samples[iid][a_idx].append(val)
            for b_idx, bval in enumerate(cs.buttons):
                if bval:
                    btn_samples[iid][b_idx] += 1
        n_ticks += 1
        time.sleep(0.01)

    report = {"mode": "rest", "duration_s": duration_s, "ticks": n_ticks, "controllers": []}
    for iid, cs in reg.controllers.items():
        ctrl_out = cs.metadata_dict()
        axes_report = []
        print(f"\nController id={iid} (idx={cs.device_index}): {cs.name}")
        print(f"  GUID={cs.guid} | axes={cs.num_axes}, buttons={cs.num_buttons}, hats={cs.num_hats}, power={cs.power_level}")
        print(f"  {'Axis':>4}  {'Min':>9}  {'Mean':>9}  {'Max':>9}  {'P2P Drift':>9}  {'StdDev':>9}  Classification")
        for a_idx in range(cs.num_axes):
            vals = samples[iid][a_idx]
            mn = min(vals)
            mx = max(vals)
            mean = statistics.mean(vals)
            sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
            p2p = mx - mn
            kind = classify_resting_axis(mean)
            axes_report.append({
                "axis": a_idx,
                "min": round(mn, 5),
                "mean": round(mean, 5),
                "max": round(mx, 5),
                "p2p_drift": round(p2p, 5),
                "stdev": round(sd, 5),
                "classification": kind,
            })
            print(f"  {a_idx:4d}  {mn:+9.5f}  {mean:+9.5f}  {mx:+9.5f}  {p2p:9.5f}  {sd:9.5f}  {kind}")

        stuck_btns = [b for b, cnt in enumerate(btn_samples[iid]) if cnt > 0]
        print(f"  Buttons pressed at rest: {stuck_btns if stuck_btns else 'None (all 0)'}")
        ctrl_out["axes_rest"] = axes_report
        ctrl_out["buttons_pressed_at_rest"] = stuck_btns
        report["controllers"].append(ctrl_out)

    print("\nREST_JSON=" + json.dumps(report))
    return 0


# ---------------------------------------------------------------------------
# Mode 2: Live Terminal Dashboard
# ---------------------------------------------------------------------------

def run_live_mode(reg: ControllerRegistry) -> int:
    reg.scan_initial()
    stdin_tty = sys.stdin.isatty()
    old_tty = None
    if stdin_tty:
        old_tty = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())

    try:
        while True:
            if stdin_tty:
                rlist, _, _ = select.select([sys.stdin], [], [], 0.0)
                if rlist:
                    ch = sys.stdin.read(1)
                    if ch in ("q", "Q", "\x03"):
                        break
                    if ch in ("r", "R"):
                        for cs in reg.controllers.values():
                            cs.axis_min = list(cs.axes)
                            cs.axis_max = list(cs.axes)
                            cs.axis_rest = list(cs.axes)
                        reg.event_log.append(f"[{time.strftime('%H:%M:%S')}] Reset axis min/max/rest baselines")

            reg.pump_events()

            lines = [
                "\x1b[2J\x1b[H",
                "=== VEXBridge Phase 3A — Controller Live Diagnostic (pygame "
                + pygame.version.ver
                + ") ===",
                f"Connected controllers: {len(reg.controllers)}   |   [r] reset min/max   [q / Ctrl-C] quit",
                "",
            ]

            if not reg.controllers:
                lines.append("  (No controllers connected — plug in or pair controller; hot-plug detection active)")
            else:
                for iid, cs in sorted(reg.controllers.items()):
                    held = [str(i) for i, b in enumerate(cs.buttons) if b]
                    lines.append(
                        f"Controller [instance_id={iid}, idx={cs.device_index}]: {cs.name}"
                    )
                    lines.append(
                        f"  GUID: {cs.guid}  |  axes={cs.num_axes}  buttons={cs.num_buttons}  hats={cs.num_hats}  power={cs.power_level}"
                    )
                    for a_idx, val in enumerate(cs.axes):
                        delta = val - cs.axis_rest[a_idx]
                        bar = format_axis_bar(val, 24)
                        lines.append(
                            f"  Axis {a_idx}: {bar}  val={val:+7.4f}  rest={cs.axis_rest[a_idx]:+7.4f}  "
                            f"Δ={delta:+7.4f}  range=[{cs.axis_min[a_idx]:+6.3f}, {cs.axis_max[a_idx]:+6.3f}]"
                        )
                    lines.append(f"  Held buttons ({len(held)}): {', '.join(held) if held else 'none'}")
                    if cs.num_hats > 0:
                        lines.append(f"  Hats: {cs.hats}")
                    lines.append("")

            lines.append("--- Recent Events ---")
            if not reg.event_log:
                lines.append("  (waiting for input or connect/disconnect events...)")
            else:
                for entry in reg.event_log:
                    lines.append("  " + entry)

            sys.stdout.write("\n".join(lines) + "\n")
            sys.stdout.flush()
            time.sleep(0.05)  # 20 Hz UI refresh
    except KeyboardInterrupt:
        pass
    finally:
        if old_tty is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_tty)
    return 0


# ---------------------------------------------------------------------------
# Mode 3: Structured Event & Disconnect Capture (non-ANSI, log-friendly)
# ---------------------------------------------------------------------------

def run_capture_mode(reg: ControllerRegistry, duration_s: float, axis_threshold: float) -> int:
    reg.scan_initial()
    print(f"=== Phase 3A Event Capture ({duration_s:.1f} s) ===", flush=True)
    for iid, cs in reg.controllers.items():
        print(f"INIT_CTRL id={iid} idx={cs.device_index} name={cs.name!r} guid={cs.guid!r} axes={cs.num_axes} btns={cs.num_buttons} hats={cs.num_hats}", flush=True)
        print("INIT_REST " + " ".join(f"a{i}={v:+.4f}" for i, v in enumerate(cs.axes)), flush=True)

    # Track active axis excursion state to avoid flooding stdout
    active_dir: dict[tuple[int, int], int] = {}
    records: list[dict] = []
    t0 = time.perf_counter()

    try:
        while (time.perf_counter() - t0) < duration_s:
            events = reg.pump_events()
            dt = round(time.perf_counter() - t0, 3)

            for ev in events:
                if ev.type == pygame.JOYDEVICEADDED:
                    cs = reg.controllers.get(ev.instance_id) or next(
                        (c for c in reg.controllers.values() if c.device_index == ev.device_index), None
                    )
                    rec = {"t": dt, "type": "CONNECTED", "device_index": ev.device_index, "instance_id": cs.instance_id if cs else None, "name": cs.name if cs else None}
                    records.append(rec)
                    print(f"[{dt:6.2f}s] CONNECTED idx={ev.device_index} id={rec['instance_id']} name={rec['name']!r}", flush=True)
                elif ev.type == pygame.JOYDEVICEREMOVED:
                    rec = {"t": dt, "type": "DISCONNECTED", "instance_id": ev.instance_id}
                    records.append(rec)
                    print(f"[{dt:6.2f}s] DISCONNECTED id={ev.instance_id}", flush=True)
                elif ev.type == pygame.JOYBUTTONDOWN:
                    rec = {"t": dt, "type": "BTN_DOWN", "instance_id": ev.instance_id, "button": ev.button}
                    records.append(rec)
                    print(f"[{dt:6.2f}s] BTN_DOWN id={ev.instance_id} button={ev.button}", flush=True)
                elif ev.type == pygame.JOYBUTTONUP:
                    rec = {"t": dt, "type": "BTN_UP", "instance_id": ev.instance_id, "button": ev.button}
                    records.append(rec)
                    print(f"[{dt:6.2f}s] BTN_UP   id={ev.instance_id} button={ev.button}", flush=True)
                elif ev.type == pygame.JOYHATMOTION:
                    rec = {"t": dt, "type": "HAT", "instance_id": ev.instance_id, "hat": ev.hat, "value": list(ev.value)}
                    records.append(rec)
                    print(f"[{dt:6.2f}s] HAT      id={ev.instance_id} hat={ev.hat} val={ev.value}", flush=True)

            for iid, cs in reg.controllers.items():
                for a_idx, val in enumerate(cs.axes):
                    rest = cs.axis_rest[a_idx]
                    delta = val - rest
                    prev_dir = active_dir.get((iid, a_idx), 0)
                    new_dir = 1 if delta >= axis_threshold else (-1 if delta <= -axis_threshold else 0)
                    if new_dir != prev_dir:
                        active_dir[(iid, a_idx)] = new_dir
                        if new_dir != 0:
                            rec = {"t": dt, "type": "AXIS_MOVE", "instance_id": iid, "axis": a_idx, "val": round(val, 4), "rest": round(rest, 4), "dir": "+" if new_dir > 0 else "-"}
                            records.append(rec)
                            print(f"[{dt:6.2f}s] AXIS     id={iid} axis={a_idx} val={val:+.4f} (rest={rest:+.4f}, dir={rec['dir']})", flush=True)

            time.sleep(0.01)
    except KeyboardInterrupt:
        pass

    print("\nCAPTURE_SUMMARY:", flush=True)
    for iid, cs in reg.controllers.items():
        ranges = {f"axis_{i}": [round(cs.axis_min[i], 4), round(cs.axis_max[i], 4)] for i in range(cs.num_axes)}
        print(f"  id={iid} ranges={json.dumps(ranges)}", flush=True)
    print("CAPTURE_JSON=" + json.dumps({"records": records}), flush=True)
    return 0


# ---------------------------------------------------------------------------
# Mode 4: Guided One-by-One Stadia Mapping Wizard
# ---------------------------------------------------------------------------

STADIA_PROMPTS = [
    ("axis", "left_stick_right", "Push LEFT STICK fully RIGHT, then release"),
    ("axis", "left_stick_up", "Push LEFT STICK fully UP, then release"),
    ("axis", "right_stick_right", "Push RIGHT STICK fully RIGHT, then release"),
    ("axis", "right_stick_up", "Push RIGHT STICK fully UP, then release"),
    ("axis", "trigger_l2", "Press LEFT TRIGGER (L2) fully, then release"),
    ("axis", "trigger_r2", "Press RIGHT TRIGGER (R2) fully, then release"),
    ("button", "A", "Press button A"),
    ("button", "B", "Press button B"),
    ("button", "X", "Press button X"),
    ("button", "Y", "Press button Y"),
    ("button", "L1", "Press LEFT BUMPER (L1)"),
    ("button", "R1", "Press RIGHT BUMPER (R1)"),
    ("button", "L3", "Click LEFT STICK (L3)"),
    ("button", "R3", "Click RIGHT STICK (R3)"),
    ("button", "dpad_up", "Press D-PAD UP"),
    ("button", "dpad_down", "Press D-PAD DOWN"),
    ("button", "dpad_left", "Press D-PAD LEFT"),
    ("button", "dpad_right", "Press D-PAD RIGHT"),
    ("button", "options", "Press OPTIONS button (three dots ...)"),
    ("button", "menu", "Press MENU button (three lines ≡)"),
    ("button", "assistant", "Press GOOGLE ASSISTANT button"),
    ("button", "capture", "Press CAPTURE button (camera/square)"),
    ("button", "stadia", "Press STADIA button (center logo)"),
]


def run_wizard_mode(reg: ControllerRegistry, step_timeout: float, save_path: Optional[str]) -> int:
    reg.scan_initial()
    if not reg.controllers:
        print("No controller detected. Connect your Stadia controller and retry.")
        return 1

    cs = next(iter(reg.controllers.values()))
    print(f"=== Stadia Guided Mapping Wizard: {cs.name} (id={cs.instance_id}, guid={cs.guid}) ===", flush=True)
    print("Note: Wiggle any stick briefly then release so SDL2 initializes true trigger resting values...", flush=True)
    wake_end = time.perf_counter() + 2.5
    while time.perf_counter() < wake_end:
        reg.pump_events()
        if any(abs(v) > 0.25 for v in cs.axes):
            time.sleep(0.5)
            reg.pump_events()
            break
        time.sleep(0.02)
    rest_axes = list(cs.axes)
    mapping: dict = {
        "controller": cs.metadata_dict(),
        "initial_rest_axes": [round(v, 5) for v in rest_axes],
        "axes": {},
        "buttons": {},
        "post_movement_rest": [],
        "hotplug": {},
    }

    for kind, key, prompt in STADIA_PROMPTS:
        reg.pump_events()
        # Refresh rest reference for axes from current resting state before each step
        step_rest = list(cs.axes)
        print(f"\n>>> {prompt} (timeout {step_timeout:.0f}s)...", flush=True)
        deadline = time.perf_counter() + step_timeout
        captured = None
        while time.perf_counter() < deadline:
            events = reg.pump_events()
            if kind == "button":
                for ev in events:
                    if ev.type == pygame.JOYBUTTONDOWN and ev.instance_id == cs.instance_id:
                        captured = {"button": ev.button}
                        print(f"    Captured {key} -> button {ev.button}", flush=True)
                        rel_end = time.perf_counter() + 2.0
                        while time.perf_counter() < rel_end and cs.buttons[ev.button]:
                            reg.pump_events()
                            time.sleep(0.01)
                        break
            else:
                best_idx = None
                best_delta = 0.0
                for a_idx, val in enumerate(cs.axes):
                    delta = val - step_rest[a_idx]
                    if abs(delta) > 0.55 and abs(delta) > abs(best_delta):
                        best_idx = a_idx
                        best_delta = delta
                if best_idx is not None:
                    # Track peak excursion for 0.25s while held
                    peak_val = cs.axes[best_idx]
                    peak_end = time.perf_counter() + 0.25
                    while time.perf_counter() < peak_end:
                        reg.pump_events()
                        v = cs.axes[best_idx]
                        if abs(v - step_rest[best_idx]) > abs(peak_val - step_rest[best_idx]):
                            peak_val = v
                        time.sleep(0.01)
                    # Wait for release and record post-release resting value
                    ret_end = time.perf_counter() + 3.0
                    while time.perf_counter() < ret_end and abs(cs.axes[best_idx] - peak_val) < 0.25:
                        reg.pump_events()
                        time.sleep(0.01)
                    time.sleep(0.25)
                    reg.pump_events()
                    released_val = cs.axes[best_idx]
                    captured = {
                        "axis": best_idx,
                        "pre_rest": round(step_rest[best_idx], 5),
                        "peak": round(peak_val, 5),
                        "post_release_rest": round(released_val, 5),
                        "direction": "+" if (peak_val - released_val) > 0 else "-",
                    }
                    print(
                        f"    Captured {key} -> axis {best_idx} "
                        f"(peak={peak_val:+.4f}, post_release={released_val:+.4f}, dir={captured['direction']})",
                        flush=True,
                    )
                    break
            if captured is not None:
                break
            time.sleep(0.01)

        if captured is None:
            print(f"    [SKIPPED/TIMEOUT] {key}", flush=True)
        elif kind == "axis":
            mapping["axes"][key] = captured
        else:
            mapping["buttons"][key] = captured
        time.sleep(0.15)

    # Post-movement 2.5s resting drift & trigger rest characterization
    print("\n>>> Hands OFF controller for 2.5s — measuring post-movement stick drift & trigger rest...", flush=True)
    time.sleep(0.4)
    axis_samples = [[] for _ in range(cs.num_axes)]
    t0 = time.perf_counter()
    while (time.perf_counter() - t0) < 2.5:
        reg.pump_events()
        for i, v in enumerate(cs.axes):
            axis_samples[i].append(v)
        time.sleep(0.01)

    for i, vals in enumerate(axis_samples):
        mn, mx, mean = min(vals), max(vals), statistics.mean(vals)
        sd = statistics.stdev(vals) if len(vals) > 1 else 0.0
        entry = {
            "axis": i,
            "min": round(mn, 5),
            "mean": round(mean, 5),
            "max": round(mx, 5),
            "p2p_drift": round(mx - mn, 5),
            "stdev": round(sd, 5),
            "classification": classify_resting_axis(mean),
            "session_min": round(cs.axis_min[i], 5),
            "session_max": round(cs.axis_max[i], 5),
        }
        mapping["post_movement_rest"].append(entry)
        print(
            f"    Axis {i}: rest_mean={mean:+.5f} (p2p={mx - mn:.5f}, range=[{cs.axis_min[i]:+.3f}, {cs.axis_max[i]:+.3f}]) -> {entry['classification']}",
            flush=True,
        )

    # Disconnect & Reconnect verification
    print("\n>>> Hot-plug test: UNPLUG Stadia controller USB cable now (timeout 25s)...", flush=True)
    disc_id = None
    t_disc = None
    deadline = time.perf_counter() + 25.0
    while time.perf_counter() < deadline:
        for ev in reg.pump_events():
            if ev.type == pygame.JOYDEVICEREMOVED:
                disc_id = ev.instance_id
                t_disc = time.perf_counter()
                print(f"    DETECTED DISCONNECT: instance_id={disc_id} (active controllers: {len(reg.controllers)})", flush=True)
                break
        if disc_id is not None:
            break
        time.sleep(0.02)

    reconn = None
    if disc_id is not None:
        print(">>> Now PLUG Stadia controller USB cable BACK IN (timeout 25s)...", flush=True)
        deadline = time.perf_counter() + 25.0
        while time.perf_counter() < deadline:
            for ev in reg.pump_events():
                if ev.type == pygame.JOYDEVICEADDED:
                    new_cs = next(iter(reg.controllers.values()), None)
                    reconn = {
                        "device_index": ev.device_index,
                        "instance_id": new_cs.instance_id if new_cs else None,
                        "name": new_cs.name if new_cs else None,
                        "guid": new_cs.guid if new_cs else None,
                        "reconnect_after_s": round(time.perf_counter() - t_disc, 2) if t_disc else None,
                    }
                    print(f"    DETECTED RECONNECT: {reconn}", flush=True)
                    break
            if reconn is not None:
                break
            time.sleep(0.02)

    mapping["hotplug"] = {
        "disconnected_instance_id": disc_id,
        "reconnected": reconn,
        "passed": (disc_id is not None and reconn is not None),
    }

    if save_path:
        with open(save_path, "w", encoding="utf-8") as f:
            json.dump(mapping, f, indent=2)
        print(f"\nSaved complete empirical mapping to: {save_path}", flush=True)

    print("\nWIZARD_JSON=" + json.dumps(mapping, indent=2), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="VEXBridge Phase 3A — Stadia Controller Diagnostic")
    parser.add_argument(
        "--mode",
        choices=["live", "rest", "capture", "wizard"],
        default="live",
        help="Diagnostic mode (default: live terminal UI)",
    )
    parser.add_argument("--duration", type=float, default=3.0, help="Duration in seconds for rest/capture modes")
    parser.add_argument("--axis-threshold", type=float, default=0.35, help="Delta threshold for capture mode")
    parser.add_argument("--step-timeout", type=float, default=12.0, help="Per-control timeout in wizard mode")
    parser.add_argument(
        "--save-json",
        default="/Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_wizard_capture.json",
        help="Output JSON path for wizard mode",
    )
    parser.add_argument("--name", default=None, help="Filter controllers by substring of name")
    parser.add_argument("--guid", default=None, help="Filter controllers by exact SDL GUID")
    args = parser.parse_args()

    pygame.init()
    pygame.joystick.init()
    try:
        reg = ControllerRegistry(filter_name=args.name, filter_guid=args.guid)
        if args.mode == "rest":
            return run_rest_mode(reg, args.duration)
        if args.mode == "capture":
            return run_capture_mode(reg, args.duration, args.axis_threshold)
        if args.mode == "wizard":
            return run_wizard_mode(reg, args.step_timeout, args.save_json)
        return run_live_mode(reg)
    finally:
        pygame.joystick.quit()
        pygame.quit()


if __name__ == "__main__":
    raise SystemExit(main())
