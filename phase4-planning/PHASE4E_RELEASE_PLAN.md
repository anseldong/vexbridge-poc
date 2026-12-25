# VEXBridge Phase 4E — Release Engineering Plan & Master Roadmap

**Document ID:** `VEXBRIDGE-P4E-REL-001`  
**Revision:** **`Rev 2.1`** *(Consolidated Post-Audit & Third-Pass Review Release Plan — Incorporating `C-1`..`C-12`, `AUD-R2-01`..`08`, and `C3-01`..`C3-10`)*  
**Status:** Consolidated Release & Documentation Plan Only (Planning Only — Pending Human Approval, Pre-Implementation)  
**Target Release Track:** `v0.4.0-rc1` → `v0.4.0` (First Actuating VEX IQ Gen 2 Drivetrain Release, `30.0 Hz` Default)  
**Immutable Predecessor Releases:** `v0.3.0-rc1` (`16/16` SHA-256), `v0.3.1` (`18/18` SHA-256, strictly non-actuating)  
**Date:** 2026-12-23  

---

## Revision History

| Revision | Date | Summary of Changes | Review Basis |
|---|---|---|---|
| `Rev 1.0` | 2026-12-23 | Initial Phase 4E release engineering plan, package manifest, reproducible env, 3-tier regression suite, safety audit gate, hardware matrix, release notes template, roadmap, acceptance checklist. | Phase 4E Initial Planning |
| `Rev 2.0` | 2026-12-23 | Synchronized with Phase 4C corrections (`C-1`..`C-12`), `30.0 Hz` default, `18/18` SACs, `CFG` `1.1-motor`/`MOTOR` gate. | `PHASE4C_INDEPENDENT_REVIEW.md` |
| **`Rev 2.1`** | **2026-12-23** | **Consolidated all Audit-2 (`AUD-R2-01`..`08`) and Third-Pass (`R3-01`..`R3-11` / `C3-01`..`C3-10`) release & regression fixes:** (1) Resolved `v0.3.1` regression compatibility (`C3-07`: immutable `release/vexbridge-0.3.1/` stays `57/57`, while `release/vexbridge-0.4.0/tests/` carries ported 57-case regression suites using `placeholder_mode=True`/`allow_40hz=True` & explicit `PYTHONPATH=host` import contract); (2) Updated static AST audit rules & release notes template for `C3-01`..`C3-10` (`"\nS\n"`, `configure_all()` on `A <seq>`, `_cfg_verified`, per-side zero `stop(BRAKE)`, `SAC-07a`/`SAC-07b`, asymmetric `dt_ms` slew, `OK D` scaled echo, edge-triggered `EVT MOTOR_FAULT`, `ioreg` VID/PID port binding); (3) Preserved immutable `PHASE4C_INDEPENDENT_REVIEW.md` and `PHASE4_THIRD_PASS_REVIEW.md` in archival policy; (4) Updated Master Roadmap & Release Acceptance Checklist for `Rev 2.1` + `PHASE4_HUMAN_APPROVAL_CHECKLIST.md`. | `PHASE4_REVISION_AUDIT.md`, `PHASE4_THIRD_PASS_REVIEW.md` |

---

## Provenance & Verification Legend

- **`[DOC]`** — Official VEX Robotics documentation (`api.vex.com/iq2/home/python`, `kb.vex.com`) and `IQ2_1_0_0_21` SDK.
- **`[EVIDENCE]`** — Established VEXBridge release practices (`PHASE3E_RELEASE_AUDIT.md`, `PHASE3F_RESULTS.md`, `VEXBRIDGE_v0.3.1_MANIFEST.sha256`).
- **`[HYPOTHESIS]`** — Proposed target values/behaviors contingent on Phase 4D physical verification results.

---

## 1. Versioning Strategy & Compatibility Coupling

| Version Tier | Meaning in VEXBridge | Example |
|---|---|---|
| **`0.3.x`** | Non-actuating host + placeholder Brain protocol (`brain_protocol.py`, `target_left`/`target_right`) `[EVIDENCE]` | `v0.3.0-rc1`, `v0.3.1` (preserved permanently immutable) |
| **`0.4.0-alpha.N`** | Internal Stage 1–3 bench/elevated prototypes (NOT releasable) | `v0.4.0-alpha.1` |
| **`0.4.0-rc1`** | First actuating Release Candidate after passing Stages 0–5 (`T4D-001`..`T4D-034`, `T4D-002b`, `T4D-009b`), frozen for Phase 4E audit | `release/vexbridge-0.4.0-rc1/` |
| **`0.4.0`** | Formal verified actuating release after passing independent pre-release audit with zero open CRITICAL/HIGH findings | `release/vexbridge-0.4.0/` |
| **`0.4.x` (Patch)** | Bug fixes, portability, documentation, or non-breaking safety polish | `v0.4.1` |
| **`0.5.0`+** | Future scope (mechanisms/claws, verified audio alerts, wireless link — out of scope for Phase 4) | `v0.5.0` |

### Host-to-Brain Compatibility Handshake (`C-5`, `C3-04`)
- Brain responds to `C\n` with 11-token `CFG 1.1-motor MOTOR <boot_id> <topology> <l_ports> <r_ports> <speed_cap> <torque_cap> <slew_pct_s> <brake_mode>\n`.
- Host `v0.4.0` tracks `self._cfg_verified` (`False` on init, `EVT READY`, `ERR NOT_ARMED`, `ACK_TIMEOUT`, and reconnect) and validates `proto_ver == "1.1-motor"` + `mode == "MOTOR"` before any `A <seq>` arming (refusing legacy/mismatched Brains unless launched with `--placeholder-mode`).
- Brain preserves 14-token `STAT` wire compatibility (`vexbridge_client.py:257` `[EVIDENCE]`). `OK D` echoes proportionally scaled targets `(scaled_l, scaled_r)` (`AUD-R2-03` baseline; subject to human sign-off).

---

## 2. Source & Firmware Package Manifests (`C3-07` Import Contract)

`release/vexbridge-0.4.0/` bundles **both** host modules and paired Brain firmware, cryptographically locked via SHA-256:

```text
release/vexbridge-0.4.0/
├── host/
│   ├── vexbridge_client.py            # ioreg VID/PID binding, IXON=0, no tcdrain(), <=50ms TX, '\nS\n', C/M
│   ├── stadia_input_mapper.py         # Unchanged from v0.3.1
│   ├── stadia_safety.py               # Hardened safety controller (+ ACK_TIMEOUT, BRAIN_RESET, motor fault)
│   ├── stadia_vexbridge.py            # v0.4.0 bridge (30 Hz default, _cfg_verified, EVT handling, SIGHUP/SIGTSTP)
│   ├── stadia_diagnostic.py           # Portable controller mapping wizard
│   └── requirements.txt               # Pinned dependencies (pygame==2.6.1)
├── brain/
│   ├── brain_motor_bridge.py          # Single-file IQ2 firmware (8-slot SPSC + single-threaded main() + HAL)
│   └── DRIVETRAIN_PROFILES.md         # Verified port/polarity profile guide (2-motor & 4-motor)
├── tests/
│   ├── _path_setup.py                 # Portable sys.path helper resolving ../host via __file__ (C3-07)
│   ├── test_phase3b_host.py           # Ported 12 legacy safety unit tests (placeholder_mode=True)
│   ├── test_phase3c_faults.py         # Ported 15 legacy fault tests (placeholder_mode=True, allow_40hz=True)
│   ├── test_phase3d_hardening.py      # Ported 20 legacy hardening tests (placeholder_mode=True, allow_40hz=True)
│   ├── test_phase3f_patch.py          # Ported 10 portability/patch tests (BRIDGE_VERSION == "0.4.0")
│   └── test_phase4_host.py            # New Phase 4 host + mocked Brain/SPSC/HAL tests (T4D-002..006)
├── docs/
│   ├── VEXBRIDGE_ARCHITECTURE.md      # Final v0.4.0 architecture (from PHASE4A Rev 2.1 + Stage 1-5 evidence)
│   ├── VEXBRIDGE_SAFETY_MODEL.md      # Final v0.4.0 safety model (Tier 1–4 safeguards & 18 SACs)
│   ├── STADIA_CONTROLLER_MAPPING.md   # Preserved empirical Stadia mapping
│   ├── PHYSICAL_SETUP_AND_SAFETY.md   # Operator manual: arena, tether, polarity, caffeinate, FW sync, rollback
│   ├── PHASE4D_VERIFICATION_REPORT.md # Signed physical verification report (T4D-001..T4D-034 + 002b/009b)
│   ├── PHASE4E_RELEASE_AUDIT.md       # Independent pre-release audit report
│   └── RELEASE_NOTES.md               # In-package v0.4.0 release notes
├── MANIFEST.json                      # Machine-readable SHA-256, version, proto_ver, VEXos/VM/rate pin
└── MANIFEST.md                        # Human-readable manifest & verification commands
```

- **Import Contract (`C3-07`):** Every test in `release/vexbridge-0.4.0/tests/` resolves `../host` via `os.path.dirname(os.path.abspath(__file__))` (and supports `PYTHONPATH=host`) so tests execute cleanly from `/tmp` with `PYTHONDONTWRITEBYTECODE=1` and zero hardcoded paths (`AUD-3E-1` `[EVIDENCE]`).
- **External Archival Manifest:** `VEXBRIDGE_v0.4.0_MANIFEST.sha256` covers every file inside `release/vexbridge-0.4.0/` (`shasum -a 256 -c`).

---

## 3. Reproducible Environment Specification

| Layer | Pinned Requirement | Verification Command |
|---|---|---|
| **Host OS** | macOS arm64 (Apple Silicon) | `uname -m && sw_vers` |
| **Python Runtime** | Python `3.13.x` (verified `3.13.5`) | `python3 --version` |
| **Python Packages** | `host/requirements.txt`: strictly `pygame==2.6.1` (`SDL 2.28.4`), zero third-party serial packages | `pip install -r host/requirements.txt && pip list --format=freeze` |
| **VEX IQ2 Firmware & VM** | `VEXOS_IQ2_1_0_9_0`, VM `IQ2_1_0_0_21` (`MicroPython v1.13`, `sdk 1.0.9.1`) | Brain Settings / `vexcom` manifest |
| **Smart Motor Firmware (`C-11`)** | Aligned via VEXos Utility **"Update All Components"** with all drivetrain motors connected | Recorded in Pre-Test Inspection Log |
| **Host Hygiene (`C-9`)** | VS Code closed (`lsof` clear), host launched via `caffeinate -d -i` | `lsof /dev/tty.usbmodem* /dev/cu.usbmodem*` returns empty |

---

## 4. Regression & Verification Suite Architecture (`C3-07`)

Every `v0.4.x` release candidate MUST pass **three distinct regression tiers** before tagging:

1. **Tier A — Clean-Venv Host Automated Suite (Zero Hardware, Isolated `/tmp` Copy, `PYTHONDONTWRITEBYTECODE=1`):**
   - Immutable baseline check: `release/vexbridge-0.3.1/` passes `57 / 57 PASS` (`18/18` SHA-256 OK).
   - Ported `release/vexbridge-0.4.0/tests/` suite (`PYTHONPATH=host` + `_path_setup.py`):
     - `test_phase3b_host.py`: `12 / 12 PASS`
     - `test_phase3c_faults.py --no-save`: `15 / 15 PASS`
     - `test_phase3d_hardening.py --no-save`: `20 / 20 PASS`
     - `test_phase3f_patch.py`: `10 / 10 PASS`
     - `test_phase4_host.py --no-save`: `100% PASS` (`T4D-002`, `T4D-002b`, `T4D-003`, `T4D-004`, `T4D-005`, `T4D-006`).
2. **Tier B — Static & Packaging Integrity Checks:**
   - `ast.parse` syntax check on `100%` of host, Brain, and test `.py` files.
   - Zero hardcoded developer paths (`/Users/...`); zero broken relative Markdown links.
   - Zero operational VEX Comm port access; `ioreg` VID/PID port binding and Comm-port refusal guard intact (`C3-10`).
   - Static AST audit verifying:
     - Zero `Motor`/`state`/`watchdog`/`sys.stdout` access inside `rx_loop` (`C-1` / `SAC-02`);
     - `configure_all()` invoked on `INIT` AND `A <seq>` (`C3-03`);
     - Explicit `VelocityUnits.PERCENT` and explicit `BrakeType.BRAKE`/`COAST` (zero `HOLD`, zero `spin(..., 0, ...)`, `C3-05`);
     - Zero `play_sound`/`play_note`/`SoundType`/`buttonCheck` references (`C-12`);
     - Zero `termios.tcdrain` or `IXON`/`IXOFF` in `vexbridge_client.py` (`C-3`) and `"\nS\n"` E-stop flush (`C3-02`).
   - `100%` SHA-256 verification of `v0.4.0`, `v0.3.1` (`18/18`), and `v0.3.0-rc1` (`16/16`).
3. **Tier C — Supervised Physical Hardware Verification Evidence (Stages 1–5 Sign-Off):**
   - Archived non-overwritten timestamped JSON captures + 60 fps video clips + ruler stopping-distance logs covering `T4D-007`..`T4D-034` and `T4D-009b`, linked in `PHASE4D_VERIFICATION_REPORT.md`.

---

## 5. Independent Pre-Release Safety Audit Gate

No `v0.4.0` release may be tagged until an independent read-only audit (modeled on `PHASE3E_RELEASE_AUDIT.md` `[EVIDENCE]`) verifies:
1. All 12 legacy `v0.3.1` safety invariants preserved.
2. All 18 Phase 4B (`Rev 2.1`) Safety Acceptance Criteria (`SAC-01`..`SAC-18`, incl. `SAC-07a`/`SAC-07b`) backed by passing evidence.
3. All `C-1`..`C-12`, `AUD-R2-01`..`08`, and `C3-01`..`C3-10` items verified closed in `PHASE4_REVISION_TRACEABILITY.md`.
4. Operator documentation explicitly states software E-stop is NEVER sufficient alone and details all Tier 4 safeguards, VS Code closure, `caffeinate`, Smart Motor firmware alignment, and rollback steps.
5. Zero files modified during audit; any `CRITICAL` or `HIGH` finding forces `NO-GO` and a new `-rc` cycle.

---

## 6. Hardware Compatibility Matrix

| Component | Verified / Supported Configuration | Unsupported / Out of Scope | Provenance |
|---|---|---|---|
| **Host OS / Python / Gamepad** | macOS arm64, Python `3.13.5`, `pygame 2.6.1` (`SDL 2.28.4`) | Windows, Linux, Intel macOS, unpinned `pygame` | `[EVIDENCE]` |
| **Controller** | Wired USB-C `Google LLC — Stadia Controller rev. A` (`GUID 030068ba...`) | Stadia Bluetooth, Xbox, PlayStation, generic HID (rejected) | `[EVIDENCE]` |
| **Robot Brain** | VEX IQ 2nd Gen Brain (`VEXOS_IQ2_1_0_9_0`, VM `IQ2_1_0_0_21`) | VEX IQ 1st Gen, VEX V5, VEX EXP | `[EVIDENCE]` & `[DOC]` |
| **USB Interface** | Higher IQ2 `IOCalloutDevice` (`VID 0x2888/PID 0x0200`, `115200 8N1`, `IXON=0`, no `tcdrain()`) | Lower IQ2 Comm port (refused), wireless radio | `[EVIDENCE]` & `[HYPOTHESIS]` |
| **Battery** | VEX IQ 7.2 V, 2,000 mAh Li-ion (Gen 2); proposed `6600/6000 mV` policy (`[HYPOTHESIS]`) | USB-only power (cannot drive motors); depleted battery | `[DOC]` & `[HYPOTHESIS]` |
| **Motors** | 2- or 4-motor differential wheeled drivetrain (IQ Smart Motors, 120 RPM, aligned VEXos FW) | Holonomic drivetrains, lifts/arms/claws (`v0.5.0+`) | `[DOC]` & `[HYPOTHESIS]` |
| **Control Rate** | **`30.0 Hz` default** (`C-2`); `40.0 Hz` ONLY if `>= 60 s` live-motor gate passes | `>= 50.0 Hz` (saturates 64 B RX FIFO) | `[EVIDENCE]` & `[HYPOTHESIS]` |

---

## 7. Known Limitations (Disclosed in `v0.4.0` Release Notes)

1. **Wired USB-C Tether Required:** Motion physically constrained to a supervised flat-floor containment arena (`<= 0.75 × tether`) with strain relief; wireless unsupported.
2. **No Hardware WDT Exposed to IQ2 MicroPython (`RISK-02`):** Software watchdog (`<= 275 ms`) protects against host/USB/protocol failures; C-level Brain VM lockup requires physical Brain `X` button or battery pull.
3. **No Software Brain-Button E-Stop or Audio Alerts in MVP (`C-12`):** `buttonCheck` and `play_sound()` excluded from MVP; local physical stop relies on VEXos `X` button `[DOC]` and battery latch.
4. **No Automatic Mechanical Polarity Detection:** Elevated-block polarity verification (`T4D-022`) is mandatory after any mechanical rewiring.
5. **Conservative `30.0 Hz` Default Rate (`C-2`):** Preserves USB CDC RX FIFO headroom under live motor I/O without modifying wire framing.
6. **VS Code Port-Lock Bug & App Nap (`C-9`):** VS Code must remain closed (`lsof` clear) and host must launch under `caffeinate -d -i`.

---

## 8. Proposed `v0.4.0` Release Notes Template

```markdown
# VEXBridge v0.4.0 — Release Notes (Actuating VEX IQ Gen 2 Drivetrain Release)

**Release Version:** v0.4.0 (Verified Actuating Release — Wired USB Tethered Teleoperation)
**Release Date:** <YYYY-MM-DD>
**Predecessor Baselines (Immutable):** v0.3.0-rc1 (16/16 SHA-256), v0.3.1 (18/18 SHA-256, non-actuating)
**Archival Manifest:** VEXBRIDGE_v0.4.0_MANIFEST.sha256 (<N>/<N> SHA-256 verified)
**Paired Brain Firmware:** brain/brain_motor_bridge.py (PROTO_VER 1.1-motor, mode=MOTOR, IQ2_1_0_0_21, VEXOS_IQ2_1_0_9_0)

## 1. Summary
First physically verified actuating release of VEXBridge connecting a wired Google Stadia Controller
rev. A via macOS to a VEX IQ 2nd Generation Smart Motor differential drivetrain at 30.0 Hz default.

## 2. Key Engineering & Safety Changes Since v0.3.1 (Consolidated Rev 2.1)
- Brain (`brain_motor_bridge.py`): 8-slot lock-free SPSC ring + single-threaded `main()` ownership
  (eliminating dual-writer state races and AUD-4); immediate `stop_all(BRAKE)` on batch `"S"` with
  FIFO-up-to-`"S"` and post-`"S"` `A`/`D` preemption; boots strictly `SAFE_STOP("BOOT")`; re-applies
  `configure_all()` (`set_max_torque`, `set_stopping`) on `INIT` & every `A <seq>`; symmetric
  proportional `max_speed_pct` scaling (`OK D` echoes scaled values); per-side zero `stop(BRAKE)`;
  asymmetric `dt_ms`-based slew (`800%/s` decel, `200%/s` accel, `0`-tick stop bypass); fast per-motor
  `installed()` check with edge-triggered `EVT MOTOR_FAULT`; two-tier debounced battery (`>=6600 mV`
  arm, 3x `<6000 mV` runtime) & `55/50 C` thermal cutoff; wrap-safe `elapsed_ms_safe()` & safe GC;
  zero `play_sound()`/`buttonCheck` calls.
- Host (`host/`): 30.0 Hz default rate; `ioreg` VID/PID port binding; non-blocking TX (`IXON=0`, no
  `tcdrain()`, `<=50 ms` cap); `"\nS\n"` E-stop recovery framing; `_cfg_verified` gate across init,
  reboots, and faults; exact 300 ms `ACK_TIMEOUT` (fire-and-forget `"\nS\n"`); auto `M\n` on
  `ERR HW_FAULT`; `SIGINT`/`SIGTERM`/`SIGHUP`/`SIGTSTP` clean shutdown.

## 3. Verification Summary
- Host Clean-Venv Regression: v0.3.1 57/57 intact + v0.4.0 <57 + M> / <57 + M> PASS
- Physical Verification (Stages 1–5): T4D-007..T4D-034 + T4D-009b ALL PASS
  - Verified rate: <30.0 / 40.0> Hz | E-stop: <X> ms | WD: <250–275> ms
  - Unplug SW react (`SAC-07a`): <Y> ms | Physical unplug (`SAC-07b`): <Z> ms
  - Floor stopping distances (30%/50%/75%/100%): <A/B/C/D> cm (0 tip-over)
- Independent Pre-Release Audit: PASS (18/18 SACs + 12/12 legacy invariants verified)

## 4. Safety Warning & Rollback
- Software E-stop is NEVER sufficient alone; follow docs/PHYSICAL_SETUP_AND_SAFETY.md.
- Instant rollback: switch Brain to Slot 7 (`brain_protocol.py`) & run `release/vexbridge-0.3.1/`.
```

---

## 9. Rollback & Archival Strategy

1. **Immutable Historical Records:** `release/vexbridge-0.3.0-rc1/`, `release/vexbridge-0.3.1/`, `VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256`, `VEXBRIDGE_v0.3.1_MANIFEST.sha256`, Slot 7 `brain_protocol.py`, `phase4-planning/PHASE4C_INDEPENDENT_REVIEW.md`, and `phase4-planning/PHASE4_THIRD_PASS_REVIEW.md` are **permanently preserved untouched**.
2. **Git Tagging & Capture Archival:** Annotated git tags `v0.4.0-rc1` and `v0.4.0` commit `release/vexbridge-0.4.0/`, `VEXBRIDGE_v0.4.0_MANIFEST.sha256`, and all Stage 1–5 JSON logs, stopping-distance sheets, and video links.
3. **Field Rollback (`< 60 seconds`):** Press Brain `X` button → switch Brain to **Slot 7 (`vexbridge_poc`)** → verify `VEXBRIDGE_v0.3.1_MANIFEST.sha256` (`18/18 OK`) → run `release/vexbridge-0.3.1/`.

---

## 10. Complete Phase 4 Master Roadmap (Rev 2.1)

```mermaid
flowchart LR
    P41["Phase 4A–4C (Rev 1.0)<br/>Plan + Independent Review<br/>(COMPLETE — 12 Findings)"]
    P42["Rev 2.0 + Audit 2 +<br/>Third-Pass Review<br/>(COMPLETE — R3-01..11)"]
    P43["Rev 2.1 Consolidation<br/>All C-1..12, AUD-R2, C3-01..10<br/>+ Approval Checklist<br/>(COMPLETE — STOP HERE)"]
    GATE_H{"HUMAN APPROVAL GATE<br/>Sign Off Checklist &<br/>Provide Chassis Spec HW-Q11"}
    IMP0["Implementation & Stage 0<br/>Code v0.4.0 + brain_motor_bridge.py<br/>T4D-001..T4D-006"]
    VER1["Phase 4D Stage 1<br/>Physical Brain (Zero Motors)<br/>T4D-007..013 + T4D-009b"]
    VER2["Phase 4D Stages 2–3<br/>Single Motor & Elevated Chassis<br/>T4D-014..026 (30 Hz Default)"]
    VER4["Phase 4D Stages 4–5<br/>Supervised Floor Arena<br/>T4D-027..034"]
    AUD["Phase 4E Audit<br/>Freeze v0.4.0-rc1 &<br/>Independent Read-Only Audit"]
    REL["Formal Release<br/>v0.4.0 Tagged &<br/>Archived"]

    P41 --> P42 --> P43 --> GATE_H
    GATE_H -->|Approved| IMP0 --> VER1 --> VER2 --> VER4 --> AUD --> REL
```

| Milestone | Scope & Deliverables | Entry Gate | Exit Gate | Status |
|---|---|---|---|---|
| **M1: Initial Plan & 4C Review (`Rev 1.0`)** | 4A–4E initial docs + 4C Independent Review (`REV-01`..`12`) | `v0.3.1` verified | 12 findings logged | **COMPLETE** |
| **M1b: `Rev 2.0`, Audit 2 & Third-Pass Review** | `Rev 2.0` + `PHASE4_REVISION_AUDIT.md` + `PHASE4_THIRD_PASS_REVIEW.md` | M1 complete | `AUD-R2-01..08` & `R3-01..11` logged | **COMPLETE** |
| **M1c: `Rev 2.1` Consolidated Planning Package** | Consolidated 4A/4B/4D/4E `Rev 2.1`, RTM `Rev 2.1`, Audit `Rev 2.1`, Changelog, Human Approval Checklist | M1b complete | Zero contradictions; `4C` & `Rev3` immutable | **COMPLETE (STOP & AWAIT APPROVAL)** |
| **M2: Human Approval & Target Chassis Spec** | Human signs `PHASE4_HUMAN_APPROVAL_CHECKLIST.md` & supplies `HW-Q11` chassis map | M1c delivered | Signed approval + chassis spec locked | **PENDING HUMAN** |
| **M3: Implementation & Stage 0 (`T4D-001`..`006`)** | Author `v0.4.0` host + `brain_motor_bridge.py` + `test_phase4_host.py` | M2 approved | `100%` Stage 0 clean-venv PASS | Not Started |
| **M4: Stage 1 Brain-Only Probes (`T4D-007`..`013`, `009b`)** | Execute zero-motor IQ2 probes on dedicated non-Slot-7 slot | M3 passed | `HW-Q1, Q2, Q4, Q7, Q8, Q10` resolved | Not Started |
| **M5: Stages 2–3 Bench & Elevated (`T4D-014`..`026`)** | Supervised unloaded motor → elevated chassis (`30.0 Hz` default) | M4 passed | `HW-Q3, Q5, Q6, Q9` resolved; `60 s` endurance PASS | Not Started |
| **M6: Stages 4–5 Supervised Floor (`T4D-027`..`034`)** | 2-person floor containment arena (`30%` → `100%` speed) | M5 passed | All `18/18` SACs (`07a`/`07b` incl.) PASS | Not Started |
| **M7: Phase 4E Release Audit & `v0.4.0` Tag** | Package `release/vexbridge-0.4.0/`, independent audit, SHA-256 archival | M6 passed | `0` CRITICAL/HIGH findings; `v0.4.0` tagged | Not Started |

---

## 11. Proposed Release Acceptance Checklist (`v0.4.0`)

- [ ] Human approval recorded on `PHASE4_HUMAN_APPROVAL_CHECKLIST.md` prior to implementation.
- [ ] All `C-1`..`C-12`, `AUD-R2-01`..`08`, and `C3-01`..`C3-10` verified implemented and traced in `PHASE4_REVISION_TRACEABILITY.md`.
- [ ] Static AST audit confirms: zero `Motor`/`state`/`watchdog`/`stdout` in `rx_loop`; `configure_all()` on `INIT` & `A <seq>`; explicit `PERCENT` & `BRAKE`/`COAST` (zero `HOLD`, zero `spin(0)`); zero `play_sound`/`buttonCheck`; zero `tcdrain`/`IXON`/`IXOFF`; `"\nS\n"` E-stop flush; `ioreg` VID/PID port binding & Comm-port refusal.
- [ ] Clean-venv host suites pass `100%` from `/tmp` (immutable `v0.3.1` `57/57` + ported `v0.4.0` `57/57` + `test_phase4_host.py`).
- [ ] Stage 1 (`T4D-007`..`013`, `009b`), Stages 2–3 (`T4D-014`..`026`), and Stages 4–5 (`T4D-027`..`034`) passed with archived JSON, ruler logs, and 60 fps video.
- [ ] All `18 / 18` Safety Acceptance Criteria (`SAC-01`..`SAC-18`, incl. `SAC-07a`/`SAC-07b`) and `12 / 12` legacy invariants signed off.
- [ ] Independent read-only release audit (`PHASE4E_RELEASE_AUDIT.md`) verdict **PASS** (`0` CRITICAL/HIGH).
- [ ] `MANIFEST.json`, `MANIFEST.md`, and `VEXBRIDGE_v0.4.0_MANIFEST.sha256` verify `100% OK`; `v0.3.0-rc1` (`16/16`), `v0.3.1` (`18/18`), Slot 7 `brain_protocol.py`, `PHASE4C_INDEPENDENT_REVIEW.md`, and `PHASE4_THIRD_PASS_REVIEW.md` verified unmodified.
- [ ] Explicit human sign-off recorded to promote `v0.4.0-rc1` → `v0.4.0`.

---

*End of Phase 4E Release Plan & Master Roadmap (`VEXBRIDGE-P4E-REL-001 Rev 2.1`). Planning consolidation only; implementation NOT authorized.*
