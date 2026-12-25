#!/usr/bin/env python3
"""
VEXBridge 0.4.0 (Stage A) — Master Hardware-Independent Test Runner

Executes all Stage A test suites (static analysis, mocked Brain & motor tests,
Stage A host & E2E integration tests, and the ported 57-case v0.3.1 regression
suite) from /tmp to guarantee CWD independence.
"""

import json
import os
import subprocess
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))

SUITES = [
    ("test_stage_a_static.py", "Stage A Static Analysis & Forbidden-Port Audit", 7, False),
    ("test_stage_a_brain.py", "Stage A Mocked Brain Protocol & PORT8/PORT5 Motor Tests", 13, False),
    ("test_stage_a_host.py", "Stage A Host Unit & End-to-End Integration Tests", 7, False),
    ("test_stage_a_arcade.py", "Stage A Simple Split-Arcade Drivetrain Tests", 7, False),
    ("test_phase3b_host.py", "Ported v0.3.1 Regression: Phase 3B Host Tests", 12, False),
    ("test_phase3c_faults.py", "Ported v0.3.1 Regression: Phase 3C Fault Tests", 15, True),
    ("test_phase3d_hardening.py", "Ported v0.3.1 Regression: Phase 3D Hardening Tests", 20, True),
    ("test_phase3f_patch.py", "Ported v0.3.1 Regression: Phase 3F Portability Tests", 10, True),
]


def main() -> int:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    total_expected = 0
    total_passed_suites = 0
    failed_suites: list[str] = []

    with tempfile.TemporaryDirectory() as td:
        for script, label, count, supports_output in SUITES:
            total_expected += count
            cmd = [sys.executable, os.path.join(TESTS_DIR, script)]
            if supports_output:
                cmd.extend(["--output", os.path.join(td, script.replace(".py", ".json"))])
            print(f"\n>>> Running {label} ({script}) ...")
            proc = subprocess.run(cmd, cwd="/tmp", env=env, capture_output=True, text=True)
            if proc.stdout:
                print(proc.stdout.rstrip())
            if proc.stderr:
                print(proc.stderr.rstrip(), file=sys.stderr)
            if proc.returncode == 0:
                total_passed_suites += 1
            else:
                failed_suites.append(f"{script} (rc={proc.returncode})")

    print("\n============================================================")
    print(f"VEXBridge 0.4.0 Master Test Summary: {total_passed_suites}/{len(SUITES)} suites PASS ({total_expected} total test cases)")
    if failed_suites:
        print(f"FAILED SUITES: {failed_suites}")
        return 1
    print("ALL HARDWARE-INDEPENDENT STAGE A & REGRESSION TESTS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
