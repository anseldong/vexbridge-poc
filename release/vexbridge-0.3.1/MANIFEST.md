# VEXBridge Release Manifest — `v0.3.1`

- **Package:** `vexbridge-0.3.1` (Non-Actuating Host-Side Maintenance Release)
- **Version:** `0.3.1` (based on immutable `v0.3.0-rc1`)
- **Generated (UTC):** `2026-12-24T02:55:52Z`
- **Scope:** Host-side runtime modules, pinned `requirements.txt`, automated host regression suites (57 tests), and release documentation (zero motor APIs; VEX Comm port never accessed operationally).

## File Manifest

| Filename | Purpose | Version | SHA-256 Checksum |
|---|---|---|---|
| `requirements.txt` | Pinned external Python dependency (pygame==2.6.1) | `0.3.1` | `e7277bb5a0c03f2c4d5759ea2e139901be458794fbd8ff6194352ef9f39aba9d` |
| `vexbridge_client.py` | Direct USB User Port serial transport, sequence tracking, and framed protocol client (40 Hz max CLI help) | `0.3.1` | `0d66ac81839b433944e743b8c8171c28463aefa837bff2932e9e2cabb2bc307e` |
| `stadia_input_mapper.py` | GUID-verified Stadia Controller rev. A normalization, deadband, split-arcade mixing, and trigger-init guard | `0.3.1` | `0abf09d1545a859e35c98f31a106dfd5f3125efd4450d06a33e05027b1e8edc4` |
| `stadia_safety.py` | Host safety state machine (B/Stadia E-stop, fresh centered Menu re-arm, disconnect handling) | `0.3.1` | `a617741f292d0df648dfd7c654e6cb0bdb8712ce47e5645dfc9d2fe2c644780d` |
| `stadia_vexbridge.py` | Hardened v0.3.1 40 Hz Stadia-to-VEXBridge orchestrator with immediate dead-fd cleanup on E-stop/Arm errors | `0.3.1` | `1cfb6f6abc9a37eaa602437328c106f237a3eb7ad3c36719bda577fc98a59c1c` |
| `stadia_diagnostic.py` | Standalone wired Stadia Controller hardware discovery and verification utility (portable default output) | `0.3.1` | `3e4b1a4029d56e45efda95cfc4ed9a7c66a8b6344f8f939075427a2d33e27b40` |
| `test_phase3b_host.py` | Phase 3B host-only regression test suite (12 tests) | `0.3.1` | `adafc011c296b186051ce4e9c15a70115a9d9514be0a670d893097fa8f8072e2` |
| `test_phase3c_faults.py` | Phase 3C host-only fault-injection regression suite (15 tests; portable __file__ default + --output) | `0.3.1` | `a312c08c78f43f3527b8b30b8fac129ada7757740a8174ae613f6b1c7483550f` |
| `test_phase3d_hardening.py` | Phase 3D host-only hardening and bounded-queue regression suite (20 tests; portable __file__ default + --output) | `0.3.1` | `380a8d63de23ad7576de8b62566f6dfcd3ce8338e5af7a5432db5f4e0eaca20e` |
| `test_phase3f_patch.py` | Phase 3F patch and portability regression suite (10 tests covering AUD-3E-1 through AUD-3E-5) | `0.3.1` | `ef9d62345ad8d28cc642dd5a119ec2a1eeef993bb93adb8cb6c323df2c3640a7` |
| `VEXBRIDGE_ARCHITECTURE.md` | Complete end-to-end system architecture and bounded in-flight frame documentation (relative links) | `0.3.1` | `d7401e746d8127f130a82fe5f486016e4656c6bb22bc15f209d475f2aaf00b10` |
| `VEXBRIDGE_SAFETY_MODEL.md` | Host safety, Brain safety, independent watchdog, and failure/recovery specification | `0.3.1` | `0c9ea216ce0120f47f7c695b92fab620d6a452bd8c2505e449b6c2497b25bdf3` |
| `STADIA_CONTROLLER_MAPPING.md` | Empirically verified Stadia Controller rev. A mapping and split-arcade mixing equations (relative links) | `0.3.1` | `249d6b948ac82105a3904d9316fc12ec94abc37c2a57339b35773b9a4d44468f` |
| `PHASE3C_SAFETY_AUDIT.md` | Phase 3C safety audit identifying AUD-1 through AUD-6 (relative links) | `0.3.1` | `e1334bc6804c49e18e3ea62c96f342849e90ca54cde7982280bdf7d529c96b38` |
| `PHASE3D_RESULTS.md` | Phase 3D hardening verification report (corrected Brain placeholder variable names target_left/target_right) | `0.3.1` | `910f98e4c46025220bb4fdc7d85ae7ef8e29b4a718875d6f2995af6156acf7c0` |
| `RELEASE_NOTES.md` | Release notes for VEXBridge v0.3.1 maintenance release | `0.3.1` | `d1d60634a9ab866aed305a47364330d582cebe85a368ae6168a8eb313cb27159` |

## Verification Command

```bash
shasum -a 256 -c <(python3 -c 'import json; [print(x["sha256"] + "  " + x["filename"]) for x in json.load(open("MANIFEST.json"))["files"]]')
```
