#vex:disable=repl
# VEXBridge 0.4.0 (Stage A) — Standalone IQ2 Drivetrain (PORT8 Left / PORT5 Right ONLY)
import gc
import sys
from vex import (
    Brain, BrakeType, DirectionType, FontType, MSEC,
    Motor, PERCENT, Ports, Thread, VelocityUnits, wait,
)

STATE_INIT = "INIT"
STATE_READY = "READY"
STATE_ACTIVE = "ACTIVE"
STATE_SAFE_STOP = "SAFE_STOP"

WATCHDOG_MS = 250
SUPERVISOR_TICK_MS = 10
LCD_ROW_INTERVAL_MS = 250
STOP_REASSERT_MS = 200
SPIN_REFRESH_MS = 100
MAX_LINE_LEN = 64
RING_CAP = 16
RING_MASK = RING_CAP - 1
BURST_COALESCE_US = 10000
TIMER_MOD_MS = 0x80000000
TIMER_WRAP_WINDOW_MS = 5000
GC_LOW_WATERMARK_BYTES = 8192

ALLOWED_DRIVETRAIN_PORTS = (Ports.PORT8, Ports.PORT5)

DRIVETRAIN_CONFIG = {
    "left_port": Ports.PORT8,
    "left_reversed": False,
    "right_port": Ports.PORT5,
    "right_reversed": True,
    "max_speed_pct": 100,
    "max_torque_pct": 100,
    "slew_accel_pct_per_sec": 0,   # Direct velocity commands by default (simple split-arcade)
    "slew_decel_pct_per_sec": 800,
}


def parse_strict_int(token):
    if not token:
        return None
    if token[0] == "-":
        return int(token) if len(token) > 1 and token[1:].isdigit() else None
    return int(token) if token.isdigit() else None


def scale_speed_pct(pct, max_speed_pct):
    if pct == 0 or max_speed_pct <= 0:
        return 0
    if max_speed_pct > 100:
        max_speed_pct = 100
    mag = (abs(pct) * max_speed_pct + 50) // 100
    if mag > max_speed_pct:
        mag = max_speed_pct
    return mag if pct > 0 else -mag


def elapsed_ms_safe(now_ms, prev_ms, timer_mod=TIMER_MOD_MS):
    if now_ms >= prev_ms:
        return (now_ms - prev_ms, True)
    if prev_ms >= (timer_mod - TIMER_WRAP_WINDOW_MS) and now_ms < TIMER_WRAP_WINDOW_MS:
        return ((timer_mod - prev_ms) + now_ms, True)
    return (WATCHDOG_MS, False)


def step_asymmetric_slew(current, target, dt_ms, accel_rate, decel_rate):
    if accel_rate <= 0 or current == target:
        return target
    if dt_ms < 1:
        dt_ms = 1
    elif dt_ms > 100:
        dt_ms = 100
    if (current > 0 and target < 0) or (current < 0 and target > 0):
        step = (decel_rate * dt_ms) // 1000
        if step < 1:
            step = 1
        if current > 0:
            nxt = current - step
            return 0 if nxt < 0 else nxt
        nxt = current + step
        return 0 if nxt > 0 else nxt
    step = ((decel_rate if abs(target) < abs(current) else accel_rate) * dt_ms) // 1000
    if step < 1:
        step = 1
    if target > current:
        nxt = current + step
        return target if nxt > target else nxt
    nxt = current - step
    return target if nxt < target else nxt


class SpscLineRing:
    def __init__(self):
        self.buf = [("", False)] * RING_CAP
        self.head = 0
        self.tail = 0
        self.drops = 0

    def push(self, raw_line, overflow=False):
        nxt = (self.head + 1) & RING_MASK
        if nxt == self.tail:
            self.drops += 1
            return False
        self.buf[self.head] = (raw_line, overflow)
        self.head = nxt
        return True

    def drain_batch(self):
        batch = []
        while self.tail != self.head:
            batch.append(self.buf[self.tail])
            self.tail = (self.tail + 1) & RING_MASK
        return batch


class DrivetrainInterface:
    def __init__(self, config=None, motor_cls=Motor):
        cfg = DRIVETRAIN_CONFIG if config is None else config
        lp = cfg["left_port"]
        rp = cfg["right_port"]
        if lp == rp:
            raise ValueError("Drivetrain left_port and right_port must be distinct")
        if lp not in ALLOWED_DRIVETRAIN_PORTS or rp not in ALLOWED_DRIVETRAIN_PORTS:
            raise ValueError("Stage A DrivetrainInterface only allows PORT8 and PORT5")
        ms = int(cfg["max_speed_pct"])
        mt = int(cfg["max_torque_pct"])
        if ms < 1 or ms > 100 or mt < 1 or mt > 100:
            raise ValueError("max_speed_pct and max_torque_pct must be in [1, 100]")
        self.max_speed_pct = ms
        self.max_torque_pct = mt
        self.slew_accel = int(cfg.get("slew_accel_pct_per_sec", 200))
        self.slew_decel = int(cfg.get("slew_decel_pct_per_sec", 800))
        self.left_motor = motor_cls(lp, bool(cfg["left_reversed"]))
        self.right_motor = motor_cls(rp, bool(cfg["right_reversed"]))
        self._last_cmd_l = None
        self._last_cmd_r = None
        self._last_spin_ms = 0
        self.configure_all(BrakeType.COAST)

    def configure_all(self, stop_mode=BrakeType.BRAKE):
        for m in (self.left_motor, self.right_motor):
            m.set_max_torque(self.max_torque_pct, PERCENT)
            m.set_stopping(stop_mode)
            m.stop(stop_mode)
        self._last_cmd_l = 0
        self._last_cmd_r = 0

    def all_installed(self):
        return bool(self.left_motor.installed()) and bool(self.right_motor.installed())

    def _apply_side(self, motor, pct, prev_pct, force_refresh):
        if pct == 0:
            if prev_pct != 0 or force_refresh:
                motor.stop(BrakeType.BRAKE)
            return 0
        if pct != prev_pct or force_refresh:
            d = DirectionType.FORWARD if pct > 0 else DirectionType.REVERSE
            motor.spin(d, abs(pct), VelocityUnits.PERCENT)
        return pct

    def apply_drive(self, out_l, out_r, now_ms):
        elapsed, valid = elapsed_ms_safe(now_ms, self._last_spin_ms)
        force = (self._last_spin_ms == 0) or (not valid) or (elapsed >= SPIN_REFRESH_MS)
        self._last_cmd_l = self._apply_side(self.left_motor, out_l, self._last_cmd_l, force)
        self._last_cmd_r = self._apply_side(self.right_motor, out_r, self._last_cmd_r, force)
        if force:
            self._last_spin_ms = now_ms

    def stop_all(self, mode=BrakeType.BRAKE):
        for m in (self.left_motor, self.right_motor):
            try:
                m.stop(mode)
            except Exception:
                pass
        self._last_cmd_l = 0
        self._last_cmd_r = 0


class BrainController:
    def __init__(self, drivetrain, ring, timer_ms_fn, timer_us_fn, stdout_write_fn):
        self.drivetrain = drivetrain
        self.ring = ring
        self._timer_ms = timer_ms_fn
        self._timer_us = timer_us_fn
        self._write = stdout_write_fn
        self.state = STATE_SAFE_STOP
        self.stop_reason = "BOOT"
        self.stop_brake_mode = BrakeType.COAST
        self.target_left = 0
        self.target_right = 0
        self.slew_left = 0
        self.slew_right = 0
        self.last_valid_seq = 0
        self.last_valid_drive_ms = 0
        self.last_drive_rx_us = 0
        self.last_wd_elapsed_ms = 0
        self.last_tick_ms = self._timer_ms()
        self.last_stop_reassert_ms = self.last_tick_ms
        self.last_seen_ring_drops = 0
        self.accepted_count = 0
        self.rejected_count = 0
        self.dropped_count = 0
        self.watchdog_trips = 0
        self.estop_count = 0
        self.bg_tick = 0
        self.drivetrain.stop_all(BrakeType.COAST)
        self._write("EVT READY {} 0 0 {}\n".format(self.state, self.last_tick_ms))

    def _enter_safe_stop(self, reason, brake_mode):
        self.drivetrain.stop_all(brake_mode)
        self.target_left = 0
        self.target_right = 0
        self.slew_left = 0
        self.slew_right = 0
        self.state = STATE_SAFE_STOP
        self.stop_reason = reason
        self.stop_brake_mode = brake_mode
        self.last_stop_reassert_ms = self._timer_ms()

    def _check_watchdog(self, now_ms):
        if self.state != STATE_ACTIVE:
            return False
        elapsed, valid = elapsed_ms_safe(now_ms, self.last_valid_drive_ms)
        if not valid:
            self.watchdog_trips += 1
            self.last_wd_elapsed_ms = WATCHDOG_MS
            self._enter_safe_stop("TIMER_FAULT", BrakeType.BRAKE)
            self._write("EVT WATCHDOG_STOP {} {} {}\n".format(WATCHDOG_MS, self.last_valid_seq, now_ms))
            return True
        if elapsed >= WATCHDOG_MS:
            self.watchdog_trips += 1
            self.last_wd_elapsed_ms = elapsed
            self._enter_safe_stop("WATCHDOG", BrakeType.BRAKE)
            self._write("EVT WATCHDOG_STOP {} {} {}\n".format(elapsed, self.last_valid_seq, now_ms))
            return True
        return False

    def _proc_us(self, t0_us):
        delta = self._timer_us() - t0_us
        return delta if delta >= 0 else 0

    def _err(self, code, seq, t0_us, now_ms):
        self.rejected_count += 1
        self._write("ERR {} {} {} {} {}\n".format(code, self.state, seq, self._proc_us(t0_us), now_ms))

    def _process_line(self, raw_line, overflow, post_estop=False, pre_estop_in_batch=False, fault_preempt=False):
        t0_us = self._timer_us()
        now_ms = self._timer_ms()
        self._check_watchdog(now_ms)
        if overflow:
            self._err("LINE_TOO_LONG", 0, t0_us, now_ms)
            return
        line = raw_line.strip()
        if not line:
            return
        parts = line.split()
        cmd = parts[0]

        if cmd == "S":
            if len(parts) != 1:
                self._err("MALFORMED", 0, t0_us, now_ms)
                return
            self.estop_count += 1
            self.accepted_count += 1
            self._enter_safe_stop("ESTOP", BrakeType.BRAKE)
            self._write("OK S {} {} {} {} {}\n".format(self.state, self.target_left, self.target_right, self._proc_us(t0_us), now_ms))
            return

        if cmd == "P":
            if len(parts) != 1:
                self._err("MALFORMED", 0, t0_us, now_ms)
                return
            self._write("STAT {} {} {} {} {} {} {} {} {} {} {} {} {}\n".format(
                self.state, self.target_left, self.target_right, self.last_valid_seq,
                self.accepted_count, self.rejected_count, self.dropped_count,
                self.watchdog_trips, self.estop_count, self.stop_reason,
                self.last_wd_elapsed_ms, self.bg_tick, now_ms,
            ))
            return

        if cmd == "A":
            if len(parts) != 2:
                self._err("MALFORMED", 0, t0_us, now_ms)
                return
            seq = parse_strict_int(parts[1])
            if seq is None:
                self._err("MALFORMED", 0, t0_us, now_ms)
                return
            if seq < 1:
                self._err("OUT_OF_RANGE", seq, t0_us, now_ms)
                return
            if post_estop or fault_preempt:
                self._err("ESTOP_PREEMPT" if post_estop else "NOT_ARMED", seq, t0_us, now_ms)
                return
            if seq == self.last_valid_seq:
                self._err("DUPLICATE_SEQ", seq, t0_us, now_ms)
                return
            if seq < self.last_valid_seq:
                self._err("STALE_SEQ", seq, t0_us, now_ms)
                return
            if not self.drivetrain.all_installed():
                self.stop_reason = "MOTOR_FAULT"
                self._err("HW_FAULT", seq, t0_us, now_ms)
                return
            self.last_valid_seq = seq
            self.target_left = 0
            self.target_right = 0
            self.slew_left = 0
            self.slew_right = 0
            if not pre_estop_in_batch:
                self.drivetrain.configure_all(BrakeType.BRAKE)
            self.state = STATE_READY
            self.stop_reason = "NONE"
            self.accepted_count += 1
            self._write("OK A {} {} {} {}\n".format(seq, self.state, self._proc_us(t0_us), now_ms))
            return

        if cmd == "D":
            if len(parts) != 4:
                self._err("MALFORMED", 0, t0_us, now_ms)
                return
            lp = parse_strict_int(parts[1])
            rp = parse_strict_int(parts[2])
            seq = parse_strict_int(parts[3])
            if lp is None or rp is None or seq is None:
                self._err("MALFORMED", 0, t0_us, now_ms)
                return
            if lp < -100 or lp > 100 or rp < -100 or rp > 100 or seq < 1:
                self._err("OUT_OF_RANGE", seq, t0_us, now_ms)
                return
            if post_estop or fault_preempt or self.state == STATE_SAFE_STOP or self.state == STATE_INIT:
                self._err("NOT_ARMED", seq, t0_us, now_ms)
                return
            if seq == self.last_valid_seq:
                self._err("DUPLICATE_SEQ", seq, t0_us, now_ms)
                return
            if seq < self.last_valid_seq:
                self._err("STALE_SEQ", seq, t0_us, now_ms)
                return
            if self.state == STATE_ACTIVE and self.last_drive_rx_us != 0:
                du = t0_us - self.last_drive_rx_us
                if 0 <= du < BURST_COALESCE_US:
                    self.dropped_count += 1
            sl = scale_speed_pct(lp, self.drivetrain.max_speed_pct)
            sr = scale_speed_pct(rp, self.drivetrain.max_speed_pct)
            self.target_left = sl
            self.target_right = sr
            self.last_valid_seq = seq
            self.last_valid_drive_ms = now_ms
            self.last_drive_rx_us = t0_us
            self.state = STATE_ACTIVE
            self.stop_reason = "NONE"
            self.accepted_count += 1
            self._write("OK D {} {} {} {} {} {}\n".format(seq, self.state, sl, sr, self._proc_us(t0_us), now_ms))
            return

        self._err("MALFORMED", 0, t0_us, now_ms)

    def tick(self, rx_fault=False):
        now_ms = self._timer_ms()
        dt_ms, dt_valid = elapsed_ms_safe(now_ms, self.last_tick_ms)
        if not dt_valid:
            dt_ms = SUPERVISOR_TICK_MS
        self.last_tick_ms = now_ms

        fault_preempt = False
        if rx_fault:
            fault_preempt = True
            if self.state != STATE_SAFE_STOP or self.stop_reason != "RX_FAULT":
                self._enter_safe_stop("RX_FAULT", BrakeType.COAST)
        if self.ring.drops != self.last_seen_ring_drops:
            fault_preempt = True
            self.last_seen_ring_drops = self.ring.drops
            self._enter_safe_stop("RX_OVERFLOW", BrakeType.BRAKE)
        if self.state in (STATE_READY, STATE_ACTIVE):
            if not self.drivetrain.all_installed():
                fault_preempt = True
                self._enter_safe_stop("MOTOR_FAULT", BrakeType.COAST)

        self._check_watchdog(now_ms)

        batch = self.ring.drain_batch()
        if batch:
            last_s = -1
            for i in range(len(batch)):
                raw_item, ovf_item = batch[i]
                if not ovf_item and raw_item.strip() == "S":
                    last_s = i
            if last_s >= 0:
                self.drivetrain.stop_all(BrakeType.BRAKE)
                self.slew_left = 0
                self.slew_right = 0
            for i in range(len(batch)):
                raw_item, ovf_item = batch[i]
                self._process_line(
                    raw_item, ovf_item,
                    post_estop=(last_s >= 0 and i > last_s),
                    pre_estop_in_batch=(last_s >= 0 and i < last_s),
                    fault_preempt=fault_preempt,
                )

        if self.state == STATE_ACTIVE:
            if self.target_left == 0 and self.target_right == 0:
                self.slew_left = 0
                self.slew_right = 0
                self.drivetrain.stop_all(BrakeType.BRAKE)
            else:
                self.slew_left = step_asymmetric_slew(self.slew_left, self.target_left, dt_ms, self.drivetrain.slew_accel, self.drivetrain.slew_decel)
                self.slew_right = step_asymmetric_slew(self.slew_right, self.target_right, dt_ms, self.drivetrain.slew_accel, self.drivetrain.slew_decel)
                self.drivetrain.apply_drive(self.slew_left, self.slew_right, now_ms)
        else:
            self.slew_left = 0
            self.slew_right = 0
            rdt, rval = elapsed_ms_safe(now_ms, self.last_stop_reassert_ms)
            if (not rval) or (rdt >= STOP_REASSERT_MS):
                mode = BrakeType.BRAKE if self.state == STATE_READY else self.stop_brake_mode
                self.drivetrain.stop_all(mode)
                self.last_stop_reassert_ms = now_ms
        return bool(batch)


def rx_loop(ring, fault_flag, stdin_obj=None, wait_fn=wait):
    stream = sys.stdin if stdin_obj is None else stdin_obj
    try:
        while True:
            chunk = stream.readline(MAX_LINE_LEN + 1)
            if not chunk:
                wait_fn(2, MSEC)
                continue
            if len(chunk) > MAX_LINE_LEN and not chunk.endswith("\n"):
                while True:
                    rest = stream.readline(MAX_LINE_LEN)
                    if not rest or rest.endswith("\n"):
                        break
                if not ring.push("", True):
                    wait_fn(1, MSEC)
            else:
                if not ring.push(chunk, False):
                    wait_fn(1, MSEC)
    except Exception:
        fault_flag[0] = True


def main():
    brain = Brain()
    drivetrain = DrivetrainInterface(DRIVETRAIN_CONFIG)
    ring = SpscLineRing()
    rx_fault = [False]
    try:
        ctrl = BrainController(
            drivetrain, ring, brain.timer.system, brain.timer.system_high_res, sys.stdout.write
        )

        def _rx_entry():
            rx_loop(ring, rx_fault)

        Thread(_rx_entry)
        brain.screen.clear_screen()
        brain.screen.set_font(FontType.MONO12)
        last_lcd_ms = brain.timer.system()
        row = 0
        while True:
            had_rx = ctrl.tick(rx_fault=rx_fault[0])
            now_ms = brain.timer.system()
            ldt, lval = elapsed_ms_safe(now_ms, last_lcd_ms)
            if (not lval) or (ldt >= LCD_ROW_INTERVAL_MS):
                last_lcd_ms = now_ms
                if row == 0:
                    ctrl.bg_tick += 1
                    brain.screen.set_cursor(1, 1)
                    brain.screen.print("{} L:{} R:{}     ".format(ctrl.state, ctrl.target_left, ctrl.target_right))
                else:
                    brain.screen.set_cursor(2, 1)
                    brain.screen.print("S:{} W:{} {}     ".format(ctrl.last_valid_seq, ctrl.watchdog_trips, ctrl.stop_reason))
                row = 1 - row
            if ctrl.state in (STATE_SAFE_STOP, STATE_READY) and hasattr(gc, "mem_free"):
                if gc.mem_free() < GC_LOW_WATERMARK_BYTES:
                    gc.collect()
            wait(1 if (had_rx or ring.head != ring.tail) else SUPERVISOR_TICK_MS, MSEC)
    finally:
        drivetrain.stop_all(BrakeType.COAST)


if __name__ == "__main__":
    main()
