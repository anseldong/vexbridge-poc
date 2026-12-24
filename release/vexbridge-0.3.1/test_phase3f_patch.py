#!/usr/bin/env python3
"""
VEXBridge v0.3.1 — Phase 3F Patch & Portability Regression Tests (10 tests)

Covers all five Phase 3E audit items (AUD-3E-1 through AUD-3E-5):
  1. AUD-3E-5: estop() OSError closes dead fd immediately, forces SAFE_STOP(SERIAL_ERROR), re-raises, blocks D frames.
  2. AUD-3E-5: estop() ConnectionError closes dead fd, re-raises, shutdown() does not fake E-stop.
  3. AUD-3E-5: estop() TimeoutError remains non-fatal (no raise, fd kept open, host stays SAFE_STOP).
  4. AUD-3E-5: arm() OSError closes dead fd immediately, keeps SAFE_STOP(SERIAL_ERROR), never arms, re-raises.
  5. AUD-3E-5: arm() ConnectionError closes dead fd immediately, stays SAFE_STOP, re-raises.
  6. AUD-3E-5: arm() TimeoutError remains non-fatal (no raise, fd kept open, stays SAFE_STOP, later Menu succeeds).
  7. AUD-3E-1: Default capture paths in test_phase3c_faults, test_phase3d_hardening, stadia_diagnostic,
               and stadia_vexbridge resolve relative to __file__ and support explicit output paths from any CWD.
  8. AUD-3E-1: Zero hardcoded local developer paths in release .py files, and all relative Markdown links resolve.
  9. AUD-3E-2 & AUD-3E-3: requirements.txt pins pygame==2.6.1; PHASE3D_RESULTS.md uses target_left/target_right.
 10. AUD-3E-4: vexbridge_client.py --help aligns with 40 Hz max (no 30-50 recommendation) & BRIDGE_VERSION == 0.3.1.
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from typing import Optional

from stadia_input_mapper import BTN_B, BTN_MENU, STADIA_EXPECTED_GUID
from stadia_safety import SAFETY_ACTIVE, SAFETY_READY, SAFETY_SAFE_STOP
from stadia_vexbridge import BRIDGE_VERSION, DEFAULT_CAPTURE_DIR, make_run_metadata, resolve_capture_path
from test_phase3d_hardening import make_rig, explicit_arm_and_activate

PKG_DIR = os.path.dirname(os.path.abspath(__file__))


def _raise_factory(exc):
    def _fn(*_args, **_kwargs):
        raise exc
    return _fn


def run_phase3f_tests(output_path: Optional[str] = None) -> list[dict]:
    results: list[dict] = []

    def rec(tid: int, name: str, passed: bool, detail: str) -> None:
        results.append({"id": tid, "name": name, "status": "PASS" if passed else "FAIL", "detail": detail})
        print(f"[{tid:2d}] {'PASS' if passed else 'FAIL'} | {name} | {detail}")
        if not passed:
            raise AssertionError(f"Phase 3F Test {tid} failed: {name} ({detail})")

    # 1. AUD-3E-5: estop() OSError closes dead fd immediately, SAFE_STOP(SERIAL_ERROR), re-raises, no D frames
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="READY", arm_active=True)
    client.estop = _raise_factory(OSError(5, "Input/output error"))
    joy.buttons[BTN_B] = 1
    joy.axes[1] = -0.9
    t += 0.03
    raised_os = False
    try:
        bridge.step(now=t)
    except OSError:
        raised_os = True
    post_mark = len(client.tx_log)
    joy.buttons[BTN_B] = 0
    t += 0.03
    bridge.step(now=t)
    post_cmds = client.tx_log[post_mark:]
    ok1 = (
        raised_os
        and client.fd is None
        and safety.state == SAFETY_SAFE_STOP
        and safety.last_reason == "SERIAL_ERROR"
        and bridge.metrics.estops_failed == 1
        and post_cmds == []
    )
    rec(1, "AUD-3E-5: estop() OSError closes dead fd and forces SAFE_STOP", ok1,
        f"raised={raised_os} fd={client.fd} state={safety.state} reason={safety.last_reason} post_cmds={post_cmds}")

    # 2. AUD-3E-5: estop() ConnectionError closes dead fd, re-raises, shutdown() does not fake E-stop
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="READY", arm_active=True)
    client.estop = _raise_factory(ConnectionError("USB EOF"))
    joy.buttons[BTN_B] = 1
    t += 0.03
    raised_conn = False
    try:
        bridge.step(now=t)
    except ConnectionError:
        raised_conn = True
    summary = bridge.shutdown()
    ok2 = (
        raised_conn
        and client.fd is None
        and safety.state == SAFETY_SAFE_STOP
        and summary["estops_sent"] == 0
        and summary["shutdown_estop_ok"] is False
    )
    rec(2, "AUD-3E-5: estop() ConnectionError closes dead fd; shutdown honest", ok2,
        f"raised={raised_conn} fd={client.fd} estops_sent={summary['estops_sent']} shutdown_ok={summary['shutdown_estop_ok']}")

    # 3. AUD-3E-5: estop() TimeoutError remains non-fatal (no raise, fd kept open, SAFE_STOP)
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="READY", arm_active=True)
    client.estop = _raise_factory(TimeoutError("Timed out waiting for OK S"))
    joy.buttons[BTN_B] = 1
    t += 0.03
    raised_to = False
    try:
        bridge.step(now=t)
    except Exception:
        raised_to = True
    ok3 = (
        not raised_to
        and client.fd is not None
        and safety.state == SAFETY_SAFE_STOP
        and bridge.metrics.estops_failed == 1
        and any(tr["event"] == "ESTOP_TIMEOUT" for tr in bridge.metrics.transitions)
    )
    rec(3, "AUD-3E-5: estop() TimeoutError remains non-fatal (fd kept open)", ok3,
        f"raised={raised_to} fd={client.fd} state={safety.state} failed={bridge.metrics.estops_failed}")

    # 4. AUD-3E-5: arm() OSError closes dead fd immediately, stays SAFE_STOP(SERIAL_ERROR), blocks D frames
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="SAFE_STOP", arm_active=False)
    client.arm = _raise_factory(OSError(6, "Device not configured"))
    joy.buttons[BTN_MENU] = 1
    t += 0.03
    raised_arm_os = False
    try:
        bridge.step(now=t)
    except OSError:
        raised_arm_os = True
    joy.buttons[BTN_MENU] = 0
    joy.axes[1] = -0.9
    post_mark = len(client.tx_log)
    t += 0.03
    bridge.step(now=t)
    post_cmds = client.tx_log[post_mark:]
    ok4 = (
        raised_arm_os
        and client.fd is None
        and safety.state == SAFETY_SAFE_STOP
        and safety.last_reason == "SERIAL_ERROR"
        and bridge.metrics.arms_succeeded == 0
        and post_cmds == []
    )
    rec(4, "AUD-3E-5: arm() OSError closes dead fd and keeps SAFE_STOP", ok4,
        f"raised={raised_arm_os} fd={client.fd} state={safety.state} reason={safety.last_reason}")

    # 5. AUD-3E-5: arm() ConnectionError closes dead fd immediately, stays SAFE_STOP, re-raises
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="SAFE_STOP", arm_active=False)
    client.arm = _raise_factory(ConnectionError("Serial disconnected"))
    joy.buttons[BTN_MENU] = 1
    t += 0.03
    raised_arm_conn = False
    try:
        bridge.step(now=t)
    except ConnectionError:
        raised_arm_conn = True
    ok5 = (
        raised_arm_conn
        and client.fd is None
        and safety.state == SAFETY_SAFE_STOP
        and safety.last_reason == "SERIAL_ERROR"
    )
    rec(5, "AUD-3E-5: arm() ConnectionError closes dead fd immediately", ok5,
        f"raised={raised_arm_conn} fd={client.fd} state={safety.state} reason={safety.last_reason}")

    # 6. AUD-3E-5: arm() TimeoutError remains non-fatal; subsequent fresh Menu succeeds
    joy, pg, mapper, safety, client, bridge, t = make_rig(brain_state="SAFE_STOP", arm_active=False)
    orig_arm = client.arm
    client.arm = _raise_factory(TimeoutError("Timed out waiting for OK A"))
    joy.buttons[BTN_MENU] = 1
    t += 0.03
    raised_arm_to = False
    try:
        bridge.step(now=t)
    except Exception:
        raised_arm_to = True
    still_open_and_stopped = (not raised_arm_to and client.fd is not None and safety.state == SAFETY_SAFE_STOP)
    # Restore Brain response and test recovery via fresh Menu press
    client.arm = orig_arm
    joy.buttons[BTN_MENU] = 0
    t += 0.03
    bridge.step(now=t)
    t = explicit_arm_and_activate(joy, bridge, t, activate=False)
    ok6 = still_open_and_stopped and safety.state == SAFETY_READY and bridge.metrics.arms_succeeded == 1
    rec(6, "AUD-3E-5: arm() TimeoutError non-fatal; later Menu re-arm succeeds", ok6,
        f"non_fatal={still_open_and_stopped} recovered_state={safety.state} arms_ok={bridge.metrics.arms_succeeded}")

    # 7. AUD-3E-1: Default capture paths relative to __file__ and explicit output works from /tmp
    import test_phase3c_faults as t3c
    import test_phase3d_hardening as t3d
    import stadia_diagnostic as sdiag

    with tempfile.TemporaryDirectory() as td:
        p_out_3c = os.path.join(td, "c3c.json")
        p_out_3d = os.path.join(td, "c3d.json")
        r1, _ = make_run_metadata()
        p_auto = resolve_capture_path(None, r1, default_dir=td)
        dev_re = re.compile("file:" + "///|/" + r"Users/[A-Za-z0-9._-]+/")
        t3c_src = open(os.path.join(PKG_DIR, "test_phase3c_faults.py"), encoding="utf-8").read()
        t3d_src = open(os.path.join(PKG_DIR, "test_phase3d_hardening.py"), encoding="utf-8").read()
        diag_src = open(os.path.join(PKG_DIR, "stadia_diagnostic.py"), encoding="utf-8").read()
        ok7 = (
            os.path.samefile(os.path.dirname(t3c.DEFAULT_OUTPUT_PATH), PKG_DIR)
            and os.path.samefile(os.path.dirname(t3d.DEFAULT_OUTPUT_PATH), PKG_DIR)
            and os.path.samefile(DEFAULT_CAPTURE_DIR, PKG_DIR)
            and os.path.samefile(os.path.dirname(p_auto), td)
            and dev_re.search(t3c_src) is None
            and dev_re.search(t3d_src) is None
            and dev_re.search(diag_src) is None
            and "os.path.dirname(os.path.abspath(__file__))" in diag_src
        )
        # Verify explicit --output works from another CWD (/tmp)
        proc = subprocess.run(
            [sys.executable, os.path.join(PKG_DIR, "test_phase3c_faults.py"), "--output", p_out_3c],
            cwd="/tmp",
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            check=False,
        )
        ok7 = ok7 and (proc.returncode == 0) and os.path.exists(p_out_3c)
        proc2 = subprocess.run(
            [sys.executable, os.path.join(PKG_DIR, "test_phase3d_hardening.py"), "--output", p_out_3d],
            cwd="/tmp",
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            check=False,
        )
        ok7 = ok7 and (proc2.returncode == 0) and os.path.exists(p_out_3d)
    rec(7, "AUD-3E-1: Portable __file__ defaults & CWD-independent --output", ok7,
        f"pkg_dir_match=True cwd_tmp_outputs=OK")

    # 8. AUD-3E-1: Zero hardcoded local developer paths in .py/.md and all relative Markdown links resolve
    dev_path_re = re.compile("file:" + "///|/" + r"Users/[A-Za-z0-9._-]+/")
    bad_paths = []
    for path in sorted(glob.glob(os.path.join(PKG_DIR, "*.py")) + glob.glob(os.path.join(PKG_DIR, "*.md"))):
        txt = open(path, encoding="utf-8").read()
        if dev_path_re.search(txt):
            bad_paths.append(os.path.basename(path))
    broken_links = []
    link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
    for md_path in sorted(glob.glob(os.path.join(PKG_DIR, "*.md"))):
        txt = open(md_path, encoding="utf-8").read()
        for target in link_re.findall(txt):
            if target.startswith(("http://", "https://", "#")):
                continue
            clean = target.split("#", 1)[0]
            if clean.startswith("file://") or not os.path.exists(os.path.join(PKG_DIR, clean)):
                broken_links.append((os.path.basename(md_path), target))
    ok8 = (bad_paths == [] and broken_links == [])
    rec(8, "AUD-3E-1: Zero hardcoded dev paths & all MD links resolve in package", ok8,
        f"bad_paths={bad_paths} broken_links={broken_links}")

    # 9. AUD-3E-2 & AUD-3E-3: requirements.txt pins pygame==2.6.1; PHASE3D_RESULTS.md uses target_left/target_right
    req_path = os.path.join(PKG_DIR, "requirements.txt")
    req_txt = open(req_path, encoding="utf-8").read().strip() if os.path.exists(req_path) else ""
    p3d_txt = open(os.path.join(PKG_DIR, "PHASE3D_RESULTS.md"), encoding="utf-8").read()
    ok9 = (
        req_txt == "pygame==2.6.1"
        and "placeholder_left_pct" not in p3d_txt
        and "placeholder_right_pct" not in p3d_txt
        and "target_left" in p3d_txt
        and "target_right" in p3d_txt
    )
    rec(9, "AUD-3E-2/3: requirements.txt pinned & Brain variable names fixed", ok9,
        f"req={req_txt!r} target_vars_fixed=True")

    # 10. AUD-3E-4: vexbridge_client.py --help consistent with 40 Hz max & BRIDGE_VERSION == 0.3.1
    hp = subprocess.run(
        [sys.executable, os.path.join(PKG_DIR, "vexbridge_client.py"), "--help"],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        check=False,
    )
    ok10 = (
        hp.returncode == 0
        and "30-50" not in hp.stdout
        and "40 Hz max" in hp.stdout
        and BRIDGE_VERSION == "0.3.1"
    )
    rec(10, "AUD-3E-4: CLI rate help aligned with 40 Hz max & version 0.3.1", ok10,
        f"version={BRIDGE_VERSION} rate_help_clean={'30-50' not in hp.stdout}")

    print(f"\n=== ALL {len(results)}/10 PHASE 3F PATCH & PORTABILITY TESTS PASSED ===")
    if output_path:
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({"version": BRIDGE_VERSION, "total": len(results), "passed": len(results), "failed": 0, "tests": results}, f, indent=2)
        print(f"Saved Phase 3F patch test results to: {output_path}")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="VEXBridge v0.3.1 Phase 3F Patch & Portability Regression Suite")
    parser.add_argument("--output", default=None, help="Optional JSON output path")
    args = parser.parse_args()
    run_phase3f_tests(output_path=args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
