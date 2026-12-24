# VEXBridge — System Architecture (`v0.3.0-rc1`)

**Scope:** Non-actuating release candidate (placeholder Brain state only; zero motors or actuators connected).  
**Last Verified:** 2026-12-23

---

## 1. End-to-End Signal Flow

```mermaid
flowchart LR
    CTRL["Google Stadia Controller rev. A<br/>(USB-C HID · VID 0x18D1 / PID 0x9400)"]
    PG["pygame 2.6.1 / SDL 2.28.4<br/>(GUID-filtered, instance_id-tracked)"]
    MAP["stadia_input_mapper.py<br/>(Y-invert, 0.08 deadband, split-arcade mix,<br/>TriggerInitGuard, rising-edge buttons)"]
    SAFE["stadia_safety.py<br/>(SAFE_STOP / READY / ACTIVE,<br/>E-stop priority, centered-stick Menu re-arm)"]
    BRIDGE["stadia_vexbridge.py<br/>(<=40 Hz single-frame publisher,<br/>bounded pending ACK map, AUD-1..6)"]
    SER["vexbridge_client.py<br/>(Direct POSIX termios 115200 8N1 XON/XOFF)"]
    USB["macOS USB CDC User Port<br/>(/dev/cu.usbmodem103)"]
    BRAIN["VEX IQ 2nd Gen Brain<br/>(brain_protocol.py · #vex:disable=repl)"]
    PLACE["Placeholder State Variables<br/>(target_left, target_right — NO MOTORS)"]
    WD["Independent Brain Watchdog<br/>(main thread · 250–275 ms -> SAFE_STOP)"]
    LCD["5 Hz Brain LCD Telemetry<br/>(FontType.MONO12 · 2 staggered rows)"]

    CTRL --> PG --> MAP --> SAFE --> BRIDGE --> SER --> USB --> BRAIN
    BRAIN --> PLACE
    BRAIN -.->|115200 baud OK/STAT/ERR/EVT| USB
    WD -->|Independent safety stop| PLACE
    BRAIN -.->|Reads globals only| LCD
```

---

## 2. Verified Hardware & Software Baseline

| Component | Exact Tested Version / Identity |
|---|---|
| **Host OS** | macOS (Apple Silicon / arm64) |
| **Python Runtime** | Python `3.13.5` (`/Users/anseldong/miniconda3/bin/python3`) |
| **Gamepad Stack** | `pygame 2.6.1` (`SDL 2.28.4`) |
| **Controller Hardware** | `Google LLC — Stadia Controller rev. A` (USB-C wired; Bluetooth excluded) |
| **Controller USB / GUID** | `VID 0x18D1` / `PID 0x9400` / `bcdDevice 0x0100` · SDL2 GUID `030068bad11800000094000000016800` |
| **Robot Brain** | VEX IQ 2nd Generation Brain (`AnselVEXIQGen2Brain`, ID `0x0BCD5ACC`) |
| **Brain USB Enumeration** | `VID 0x2888` (`10376`) / `PID 0x0200` (`512`) · User Port `/dev/cu.usbmodem103` |
| **Brain Firmware** | `VEXOS_IQ2_1_0_9_0` |
| **Brain Python VM** | `IQ2_1_0_0_21` (`MicroPython v1.13-391-g8d2c530fa-dirty on 2025-05-27; Vex IQ2 with Cortex M4`) |
| **Brain Program Slot** | Slot 7 (`vexbridge_poc`; pre-existing Slots 1, 2, 4, 5, 6, 8 preserved) |
| **Motors / Actuators** | **None connected** (placeholder variables `target_left`, `target_right` only) |

---

## 3. Layer-by-Layer Responsibilities

### 3.1 Input Acquisition & Normalization ([stadia_input_mapper.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_input_mapper.py))
- Strictly enforces SDL2 GUID `030068bad11800000094000000016800`; any other controller GUID is explicitly rejected and logged.
- Tracks the active controller dynamically by SDL `instance_id` (not device index 0), handling `JOYDEVICEREMOVED` and `JOYDEVICEADDED` hot-plug events cleanly.
- Normalizes Left Stick Y (`axis 1`, inverted so up = `+1.0`) and Right Stick X (`axis 2`, right = `+1.0`) with configurable `0.08` deadband and linear rescaling `[0.08, 1.0] → [0.0, 1.0]`.
- Split-arcade mixer:
  - `left_pct = clamp_int(round(clamp(forward + turn, -1, 1) * 100), -100, 100)`
  - `right_pct = clamp_int(round(clamp(forward - turn, -1, 1) * 100), -100, 100)`
- Triggers L2 (`axis 4`) and R2 (`axis 5`) are **not mapped to drive**. `TriggerInitGuard` treats SDL2's synthetic pre-HID `0.0` reading as invalid (`None`) until a real HID packet establishes resting state `<= -0.80` (and resets across controller reconnects).

### 3.2 Host Safety State Machine ([stadia_safety.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_safety.py))
- States: `SAFE_STOP` (default/startup), `READY` (armed zero-output hold), `ACTIVE` (40 Hz live drive).
- Evaluates every poll in strict priority order:
  1. E-Stop (`B` = button 1, `Stadia` = button 5, or keyboard `Space`/`s`/`e`/`Esc`)
  2. Controller disconnect (`JOYDEVICEREMOVED` or HID read failure)
  3. Controller reconnect (holds `SAFE_STOP`, never auto-rearms)
  4. Explicit re-arm (`Menu` = button 6 rising edge + connected controller + all 4 stick axes within `0.08` of center)
  5. `READY` zero-output hold until stick deflection
  6. `ACTIVE` latest-state drive

### 3.3 Host Publisher & Outstanding Frame Architecture ([stadia_vexbridge.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/stadia_vexbridge.py))
- **Rate cap:** Hard maximum `40.0 Hz` (`25 ms` minimum interval); refuses `--rate > 40.0`. One newline-terminated frame per `send_raw()` call; zero multi-command bursts.
- **Outstanding ACK tracking (`_pending_drives`):**
  - Stores **only** `{seq: t_send_perf_counter}` timestamps for RTT telemetry — **never** stores `(left_pct, right_pct)` payloads and **never** retransmits or replays any command.
  - Strictly bounded to `MAX_PENDING_ACKS = 8` with `PENDING_ACK_TTL_S = 0.50 s` pruning on every tick (`_prune_pending_drives`). Normal 40 Hz steady-state in-flight depth is `1–2` frames (verified across 24,000 frames in Phase 3C endurance).
  - Cleared immediately on E-stop, Re-Arm, Serial Error, Brain Watchdog, and Shutdown.
  - Arriving late `OK D` lines after an E-stop cannot alter host `SAFE_STOP`, cannot flip Brain state mirror, and cannot trigger any drive transmission.
- **Sequence synchronization:** `VEXBridgeSerialClient.ping()` syncs `client.seq = max(client.seq, stat.last_seq)` on connect/reconnect, so every post-failure `A <seq>` and `D ... <seq>` strictly exceeds the Brain's `last_valid_seq`.
- **Timestamped captures (AUD-5):** Every session generates a unique `run_id` (`vexbridge_<YYYYMMDDTHHMMSSZ>_<8hex>`) and `timestamp_utc` and refuses to overwrite existing files unless `--overwrite` is explicitly passed.

### 3.4 Direct USB Serial Transport ([vexbridge_client.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/vexbridge_client.py))
- Opens macOS USB CDC-ACM User Port (`/dev/cu.usbmodem103`) at `115200 8N1` with `IXON/IXOFF` via Python stdlib `termios`/`select`/`os` (zero third-party serial dependencies).
- Enforces `lsof` port-lock check (refuses to open if another process holds the port) and explicitly refuses to open the lower-numbered system port.

### 3.5 Brain Protocol & Supervisor ([brain_protocol.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/brain_protocol.py))
- Uses `#vex:disable=repl` over `sys.stdin` / `sys.stdout` (USB User Port only).
- Compact ASCII protocol (`MAX_LINE_LEN = 64` bytes):
  - `D <left_pct> <right_pct> <seq>\n` → `OK D <seq> <state> <left> <right> <proc_us> <brain_ms>\n`
  - `S\n` → `OK S SAFE_STOP 0 0 <proc_us> <brain_ms>\n`
  - `A <seq>\n` → `OK A <seq> READY <proc_us> <brain_ms>\n`
  - `P\n` → `STAT <state> <left> <right> <last_seq> <acc> <rej> <drp> <wd_trips> <estops> <reason> <last_wd_ms> <bg_tick> <brain_ms>\n`
- Two lock-free cooperative VEX Threads:
  1. `rx_loop`: Bounded C-level `sys.stdin.readline(65)`, C-level `.isdigit()` strict integer parsing, never touches LCD.
  2. `main`: `25 ms` supervisor tick (`wait(25, MSEC)`) enforcing the `250 ms` watchdog (`250–275 ms` guarantee) and updating 2 compact `FontType.MONO12` LCD rows staggered at `100 ms` (`5 Hz` full refresh).

---

## 4. Measured Hardware Performance Envelope

| Workload | Rate | Sent / Acked | Errors / Gaps / WD | Mean RTT | P95 RTT | Max RTT | Max In-Flight |
|---|---:|---:|---:|---:|---:|---:|---:|
| Phase 3C 10-Min Endurance | `40.000 Hz` | `24,000 / 24,000` | `0 / 0 / 0` | `21.513 ms` | `26.025 ms` | `30.601 ms` | `2` |
| Phase 3D 15-Sec Regression | `40.000 Hz` | `600 / 600` | `0 / 0 / 0` | `21.423 ms` | `25.970 ms` | `29.062 ms` | `2` |
| Phase 2 50 Hz Stress (Ceiling) | `50.0 Hz` | `220 / 250` | `3 err / 30 miss` | `111.30 ms` | `192.08 ms` | `206.59 ms` | Saturated |

**Operating Ceiling:** `40.0 Hz` is the empirically proven safe operating point with 100% delivery and zero queue drift (`+0.107 ms` over 10 minutes).
