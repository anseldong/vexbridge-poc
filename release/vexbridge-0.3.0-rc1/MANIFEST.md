# VEXBridge Release Candidate Manifest — `v0.3.0-rc1`

- **Package:** `vexbridge-0.3.0-rc1` (Non-Actuating Host-Side Release Candidate)
- **Version:** `0.3.0-rc1`
- **Generated (UTC):** `2026-12-23T21:37:50Z`
- **Scope:** Host-side runtime modules, automated host regression tests, and release documentation (zero motor APIs; VEX Comm port never used as an operational target).

## File Manifest

| Filename | Purpose | Version | SHA-256 Checksum |
|---|---|---|---|
| `vexbridge_client.py` | Direct USB User Port serial transport, sequence tracking, and framed protocol client | `0.3.0-rc1` | `414528eb0b8109998af5af095646d1680fe18f96597c07628dc3078414513865` |
| `stadia_input_mapper.py` | GUID-verified Stadia Controller rev. A normalization, deadband, split-arcade mixing, and trigger-init guard | `0.3.0-rc1` | `0abf09d1545a859e35c98f31a106dfd5f3125efd4450d06a33e05027b1e8edc4` |
| `stadia_safety.py` | Host safety state machine (B/Stadia E-stop, fresh centered Menu re-arm, disconnect handling) | `0.3.0-rc1` | `a617741f292d0df648dfd7c654e6cb0bdb8712ce47e5645dfc9d2fe2c644780d` |
| `stadia_vexbridge.py` | Hardened 40 Hz Stadia-to-VEXBridge orchestrator, bounded in-flight ACK tracker, and bench CLI | `0.3.0-rc1` | `b8278a934cfb4768b494d175f8682c8aec4085551f6a752c0959c00cf589ec37` |
| `stadia_diagnostic.py` | Standalone wired Stadia Controller hardware discovery and verification utility | `0.3.0-rc1` | `e4bf706c6e24d2e65cec43595c7c7a0ee850d18f5e97915975fbe914489fbd65` |
| `test_phase3b_host.py` | Phase 3B host-only regression test suite (12 tests) | `0.3.0-rc1` | `adafc011c296b186051ce4e9c15a70115a9d9514be0a670d893097fa8f8072e2` |
| `test_phase3c_faults.py` | Phase 3C host-only fault-injection regression suite (15 tests) | `0.3.0-rc1` | `b5992316d8ddd734019f5a39e9b24dd44a73244b1e3927e1815180776c87cacd` |
| `test_phase3d_hardening.py` | Phase 3D host-only hardening and bounded-queue regression suite (20 tests) | `0.3.0-rc1` | `fdd76ece9436de3072565284f0862b3b921648bc8c3994e1461bec6c1d456cf0` |
| `VEXBRIDGE_ARCHITECTURE.md` | Complete end-to-end system architecture and bounded in-flight frame documentation | `0.3.0-rc1` | `f4ebd2f269d654f07e877cac37cb8d333b7c047e3b6f62519921825ec254cfde` |
| `VEXBRIDGE_SAFETY_MODEL.md` | Host safety, Brain safety, independent watchdog, and failure/recovery specification | `0.3.0-rc1` | `0c9ea216ce0120f47f7c695b92fab620d6a452bd8c2505e449b6c2497b25bdf3` |
| `STADIA_CONTROLLER_MAPPING.md` | Empirically verified Stadia Controller rev. A mapping and split-arcade mixing equations | `0.3.0-rc1` | `bb59da18d35693dd1029393647141430acc1b576d153d90bbb16c1df56d78ed5` |
| `PHASE3C_SAFETY_AUDIT.md` | Phase 3C safety audit identifying AUD-1 through AUD-6 | `0.3.0-rc1` | `8153180544a87e28a1404e160b182a01eb26fcd44133e07b89d4cbd20df324d8` |
| `PHASE3D_RESULTS.md` | Phase 3D hardening verification report covering host, Phase 2, automated Brain, and live bench tests | `0.3.0-rc1` | `7777177a9159087eb12c9362a3b242c1eebbd9242305adac8293c01988f6edf8` |
| `RELEASE_NOTES.md` | Release notes, tested hardware/software matrix, and known limitations for v0.3.0-rc1 | `0.3.0-rc1` | `e363ad2356cca3a27a186a3522c55816985889b496fe55f0e171b473f461f674` |

## Verification Command

```bash
shasum -a 256 -c <(python3 -c 'import json; [print(x["sha256"] + "  " + x["filename"]) for x in json.load(open("MANIFEST.json"))["files"]]')
```
