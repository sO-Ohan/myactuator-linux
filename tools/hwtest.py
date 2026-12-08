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
m.link.close()
