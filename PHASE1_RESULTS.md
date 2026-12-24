# VEXBridge — Phase 1: Hardware Communication Proof of Concept Results

**Date:** 2026-12-22  
**Status:** **PASSED** — All Phase 1 completion criteria met on physical VEX IQ 2nd Generation hardware (with zero motors connected).

---

## 1. Hardware & Software Configuration

| Component | Details |
|---|---|
| **Host OS** | macOS (Apple Silicon / arm64) |
| **Python Runtime** | Python `3.13.5` (`/Users/anseldong/miniconda3/bin/python3`) |
| **Python Libraries Used** | `websockets` (WebSocket mode); Python stdlib `termios`/`select`/`os` (Direct Serial mode — zero external deps) |
| **IDE & Extension** | Visual Studio Code + `vexrobotics.vexcode` v`0.8.2026020401` |
| **VEX CLI** | Bundled `vexcom` `V1.0.2b2` (`1_0_2_2/osx/vexcom`, universal arm64/x86_64) — used only to inspect empty slots & deploy the test program to empty Slot 7 |
| **Robot Brain** | VEX IQ 2nd Generation Brain (`AnselVEXIQGen2Brain`, ID `0x0BCD5ACC`) |
| **USB Enumeration** | `idVendor = 10376` (`0x2888`), `idProduct = 512` (`0x0200`), `"Vex Robotics IQ Brain"` |
| **USB Serial Ports** | User Port: `/dev/cu.usbmodem103` (`/dev/tty.usbmodem103`) — `115200 8N1`, XON/XOFF<br>Comm Port: `/dev/cu.usbmodem101` (`/dev/tty.usbmodem101`) — untouched during runtime tests |
| **Brain Firmware** | `VEXOS_IQ2_1_0_9_0` |
| **Brain Python VM** | `IQ2_1_0_0_21` (`MicroPython v1.13-391-g8d2c530fa-dirty on 2025-05-27; Vex IQ2 with Cortex M4`) |
| **Motors / Actuators** | None connected (verified with user before running any Brain program) |
| **Test Program Slot** | Slot 7 (`vexbridge_poc`, previously empty; Slots 1, 2, 4, 5, 6, 8 preserved untouched) |
| **PoC Files** | [brain_test_program.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/brain_test_program.py), [vexbridge_poc.py](file:///Users/anseldong/.gemini/antigravity/scratch/vexbridge-poc/vexbridge_poc.py) |

---

## 2. Test Execution Summary (Successful & Unsuccessful Tests)

| Phase / Test | Outcome | Notes |
|---|---|---|
| **1A.1** Configure WebSocket on `127.0.0.1:7071` | **PASS** | `lsof` confirmed `Code Helper (PID 77788) TCP 127.0.0.1:7071 (LISTEN)` — strictly localhost-bound, not exposed to LAN. |
| **1A.2** Auto-discovery & WebSocket connection | **PASS** | `/vexrobotics.vexcode/query` returned `IQ2 Brain (bootMode=app, vid=2888, pid=0200, instanceId=77788)`; connected cleanly to `/vexrobotics.vexcode/device?id=77788`. |
| **1B.0** Initial user-port probe (before starting program) | **Expected Empty** | Sending `\r\n` returned `''` when no Python program was running on the Brain (Brain on VEXos home screen). |
| **1B.1** Deploy & start `brain_test_program.py` on empty Slot 7 | **PASS** | Probe returned `'\r\n>>> '` confirming active MicroPython REPL. |
| **1B.2** Parameterized calls (`test_ping(1, "hello")`, `test_ping(2, "second")`) over WebSocket | **PASS** | Both calls returned valid `VEXBRIDGE_ACK` lines; `call_count` advanced `1 -> 2` without restart; `bg_tick` advanced `46 -> 49` across the 600 ms gap confirming active background heartbeat. |
| **1C** WebSocket 25-request sequential latency benchmark | **PASS** | **25/25 succeeded, 0 failed/timed out**; `call_count` `3 -> 27`; `bg_tick` `49 -> 52` (heartbeat active throughout). |
| **1D.0** Release `/dev/tty.usbmodem103` by toggling `EnableUserTerminal` to `"Disable"` at runtime | **FAIL (Extension Bug)** | Setting `vexrobotics.vexcode.General.EnableUserTerminal = "Disable"` in `settings.json` did **not** release `/dev/tty.usbmodem103` while the Brain was in `bootMode === "app"` due to an early-return bug in `vexrobotics.vexcode` v`0.8.2026020401` (`extension.js`). Port remained held by PID `77788`. |
| **1D.1** Clean port release via VS Code Extension Host restart | **PASS** | Triggering `workbench.action.restartExtensionHost` invoked `O.shutDown()` -> `userPort.close()`. Verified via `lsof` twice (2 s apart): **zero** processes held `/dev/tty.usbmodem103` or `/dev/cu.usbmodem103`. Brain program stayed running uninterrupted! |
| **1D.2** Direct USB Serial (`115200 8N1`) PoC + 25-request benchmark | **PASS** | Seamless continuation on the exact same running Brain session (`call_count` `28 -> 54`, `bg_tick` `407 -> 413`); **25/25 succeeded, 0 failed/timed out**. |
| **Bonus** Direct Serial 25-request isolation test (no LCD screen prints) | **PASS** | Isolated `brain.screen.print()` cost: removing 2 LCD writes cut mean RTT in half from **25.114 ms** down to **12.538 ms** (~80 req/s). |

---

## 3. Actual Latency Measurements

All tests ran **25 sequential request-response calls** (exceeding the ≥20 requirement) with **0 failures and 0 timeouts**.

- **Transmission Latency (`tx_ms`)**: Host-side time to transmit the command frame (`await ws.send()` for WebSocket; `os.write()` + `termios.tcdrain()` for Direct Serial).
- **Full Request-Response Latency (`rtt_ms`)**: Wall-clock elapsed time from right before sending the command until the complete Brain-generated `VEXBRIDGE_ACK ... \n` line is received and parsed on the host.

### Full Request-Response Latency (RTT)

| Test Case | Requests (OK / Fail) | Min (ms) | Median (ms) | Mean (ms) | Std Dev (ms) | P95 (ms) | Max (ms) | Achieved Rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **WebSocket (`127.0.0.1:7071`) + `test_ping()` (with 2× LCD prints)** | 25 / 0 | 24.013 | 25.258 | **25.988** | 2.262 | 31.376 | 32.903 | **38.46 req/s** |
| **Direct Serial (`/dev/cu.usbmodem103`) + `test_ping()` (with 2× LCD prints)** | 25 / 0 | 23.254 | 24.527 | **25.114** | 2.340 | 31.627 | 32.337 | **39.79 req/s** |
| **Direct Serial (`/dev/cu.usbmodem103`) + pure REPL `print()` (no LCD prints)** | 25 / 0 | 11.334 | 12.044 | **12.538** | 1.439 | — | 17.635 | **~79.8 req/s** |

### Host-Side Transmission Latency (`tx_ms`)

| Test Case | Min (ms) | Median (ms) | Mean (ms) | Std Dev (ms) | P95 (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|---:|
| **WebSocket (`await ws.send()`)** | 0.051 | 0.086 | **0.088** | 0.022 | 0.124 | 0.124 |
| **Direct Serial (`os.write()` + `tcdrain()`)** | 0.045 | 0.071 | **0.077** | 0.021 | 0.114 | 0.125 |
| **Direct Serial (no LCD prints)** | — | — | **0.075** | — | — | — |

### Key Latency Breakdown Insights
1. **Host TX is negligible (<0.13 ms):** Nearly 100% of RTT happens across the USB CDC link + Brain MicroPython execution + return path, NOT host-side `send()` / `write()`.
2. **VS Code WebSocket overhead is tiny (~0.87 ms mean):** Comparing identical `test_ping()` runs, WebSocket mean RTT (25.988 ms) was only **0.874 ms** slower than Direct Serial (25.114 ms) at ~39 Hz!
3. **Brain LCD drawing accounts for ~12.6 ms (~50% of RTT!):** Each `test_ping()` call performed two `brain.screen.set_cursor()` + `brain.screen.print()` calls. Removing LCD calls dropped mean RTT from **25.114 ms** to **12.538 ms** (min 11.334 ms, stdev 1.439 ms). **Design rule for Phase 2:** Never draw to the Brain screen inside the motor-command handler; throttle telemetry display updates to 2–5 Hz on a background thread.
4. **Even over REPL, ~80 Hz sequential is achievable without LCD writes** — and one-way (non-blocking / pipelined) updates with `#vex:disable=repl` will be even faster and more deterministic.

---

## 4. Captured Terminal Output

### Phase 1A — Listener Verification & Discovery
```text
---LSOF_7071---
COMMAND     PID      USER   FD   TYPE            DEVICE SIZE/OFF NODE NAME
Code\x20H 77788 anseldong   38u  IPv4 0x870cc2356166a5d      0t0  TCP 127.0.0.1:7071 (LISTEN)

---LOG_TAIL---
[12/22/2026 19:14:24:629] [VEX Websocket Server] [info] Starting Websocket Server on Host:127.0.0.1 Port:7071
[12/22/2026 19:14:24:630] [VEX Websocket Server] [info] Server Listening: 127.0.0.1 7071

---DISCOVER_TEST---
[WS] Discovered device: IQ2 Brain (bootMode=app, vid=2888, pid=0200, instanceId=77788)
[WS] Connecting to ws://127.0.0.1:7071/vexrobotics.vexcode/device?id=77788 ...
[WS] Connected to Brain user-port pipe!
```

### Phases 1B & 1C — WebSocket Function Execution, Heartbeat Verification & 25-Call Benchmark
```text
[WS] Discovered device: IQ2 Brain (bootMode=app, vid=2888, pid=0200, instanceId=77788)
[WS] Connecting to ws://127.0.0.1:7071/vexrobotics.vexcode/device?id=77788 ...
[WS] Connected to Brain user-port pipe!
[WS] Call 1 OK: seq=1, call_count=1, bg_tick=46, label=hello (tx=0.120 ms, rtt=31.943 ms)
[WS] Call 2 OK: seq=2, call_count=2, bg_tick=49, label=second (tx=0.151 ms, rtt=28.353 ms)
[WS] Heartbeat verification between Call 1 & Call 2: bg_tick 46 -> 49 (ACTIVE)

[WS] === Benchmark Summary (25/25 succeeded, 0 failed) ===
[WS] Wall time: 0.650 s  |  Achieved sequential rate: 38.46 req/s
[WS] TX latency  : min=0.051 ms, median=0.086 ms, mean=0.088 ms, stdev=0.022 ms, p95=0.124 ms, max=0.124 ms
[WS] Full RTT    : min=24.013 ms, median=25.258 ms, mean=25.988 ms, stdev=2.262 ms, p95=31.376 ms, max=32.903 ms
[WS] Brain state : call_count 3 -> 27, bg_tick 49 -> 52 (heartbeat active: True)
```

### Phase 1D — Clean Serial Port Release, USB ID Verification & Direct Serial Benchmark
```text
---VERIFY_PORT_FREE---
CONFIRMED_FREE

---USB_IDENT---
          "idProduct" = 512
          "USB Product Name" = "Vex Robotics IQ Brain"
          "idVendor" = 10376

---DIRECT_SERIAL_TEST---
[SERIAL] Opening /dev/cu.usbmodem103 at 115200 8N1 (XON/XOFF)...
[SERIAL] Call 1 OK: seq=1, call_count=28, bg_tick=407, label=hello (tx=0.097 ms, rtt=29.295 ms)
[SERIAL] Call 2 OK: seq=2, call_count=29, bg_tick=410, label=second (tx=0.172 ms, rtt=24.628 ms)
[SERIAL] Heartbeat verification between Call 1 & Call 2: bg_tick 407 -> 410 (ACTIVE)

[SERIAL] === Benchmark Summary (25/25 succeeded, 0 failed) ===
[SERIAL] Wall time: 0.628 s  |  Achieved sequential rate: 39.79 req/s
[SERIAL] TX latency  : min=0.045 ms, median=0.071 ms, mean=0.077 ms, stdev=0.021 ms, p95=0.114 ms, max=0.125 ms
[SERIAL] Full RTT    : min=23.254 ms, median=24.527 ms, mean=25.114 ms, stdev=2.340 ms, p95=31.627 ms, max=32.337 ms
[SERIAL] Brain state : call_count 30 -> 54, bg_tick 410 -> 413 (heartbeat active: True)
```

### Bonus Isolation Probe — Direct Serial Pure REPL (No LCD Writes)
```text
NO-LCD REPL (25 calls): tx_mean=0.075 ms | rtt min=11.334, median=12.044, mean=12.538, stdev=1.439, max=17.635 ms
```

---

## 5. Discovered Limitations & Gotchas

1. **VEX VS Code Extension Bug on `EnableUserTerminal` Toggle:**
   - In `vexrobotics.vexcode` v`0.8.2026020401`, changing `vexrobotics.vexcode.General.EnableUserTerminal` from `"Enable"` to `"Disable"` while a Brain is connected in `app` mode does **not** close `/dev/tty.usbmodem103` until the VS Code Extension Host is restarted (or VS Code is closed).
   - Always check `lsof /dev/tty.usbmodem103 /dev/cu.usbmodem103` before opening the serial port directly.
2. **Brain Screen Calls Are Expensive (~6.3 ms each):**
   - Two `brain.screen.print()` calls inside a command handler doubled RTT (12.5 ms → 25.1 ms). Avoid LCD updates inside real-time control handlers.
3. **REPL Active Only When a Python Program Is Running & Main Thread Returns:**
   - When the Brain sits on the VEXos home menu, the user serial port is silent (`''`). The Brain program must be started first, and its top-level script must return (spawning background `Thread`s for periodic work like the heartbeat/watchdog) for the MicroPython REPL to accept commands.
4. **Current VS Code `settings.json` State:**
   - `vexrobotics.vexcode.WebsocketServer.HostAddress`: `"127.0.0.1"`
   - `vexrobotics.vexcode.WebsocketServer.Port`: `7071`
   - `vexrobotics.vexcode.WebsocketServer.Enable`: `"Enable"`
   - `vexrobotics.vexcode.General.EnableUserTerminal`: `"Disable"` (currently disabled so Direct Serial remains unlocked; set back to `"Enable"` + restart extension host if you want to resume using VS Code's Interactive Terminal / WebSocket device pipe).

---

## 6. Comparison: WebSocket vs. Direct USB Serial (Measured)

| Dimension | VS Code WebSocket (`127.0.0.1:7071`) | Direct USB Serial (`/dev/cu.usbmodem103`) |
|---|---|---|
| **Measured Mean RTT (same `test_ping`)** | 25.988 ms (stdev 2.262 ms) | **25.114 ms** (stdev 2.340 ms) |
| **Measured Mean RTT (no LCD writes)** | ~13.4 ms (projected from +0.87 ms delta) | **12.538 ms** (stdev 1.439 ms) |
| **Measured Reliability (25 calls)** | 25/25 (100%, 0 timeouts) | 25/25 (100%, 0 timeouts) |
| **VS Code Dependency** | Requires VS Code open + extension running | **None** — standalone Python |
| **Live Interactive Terminal Visibility** | **Yes** (echoes TX/RX in VS Code terminal) | No (exclusive port ownership) |
| **High-Frequency Suitability** | Good up to ~20–30 Hz (terminal UI echo grows) | **Best** — deterministic, zero Electron/UI overhead |
| **Port Contention Risk** | Managed by VS Code | Must ensure VS Code released port first |

---

## 7. Recommendation for Phase 2 (Before Xbox Integration)

Proceed to **Phase 2: Real-Time Control Protocol & Safety Layer (Still Without Moving Motors)** using **Direct USB Serial (`/dev/cu.usbmodem103`)** as the primary transport (with WebSocket retained as an optional debug transport):

1. **Replace REPL evaluation with `#vex:disable=repl` + compact framed line protocol** (e.g., `D <left_pct> <right_pct> <seq>\n` and `S\n` for E-stop) read via `sys.stdin` on the Brain, removing MicroPython parser/compiler overhead and `>>> ` echo traffic.
2. **Implement and fault-inject the Brain-side 250 ms Watchdog:** Verify that killing the host script or unplugging USB forces the Brain state machine into `SAFE_STOP` within 250 ms (verified via Brain screen + telemetry before attaching any motors).
3. **Keep Brain LCD updates off the command path:** Update telemetry on the Brain screen in the background heartbeat thread at 5 Hz (every 200 ms), keeping the command receiver loop lean (<5 ms processing).
4. **Only after Phase 2 watchdog & E-stop fault-injection tests pass**, begin **Phase 3: Xbox Bluetooth Controller integration** (`pygame` 2.6.1 is already installed) at a fixed 30–50 Hz latest-state publish rate with deadband and controller-disconnect failover.
