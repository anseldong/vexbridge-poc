"""Portable import path helper for VEXBridge 0.4.0 tests (works from any CWD)."""

import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
V040_ROOT = os.path.dirname(TESTS_DIR)
HOST_DIR = os.path.join(V040_ROOT, "host")
BRAIN_DIR = os.path.join(V040_ROOT, "brain")

for _p in (TESTS_DIR, HOST_DIR, BRAIN_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
