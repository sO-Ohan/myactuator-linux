"""Parameter table of the MyActuator setup protocol (generic command 0xC0).

Reverse-engineered from MYACTUATOR Setup Software V4.0 (build 250704); see
myactuator-re/notes/PROTOCOL.md. Every value travels as float32; `ptype` is how the
vendor tool interprets it.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class PType(Enum):
    FLOAT = "float"
    INT = "int"
    BOOL = "bool"
    U8 = "u8"


@dataclass(frozen=True)
class Param:
    idx: int
    key: str
    name: str            # English name used by the vendor XLSX export
    group: str
    ptype: PType = PType.FLOAT
    unit: str = ""
    extended: bool = False   # only present when the variant tag (idx 0x3A) == VARIANT_EXTENDED
    risky: bool = False      # wrong value can stop the motor from running / needs recalibration
    lo: float | None = None
    hi: float | None = None
    note: str = ""

    def coerce(self, value: float) -> float:
        if self.ptype in (PType.INT, PType.U8):
            return float(round(value))
        if self.ptype is PType.BOOL:
            return 1.0 if value else 0.0
        return float(value)

    def display(self, value: float | None) -> str:
        if value is None:
            return ""
        if self.ptype is PType.BOOL:
            return "1" if value else "0"
        if self.ptype in (PType.INT, PType.U8):
            return str(int(round(value)))
        return f"{value:.6g}"


VARIANT_EXTENDED = 0x1000FBCD

GROUPS = {
    "info": "Motor info",
    "encoder": "Encoder / calibration",
    "pid": "PID",
    "protection": "Protection",
    "planning": "Planning / limits",
    "motor": "Motor parameters",
}

P = PType
PARAMS: list[Param] = [
    # --- info (read: 004b2ee0, save: 004b4e20 -> C1)
    Param(0x01, "motor_number", "Motor Nunber", "info", P.FLOAT),
    Param(0x02, "factory_time", "Factory Time", "info", P.INT),
    Param(0x03, "reduction_ratio", "Reduction Ratio", "info", P.FLOAT, risky=True, lo=1, hi=1000,
          note="Used by the vendor tool to scale speed commands."),
    # --- encoder / calibration (read: 004afac0, save: 004b03d0 -> C1, 0x76)
    Param(0x0B, "powerdown_save_multiturn", "Enabled Powerdown Save MultTurn", "encoder", P.BOOL),
    Param(0x0C, "pole_pairs", "Pole-Paris", "encoder", P.INT, risky=True, lo=1, hi=64,
          note="Wrong value: motor cannot commutate. Never change without the datasheet."),
    Param(0x0D, "encoder_resolution", "Single-Resolution Value (Pulses)", "encoder", P.INT, "pulses",
          risky=True, lo=1, hi=1 << 24),
    Param(0x0E, "calib_current", "Calibrat Current(A)", "encoder", P.FLOAT, "A", risky=True, lo=0, hi=20,
          note="Current used during encoder calibration. Keep below rated current."),
    Param(0x0F, "change_direction", "Change Motor Direction", "encoder", P.BOOL, risky=True),
    Param(0x10, "exchange_phase", "Exchange phase", "encoder", P.BOOL, risky=True),
    Param(0x11, "encoder_calib_value", "Encoder Calibrat Value", "encoder", P.INT, risky=True,
          note="Result of calibration. Do not edit by hand."),
    Param(0x33, "outencoder", "OUTENCODER", "encoder", P.U8, extended=True, risky=True),
    Param(0x34, "outencoder_1", "OUTENCODER_1", "encoder", P.FLOAT, extended=True, risky=True),
    Param(0x35, "outencoder_2", "OUTENCODER_2", "encoder", P.U8, extended=True, risky=True),
    Param(0x36, "outencoder_3", "OUTENCODER_3", "encoder", P.U8, extended=True, risky=True),
    Param(0x37, "outencoder2_1", "OUTENCODER2_1", "encoder", P.FLOAT, extended=True, risky=True),
    Param(0x38, "outencoder2_2", "OUTENCODER2_2", "encoder", P.U8, extended=True, risky=True),
    Param(0x39, "outencoder2_3", "OUTENCODER2_3", "encoder", P.U8, extended=True, risky=True),
    # --- PID (read: 004b3430, save: 004b6410 -> C2, C1). D-axis loop not exposed by firmware.
    Param(0x08, "pos_kp", "Position Loop KP", "pid"),
    Param(0x09, "pos_ki", "Position Loop KI", "pid"),
    Param(0x0A, "pos_kd", "Position Loop KD", "pid"),
    Param(0x31, "pos_t", "Position Loop T(Filter)", "pid"),
    Param(0x06, "spd_kp", "Speed Loop KP", "pid"),
    Param(0x07, "spd_ki", "Speed Loop KI", "pid"),
    Param(0x2D, "spd_kd", "Speed Loop KD", "pid"),
    Param(0x30, "spd_t", "Speed Loop T(Filter)", "pid"),
    Param(0x04, "cur_kp", "Q-Axis Current KP", "pid"),
    Param(0x05, "cur_ki", "Q-Axis Current KI", "pid"),
    Param(0x2C, "cur_kd", "Q-Axis Current KD", "pid"),
    Param(0x2E, "cur_r", "Q-Axis Current R(Slope)", "pid"),
    Param(0x2F, "cur_t", "Q-Axis Current T(Filter)", "pid"),
    # --- protection (read: 004b0e70, save: 004b1450 -> C1)
    Param(0x13, "over_voltage", "Over Voltage(V)", "protection", P.FLOAT, "V", lo=0, hi=100),
    Param(0x14, "low_voltage", "Low Voltage(V)", "protection", P.FLOAT, "V", lo=0, hi=100),
    Param(0x15, "stall_time", "Stall Time Limit(s)", "protection", P.FLOAT, "s", lo=0, hi=600),
    Param(0x16, "brake_start_duty", "E-Brake Start Duty Cycle(%)", "protection", P.FLOAT, "%", lo=0, hi=100),
    Param(0x17, "current_sense_res", "Current Sample Res(mΩ)", "protection", P.FLOAT, "mΩ", risky=True,
          note="Hardware constant of the driver board. Wrong value breaks current measurement."),
    Param(0x18, "brake_hold_duty", "E-Brake Hold Duty Cycle(%)", "protection", P.FLOAT, "%", lo=0, hi=100),
    Param(0x19, "brake_mode", "Brake Mode", "protection", P.INT),
    Param(0x3F, "enc2_abnormal_value", "Encoder Abnormal Value", "protection"),
    Param(0x40, "enc2_abnormal_speed", "Encoder Abnormal Speed", "protection"),
    Param(0x41, "auto_error_recovery", "Automatic Error Recovery", "protection", P.BOOL),
    # --- planning (read: 004b1910, save: 004b1ec0 -> C1)
    Param(0x1A, "max_pos_angle", "Max Positive Position(Deg)", "planning", P.FLOAT, "deg"),
    Param(0x1B, "min_neg_angle", "Min Negative Position(Deg)", "planning", P.FLOAT, "deg"),
    Param(0x1C, "pos_max_acc", "Position Plan Max Acc(Dps/s)", "planning", P.FLOAT, "dps/s"),
    Param(0x1D, "pos_max_dec", "Position Plan Max Dec(Dps/s)", "planning", P.FLOAT, "dps/s"),
    Param(0x1E, "pos_max_speed", "Position Plan Max Speed(RPM)", "planning", P.FLOAT, "rpm"),
    Param(0x1F, "spd_max_acc", "Speed Plan Max Acc(Dps/s)", "planning", P.FLOAT, "dps/s"),
    Param(0x20, "spd_max_dec", "Speed Plan Max Dec(Dps/s)", "planning", P.FLOAT, "dps/s"),
    Param(0x21, "motor_position_zero", "Motor Position Zero", "planning", P.INT, "pulse", risky=True),
    Param(0x3E, "kt_out", "KT_OUT", "planning", P.FLOAT, "Nm/A", risky=True),
    # --- motor params (read: 004b2340, save: 004b2930 -> C1)
    Param(0x22, "rated_current", "Rated Current(A)", "motor", P.FLOAT, "A", risky=True),
    Param(0x23, "max_current", "Max Current(A)", "motor", P.FLOAT, "A", risky=True),
    Param(0x24, "stall_current", "Stall Current(A)", "motor", P.FLOAT, "A", risky=True),
    Param(0x25, "overtemp_shutdown", "Shutdown Temp(℃)", "motor", P.FLOAT, "°C", lo=0, hi=150),
    Param(0x26, "overtemp_resume", "Resume Temp(℃)", "motor", P.FLOAT, "°C", lo=0, hi=150),
    Param(0x27, "max_speed", "Max Speed(RPM)", "motor", P.FLOAT, "rpm"),
    Param(0x28, "nominal_speed", "Nominal Speed(RPM)", "motor", P.FLOAT, "rpm"),
    Param(0x29, "enable_2nd_encoder", "Enable 2nd Encoder", "motor", P.INT, risky=True, lo=0, hi=3),
    Param(0x32, "can_filter", "Enable CAN Filter", "motor", P.BOOL),
    Param(0x3B, "enable_ethercat", "Enable EtherCAT", "motor", P.BOOL, risky=True,
          note="Switching the bus type can make the motor unreachable over CAN."),
    Param(0x3D, "thermistor", "Select Thermistor", "motor", P.INT, risky=True),
]

BY_IDX = {p.idx: p for p in PARAMS}
BY_KEY = {p.key: p for p in PARAMS}

# PID table layout used by the GUI: rows x columns, None = not available in firmware
PID_ROWS = [("Position", ("pos_kp", "pos_ki", "pos_kd", None, "pos_t")),
            ("Speed", ("spd_kp", "spd_ki", "spd_kd", None, "spd_t")),
            ("Current (Q)", ("cur_kp", "cur_ki", "cur_kd", "cur_r", "cur_t"))]
PID_COLS = ("KP", "KI", "KD", "R (slope)", "T (filter)")

# Vendor save order per group and the commands sent after the writes.
GROUP_ORDER = {
    "info": [0x01, 0x02, 0x03],
    "encoder": [0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39],
    "pid": [0x08, 0x09, 0x0A, 0x31, 0x06, 0x07, 0x2D, 0x30, 0x04, 0x05, 0x2C, 0x2E, 0x2F],
    "protection": [0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x3F, 0x40, 0x41],
    "planning": [0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F, 0x20, 0x21, 0x3E],
    # 0x32 (CAN filter) is written by the vendor with function control `20 02 00 00 <en>`, not C0.
    "motor": [0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x32, 0x29, 0x22, 0x3B, 0x3D],
}
FUNCTION_CONTROL_WRITE = {0x32: 0x02}   # idx -> 0x20 function index
GROUP_POST = {  # after writing: vendor sequence
    "info": ["C1"],
    "encoder": ["C1", "REBOOT"],
    "pid": ["C2", "C1"],
    "protection": ["C1"],
    "planning": ["C1"],
    "motor": ["C1"],
}


def group_params(group: str, extended: bool) -> list[Param]:
    return [BY_IDX[i] for i in GROUP_ORDER[group] if extended or not BY_IDX[i].extended]


# 0x9A error-state bits (disasm 0x4223b8)
ERROR_BITS = {
    0x0001: "hardware overcurrent",
    0x0002: "motor stall",
    0x0004: "under-voltage",
    0x0008: "over-voltage",
    0x0010: "phase overcurrent",
    0x0040: "power overrun",
    0x0080: "calibration parameter write error",
    0x0100: "overspeed",
    0x0800: "board over-temperature",
    0x1000: "motor over-temperature",
    0x2000: "encoder calibration error",
    0x4000: "encoder data error",
}


def decode_errors(state: int) -> list[str]:
    out = [name for bit, name in ERROR_BITS.items() if state & bit]
    unknown = state & ~sum(ERROR_BITS)
    if unknown:
        out.append(f"unknown bits 0x{unknown:04X}")
    return out
