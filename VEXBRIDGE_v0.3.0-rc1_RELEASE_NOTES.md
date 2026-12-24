# VEXBridge `v0.3.0-rc1` — Archival Release Notes

**Release Version:** `v0.3.0-rc1` (Non-Actuating Host-Side Release Candidate)
**Release Date:** 2026-12-23
**Independent Audit Status:** **AUDITED & PASSED FOR ARCHIVAL (Phase 3E — `PHASE3E_RELEASE_AUDIT.md`)**
**Integrity Manifest:** `VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256` (16/16 files verified)
**Hardware Scope:** **STRICTLY NON-ACTUATING** — zero motor APIs, zero drivetrain configuration, USB User Port only, placeholder-only Brain state (`target_left`, `target_right`).

---

## 1. Overview

VEXBridge `v0.3.0-rc1` provides a hardened, deterministic host-side bridge from a wired Google Stadia Controller rev. A on macOS to a VEX IQ 2nd Generation Brain running the Phase 2 `#vex:disable=repl` compact stdin safety protocol (Slot 7) over the direct USB CDC-ACM User Port at up to `40 Hz`.

All host-side safety findings from the Phase 3C Safety Audit (`AUD-1`, `AUD-2`, `AUD-3`, `AUD-5`, `AUD-6`) are resolved in `v0.3.0-rc1`, and all 12 core safety invariants were independently verified line-by-line during the Phase 3E Release Audit.

---

## 2. Key Capabilities & Hardening Included in `v0.3.0-rc1`

- **Explicit Startup Disarm (`AUD-6`):** Host always starts disarmed in `SAFE_STOP` (`INIT_DISARMED`), even when the Brain reports `READY`. Requires a connected, GUID-verified Stadia controller, all four stick axes centered (`<= 0.08`), a deliberate fresh **Menu** rising edge, and Brain `OK A` acknowledgment before arming into zero-hold `READY`.
- **Strict E-Stop Priority & Controller Safety:** **B** (button 1), **Stadia** (button 5), keyboard E-stop (`Space`/`s`/`e`/`q`), and controller disconnect (`JOYDEVICEREMOVED` or read failure) immediately force `SAFE_STOP` and transmit `S\n` without waiting for the `25 ms` drive tick. Reconnecting never auto-rearms.
- **Fail-Closed Serial Error Handling (`AUD-1`):** `ConnectionError` and `OSError` on drive TX or RX immediately force host `SAFE_STOP` (`SERIAL_ERROR`), clear pending ACKs, close the dead serial descriptor without faking an `S\n`, and re-raise while the independent Brain `250 ms` watchdog halts Brain state.
- **Idempotent Single-E-Stop Shutdown (`AUD-2`, `AUD-3`):** `shutdown()` transitions host state to `SAFE_STOP` (`SHUTDOWN_ESTOP`), transmits at most one `S\n` (no duplicate in `close()`), reports failed E-stop writes accurately, blocks post-shutdown TX, and is safe to invoke repeatedly.
- **Bounded Latest-State Publisher (`<= 40 Hz`):** Single-frame writes (`max_commands_per_write = 1`, no bursts), timestamp-only `_pending_drives` map (`MAX_PENDING_ACKS = 8`, `PENDING_ACK_TTL_S = 0.50 s`), zero stale drive replay, and automatic sequence floor recovery via `P\n` (`STAT`) after reconnect.
- **Non-Overwriting Timestamped Captures (`AUD-5`):** Default captures resolve relative to `stadia_vexbridge.py` (`DEFAULT_CAPTURE_DIR`) as unique `vexbridge_<YYYYMMDDTHHMMSSZ>_<8hex>.json` files containing `run_id` and `timestamp_utc`. Explicit `--save-json` targets refuse overwrite unless `--overwrite` is supplied.
- **VEX Comm Port Protection:** `find_iq2_user_port()` verifies VEX IQ2 USB VID/PID (`0x2888`/`0x0200`), selects the higher-suffix User Port, checks lock contention via `lsof`, and raises `ValueError` if pointed at the VEX System Communication port.

---

## 3. Verified Hardware, Software & Dependency Baseline

- **Host OS:** macOS arm64 (Apple Silicon)
- **Python:** `3.13.5`
- **External Dependencies (sole package):** `pygame==2.6.1` (`SDL 2.28.4`) — verified in a clean virtual environment (`pip list`: `pip==25.1.1`, `pygame==2.6.1` only; zero `pyserial` dependency)
- **Controller:** Wired `Google LLC — Stadia Controller rev. A` (`VID 0x18D1`, `PID 0x9400`, SDL2 GUID `030068bad11800000094000000016800`)
- **VEX IQ Gen 2 Brain:** `VEXOS_IQ2_1_0_9_0`, MicroPython v1.13 (`IQ2_1_0_0_21`), USB VID `0x2888` / PID `0x0200`, USB User Port (`/dev/cu.usbmodem103`, 115200 8N1 XON/XOFF)
- **Brain Program:** `brain_protocol.py` (Slot 7, placeholder `target_left`/`target_right` only, `250 ms` independent supervisor watchdog)

---

## 4. Verification Record

| Verification Suite | Scope | Result | Key Metrics |
|---|---|---|---|
| Phase 3E Clean-Venv Reproducibility | Clean venv (`pygame==2.6.1`), no Brain | **PASS** | `8/8` syntax, `5/5` imports, `47/47` host tests, `3/3` CLI `--help`, CWD-independent `/tmp` capture checks, `16/16` SHA-256 checksums |
| Phase 3E Safety Invariant Audit | Source-level code audit (`v0.3.0-rc1` + `brain_protocol.py`) | **12 / 12 VERIFIED** | Zero safety defects; zero motor APIs; zero operational Comm-port access |
| Phase 3D Automated Physical Brain | IQ2 Brain (`/dev/cu.usbmodem103`, no motors) | **4 / 4 PASS** | Startup `READY` stays host-disarmed (`0` `D` sent); single-`S\n` shutdown (`9.522 ms`); serial drop → `250 ms` WD; 15 s 40 Hz (`600/600` acked, `21.423 ms` mean RTT, `0` errors) |
| Phase 3D Live Stadia + Brain Bench | Wired Stadia + IQ2 Brain (no motors) | **8 / 8 PASS** | `vexbridge_20261223T213527Z_c2f3fefa.json`: Menu re-arm (`5/5`), off-center reject, stick drive (`441` acked, `0` errors), B & Stadia E-stop, unplug → `SAFE_STOP` (`9.03 ms`), replug stays disarmed, shutdown `7.96 ms` |
| Phase 2 Physical Brain Regression | IQ2 Brain (no motors) | **PASS** | Watchdog `252–257 ms` across malformed/range/stale/`SIGKILL`; `30/40 Hz` zero-error; `50 Hz` ceiling confirmed |
| Phase 3C 10-Min Endurance Baseline | IQ2 Brain at `40.000 Hz` (no motors) | **PASS** | `24,000/24,000` acked, `0` errors/gaps/WD, mean RTT `21.513 ms`, `+0.107 ms` drift |

---

## 5. Known Limitations & Follow-Up Patch Items (`v0.3.0-rc2` / `v0.3.1`)

1. **Non-Actuating Scope:** No motor control, drivetrain mixing on the Brain, or physical robot driving is included in `v0.3.0-rc1`. Any future actuation phase requires separate review and explicit approval.
2. **40 Hz Operating Ceiling:** `MAX_RATE_HZ = 40.0` must not be exceeded; `50 Hz` saturates the IQ2 64-byte USB CDC RX FIFO.
3. **Wired USB Stadia Only:** Bluetooth mode is unsupported; unexpected controller GUIDs are rejected. Triggers (`L2`/`R2`) remain unmapped with a pre-HID `0.0` initialization guard.
4. **IQ2 Platform Constraints:** `AUD-4` (lock-free `rx_in_handler` stdout guard in `brain_protocol.py` because `_thread.allocate_lock()` deadlocks VEX `Thread`s) and missing `brain.buttonCheck` API in `IQ2_1_0_0_21`.
5. **Phase 3E Packaging/Portability Findings (queued for `v0.3.0-rc2` / `v0.3.1`, source left unmodified in `v0.3.0-rc1`):**
   - `AUD-3E-1`: Remove hardcoded developer-machine paths from `test_phase3c_faults.py:521`, `test_phase3d_hardening.py:513`, `stadia_diagnostic.py:674`, and Markdown hyperlinks (core bridge runtime is already portable).
   - `AUD-3E-2`: Bundle a `requirements.txt` (`pygame==2.6.1`) inside the release package.
   - `AUD-3E-3`: Fix minor doc variable-name typo (`placeholder_left_pct` → `target_left`) in `PHASE3D_RESULTS.md`.
   - `AUD-3E-4`: Update legacy Phase 2 `vexbridge_client.py --help` rate hint from `30-50` to `30-40`.
   - `AUD-3E-5`: Route `ConnectionError`/`OSError` in `stadia_vexbridge.py`'s `estop()`/`arm()` branches directly through `_handle_serial_failure()` for immediate dead-fd closure.

---

## 6. Archival Integrity Verification

Verify the archived `v0.3.0-rc1` directory from `/Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/`:

```bash
shasum -a 256 -c VEXBRIDGE_v0.3.0-rc1_MANIFEST.sha256
```
