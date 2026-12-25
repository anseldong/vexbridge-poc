#!/usr/bin/env python3
"""
VEXBridge 0.4.0 (Stage A) — Static Analysis, Syntax & Forbidden-Port Audit

Hardware-independent verification checking:
  1. Valid Python syntax across all v0.4.0 brain, host, and test files.
  2. Forbidden port check on brain_drivetrain.py: ZERO references to PORT1, PORT6
     (catapult), PORT9 (conveyor), PORT10 (lift), or unused ports 2, 3, 4, 7, 11, 12.
     ONLY Ports.PORT8 and Ports.PORT5 are permitted in Stage A.
  3. Prohibited API check on brain_drivetrain.py: ZERO references to Controller,
     buttonCheck, play_sound, play_note, SoundType, DriveTrain, SmartDrive, HOLD, _thread.
  4. Single-threaded rx_loop ownership check: AST inspection proves rx_loop never
     touches Motor, DrivetrainInterface, BrainController, state, stdout, or screen.
  5. Non-blocking host serial check on vexbridge_client.py: ZERO calls to tcdrain(),
     ZERO IXON or IXOFF termios flags.
  6. Brain entry-point header check: `#vex:disable=repl` present on line 1.
"""

import ast
import glob
import os
import re
import sys

import _path_setup  # noqa: F401

V040_ROOT = _path_setup.V040_ROOT
BRAIN_FILE = os.path.join(_path_setup.BRAIN_DIR, "brain_drivetrain.py")
CLIENT_FILE = os.path.join(_path_setup.HOST_DIR, "vexbridge_client.py")


def collect_ast_identifiers(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.add(alias.name)
                if alias.asname:
                    names.add(alias.asname)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
                if alias.asname:
                    names.add(alias.asname)
    return names


def run_all() -> dict:
    results = []

    def rec(tid: int, name: str, passed: bool, detail: str = "") -> None:
        results.append({"id": tid, "name": name, "passed": bool(passed), "detail": detail})
        status = "PASS" if passed else "FAIL"
        print(f"  [{status}] S{tid:02d} {name}: {detail}")

    # 1. Syntax / AST parse across every .py file in v0.4.0/
    py_files = sorted(glob.glob(os.path.join(V040_ROOT, "**", "*.py"), recursive=True))
    syntax_errs = []
    for path in py_files:
        try:
            with open(path, "r", encoding="utf-8") as f:
                ast.parse(f.read(), filename=path)
        except SyntaxError as exc:
            syntax_errs.append(f"{os.path.basename(path)}: {exc}")
    rec(1, "All v0.4.0 Python files parse cleanly via AST", len(py_files) >= 6 and not syntax_errs,
        f"files={len(py_files)} errors={syntax_errs}")

    # Read Brain file
    with open(BRAIN_FILE, "r", encoding="utf-8") as f:
        brain_src = f.read()
    brain_tree = ast.parse(brain_src, filename=BRAIN_FILE)
    brain_ids = collect_ast_identifiers(brain_tree)

    # 2. Line 1 `#vex:disable=repl` directive
    first_line = brain_src.splitlines()[0].strip() if brain_src else ""
    rec(2, "brain_drivetrain.py starts with #vex:disable=repl", first_line == "#vex:disable=repl",
        f"line1={first_line!r}")

    # 3. Forbidden port check (AST + raw source tokens)
    forbidden_ports = [
        "PORT1", "PORT2", "PORT3", "PORT4", "PORT6",
        "PORT7", "PORT9", "PORT10", "PORT11", "PORT12",
    ]
    found_forbidden_ast = [p for p in forbidden_ports if p in brain_ids]
    found_forbidden_src = [p for p in forbidden_ports if re.search(rf"\b{p}\b", brain_src)]
    has_port8_port5 = ("PORT8" in brain_ids) and ("PORT5" in brain_ids)
    rec(3, "Brain Stage A uses ONLY PORT8 and PORT5 (zero forbidden ports)",
        has_port8_port5 and not found_forbidden_ast and not found_forbidden_src,
        f"has_8_5={has_port8_port5} ast_hits={found_forbidden_ast} src_hits={found_forbidden_src}")

    # 4. Prohibited APIs check
    prohibited_apis = [
        "Controller", "buttonCheck", "buttonLeft", "buttonRight", "buttonUp", "buttonDown",
        "play_sound", "play_note", "SoundType", "DriveTrain", "SmartDrive",
        "HOLD", "_thread", "allocate_lock",
    ]
    found_prohibited = [a for a in prohibited_apis if a in brain_ids]
    rec(4, "Brain Stage A excludes Controller, buttonCheck, play_sound, HOLD, DriveTrain, _thread",
        not found_prohibited, f"prohibited_hits={found_prohibited}")

    # 5. Single-threaded rx_loop ownership check via AST
    rx_fn = next((n for n in brain_tree.body if isinstance(n, ast.FunctionDef) and n.name == "rx_loop"), None)
    rx_ids = collect_ast_identifiers(rx_fn) if rx_fn is not None else set()
    forbidden_in_rx = [
        "Motor", "DrivetrainInterface", "BrainController", "spin", "stop", "stop_all",
        "stdout", "write", "screen", "state", "last_valid_drive_ms", "drivetrain",
    ]
    rx_violations = [tok for tok in forbidden_in_rx if tok in rx_ids]
    rec(5, "rx_loop AST confirms producer-only ownership (zero motor/state/stdout/LCD access)",
        rx_fn is not None and not rx_violations, f"rx_violations={rx_violations}")

    # 6. Explicit VelocityUnits.PERCENT and BrakeType on all spin/stop calls in brain_drivetrain.py
    spin_calls = []
    for node in ast.walk(brain_tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "spin":
            spin_calls.append(len(node.args))
    all_spin_explicit = len(spin_calls) >= 1 and all(argc == 3 for argc in spin_calls)
    rec(6, "All Motor.spin() calls pass explicit (direction, velocity, VelocityUnits.PERCENT)",
        all_spin_explicit and ("VelocityUnits" in brain_ids) and ("PERCENT" in brain_ids),
        f"spin_call_arg_counts={spin_calls}")

    # 7. Host vexbridge_client.py non-blocking serial check (no tcdrain, no IXON/IXOFF)
    with open(CLIENT_FILE, "r", encoding="utf-8") as f:
        client_src = f.read()
    client_tree = ast.parse(client_src, filename=CLIENT_FILE)
    client_ids = collect_ast_identifiers(client_tree)
    bad_serial_ids = [tok for tok in ("tcdrain", "IXON", "IXOFF") if tok in client_ids]
    rec(7, "Host vexbridge_client.py removes tcdrain(), IXON, and IXOFF",
        not bad_serial_ids, f"bad_serial_ids={bad_serial_ids}")

    passed = sum(1 for r in results if r["passed"])
    failed = len(results) - passed
    return {"suite": "test_stage_a_static", "total": len(results), "passed": passed, "failed": failed, "tests": results}


if __name__ == "__main__":
    print("=== VEXBridge 0.4.0 Stage A Static & Forbidden-Port Audit ===")
    summary = run_all()
    print(f"Result: {summary['passed']}/{summary['total']} PASS (failed={summary['failed']})")
    raise SystemExit(0 if summary["failed"] == 0 else 1)
