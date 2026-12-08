"""First real-hardware test. Step 1: RAM-only param write (no C1, no flash). Step 2: slow torque-limited spin.
Every motion ends in MOTOR OFF (0x80), also on error or Ctrl-C."""
import struct
import sys
import time

from rmdsetup.protocol import CanLink, Motor
from rmdsetup.transports.socketcan import SocketCanTransport

IFACE, MID = sys.argv[1], int(sys.argv[2])
STEP = sys.argv[3]
m = Motor(CanLink(SocketCanTransport(IFACE), MID))
info = m.read_info()
print(f"motor {info.name} fw {info.firmware} ratio {info.reduction_ratio}")
s = m.status1()
print(f"pre-check: {s.voltage} V, motor {s.temp} C, MOS {s.board_temp} C, errors {s.errors or 'none'}")
assert not s.errors and 20 <= s.voltage <= 55 and s.temp < 50 and s.board_temp < 60, "pre-check failed, aborting"

if STEP == "ram":
    idx = 0x01  # motor_number: a label, no effect on control
    orig = m.read_param(idx)
    m.write_param(idx, orig + 1)          # C0 write only - RAM, no C1
    back = m.read_param(idx)
    m.write_param(idx, orig)
    final = m.read_param(idx)
    print(f"0x01 motor_number: orig {orig} -> wrote {orig + 1} -> read {back} -> restored -> read {final}")
    assert back == orig + 1 and final == orig, "RAM write test FAILED"
    print("RAM write test OK (flash untouched)")

elif STEP == "spin":
    out_rpm = float(sys.argv[4]) if len(sys.argv) > 4 else 5.0
    secs = float(sys.argv[5]) if len(sys.argv) > 5 else 3.0
    rotor_rpm = out_rpm * info.reduction_ratio
    print(f"rest: 9C {m.read_9c()}  2A {m.read_param(0x2A):.4f}  2B {m.read_param(0x2B):.4f}  angle {m.angle():.2f}")
    print(f"{'t':>5} {'dir':>3} {'9C.iq A':>8} {'9C.dps':>7} {'0x2A':>10} {'0x2B':>10} {'angle':>9}  status")
    try:
        for direction in (+1, -1):
            t0 = time.monotonic()
            while (t := time.monotonic() - t0) < secs:
                m.run_speed(direction * rotor_rpm, max_torque_pct=30)   # re-sent each cycle, like a host loop
                time.sleep(0.02)
                c = m.read_9c(); a, b = m.read_param(0x2A), m.read_param(0x2B); ang = m.angle(); st = m.status1()
                print(f"{t:5.2f} {direction:+3d} {c['iq']:8.2f} {c['speed_dps']:7d} {a:10.4f} {b:10.4f} {ang:9.2f}  "
                      f"{st.temp}C {st.voltage}V {','.join(st.errors) or 'ok'}", flush=True)
                if st.errors or abs(c["iq"]) > 4.0 or st.temp > 60:
                    raise RuntimeError(f"abort: errors={st.errors} iq={c['iq']} temp={st.temp}")
                time.sleep(0.15)
            m.stop()
            time.sleep(0.5)
    finally:
        m.motor_off()
        time.sleep(0.2)
        m.motor_off()
        print("MOTOR OFF sent")
    s = m.status1()
    print(f"after: {s.voltage} V, motor {s.temp} C, errors {s.errors or 'none'}, 9C {m.read_9c()}")
elif STEP == "turn":
    deg = float(sys.argv[4]) if len(sys.argv) > 4 else 360.0
    out_rpm = float(sys.argv[5]) if len(sys.argv) > 5 else 10.0
    sign = 1 if deg >= 0 else -1
    start = m.angle()
    limit_s = abs(deg) / (out_rpm * 6) * 2 + 1          # twice the expected time, then abort
    print(f"turn {deg:+.0f} deg at {out_rpm} rpm output (torque cap 30%), start angle {start:.2f}")
    t0, last = time.monotonic(), 0.0
    try:
        while True:
            m.run_speed(sign * out_rpm * info.reduction_ratio, max_torque_pct=30)
            ang = m.angle(); done = (ang - start) * sign; t = time.monotonic() - t0
            if t - last >= 0.5:
                c = m.read_9c(); st = m.status1(); last = t
                print(f"{t:5.1f}s  {done:7.1f} deg  {c['speed_dps']:4d} dps  iq {c['iq']:5.2f} A  {st.temp}C  "
                      f"{','.join(st.errors) or 'ok'}", flush=True)
                if st.errors or abs(c["iq"]) > 4.0 or st.temp > 60:
                    raise RuntimeError(f"abort: errors={st.errors} iq={c['iq']} temp={st.temp}")
            if done >= abs(deg) - 1.0:
                break
            if t > limit_s:
                raise RuntimeError("abort: took too long")
            time.sleep(0.03)
        m.stop()
    finally:
        m.motor_off(); time.sleep(0.2); m.motor_off()
        print("MOTOR OFF sent")
    time.sleep(0.3)
    end = m.angle(); s = m.status1()
    print(f"turned {end - start:+.2f} deg (start {start:.2f} -> end {end:.2f}), {s.temp} C, {s.voltage} V, "
          f"errors {s.errors or 'none'}")
elif STEP == "watchdog":
    ms = int(sys.argv[4]) if len(sys.argv) > 4 else 500
    m.set_comm_timeout(ms)
    print(f"0xB3 watchdog set to {ms} ms (motor echoed the frame)")
    try:
        t0 = time.monotonic()
        while time.monotonic() - t0 < 2.0:                    # feed it: command + poll every 50 ms
            m.run_speed(5 * info.reduction_ratio, max_torque_pct=30)
            time.sleep(0.05)
        a1, c1 = m.angle(), m.read_9c()
        print(f"running: angle {a1:.2f}, speed {c1['speed_dps']} dps -> going silent for 1.5 s")
        time.sleep(1.5)                                       # NO frames at all
        a2, c2 = m.angle(), m.read_9c()
        time.sleep(0.5)
        a3, c3 = m.angle(), m.read_9c()
        moved = a2 - a1
        print(f"after silence: moved {moved:.1f} deg in 1.5 s (would be ~45 deg if still running), "
              f"speed {c2['speed_dps']} -> {c3['speed_dps']} dps, angle drift next 0.5 s {a3 - a2:+.2f}")
        print("WATCHDOG OK: motor cut output" if abs(moved) < 30 and abs(c3['speed_dps']) <= 2 and abs(a3 - a2) < 2
              else "WATCHDOG DID NOT CUT")
    finally:
        m.set_comm_timeout(0)
        m.motor_off()
        print("watchdog back to 0, MOTOR OFF")
m.link.close()
