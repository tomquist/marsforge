"""HMA-1 report-specific fields and derived cell statistics."""

import math

from . import balance_forecast

# An empty unit denotes a binary sensor, None denotes a text sensor.
FIELDS = {
    "forge_version": ("Marsforge version", None),
    "grid_import_w": ("Grid import target", "W"),
    "grid_deadband_w": ("Import deadband", "W"),
    "grid_ramp_w": ("Import step cap", "W"),
    "balance_alert_mv": ("Cell spread alert level", "mV"),
    "balance_host": ("Host balance mode", ""),
    "balance_threshold_mv": ("Automatic balance threshold", "mV"),
    "balance_thermal": ("Balance temperature flags", None),
    "cell_low_mv": ("Main cell minimum", "mV"),
    "cell_high_mv": ("Main cell maximum", "mV"),
    "balance_count": ("Estimated balancing cell count", None),
    "balance_estimate": ("Estimated balance mask", None),
    "balance_alert": ("Firmware cell spread alert", ""),
    "estimated_cells": ("Estimated balance cells (1–14)", None),
    "bal": ("Host balance mask", None),
    "balance_bits": ("Set balance bits (1–16)", None),
    "bstat": ("AFE status 3", None),
    "charge_fet": ("Charge FET", ""),
    "discharge_fet": ("Discharge FET", ""),
    "afe_charge": ("AFE charging", ""),
    "afe_discharge": ("AFE discharging", ""),
    "tc": ("Charge temperature alarm", ""),
    "tf": ("Discharge temperature alarm", ""),
    "lmf": ("Rated power limited", ""),
    "sg": ("Meter connected", ""),
    "ct_type": ("Meter type", None),
    "phase": ("Phase detection", None),
    "recharge": ("Grid recharge", None),
    "phase_fault": ("Phase detection failed", ""),
    "firmware": ("MCU release", None),
    "sp": ("CT automatic power", "W"),
    "limit": ("Output threshold", "W"),
    "lmo": ("Rated output", "W"),
    "lmi": ("Rated input", "W"),
    "day_in": ("Battery charge today", "Wh"),
    "day_out": ("Battery discharge today", "Wh"),
    "day_pv": ("PV energy today", "Wh"),
    "day_inv": ("Inverter energy today", "Wh"),
}
PROBLEMS = {"balance_alert", "tc", "tf", "phase_fault"}
PACKS = (("", "Host", "a"), ("ext1_", "Extra 1", "b"), ("ext2_", "Extra 2", "c"))
METER_TYPES = ("None", "CT001", "CT001.5", "CT002", "Shelly Pro 3EM", "P1 Meter", "CT003",
               "Shelly EM Gen3", "Shelly Pro EM50", "EcoTracker", "SMR-P1", "SMR-IR",
               "SMR-TIC", "TPM2-100CT")
CELL_KEYS = {}
for i, (prefix, name, letter) in enumerate(PACKS):
    CELL_KEYS[prefix] = [f"{letter}{j:x}" for j in range(16)]
    FIELDS[f"clip{i + 1}"] = (f"CT clip {i + 1}", "W")
    for suffix, label, unit in (
        ("soc", "charge level", "%"), ("charging", "charging", ""),
        ("discharging", "discharging", ""), ("dod", "discharge depth reached", ""),
        ("uv_alarm", "undervoltage", ""), ("low", "cell minimum", "mV"),
        ("high", "cell maximum", "mV"), ("mean", "cell average", "mV"),
        ("spread", "cell spread", "mV"), ("sum", "cell sum", "V"),
        ("lowest", "lowest cell", None), ("highest", "highest cell", None),
        ("incomplete", "incomplete cell report", ""), ("wide", "spread limit reached", ""),
    ):
        FIELDS[prefix + suffix] = (f"{name} {label}", unit)
    PROBLEMS.update(prefix + k for k in ("dod", "uv_alarm", "incomplete", "wide"))
    if i:
        FIELDS[prefix + "connected"] = (f"{name} connected", "")
        FIELDS[prefix + "voltage"] = (f"{name} voltage", "V")
        FIELDS[prefix + "current"] = (f"{name} current", "A")
    for j, key in enumerate(CELL_KEYS[prefix], 1):
        FIELDS[prefix + key] = (f"{name} cell {j:02}", "mV")
for i in (1, 2):
    FIELDS[f"ntc{i}"] = (f"Heatsink {i} ADC", "counts")
    FIELDS[f"ntc{i}_c"] = (f"Heatsink {i} estimate", "°C")
    FIELDS[f"input{i}"] = (f"Input {i} charging", "")
    FIELDS[f"o{i}"] = (f"Output {i} active", "")

RAW = {"l0", "l1", "m0", "vv", "sv", "sc", "lv", "lc", "bs", "pt", "it",
       "dchrg_t", "seq_s", "ct_t"}
for keys in CELL_KEYS.values():
    RAW.update(keys)


def flag(value):
    return "ON" if value else "OFF"


def runtime(data):
    values = {}
    if "forge_version" in data:
        from . import regulation
        if (data["forge_version"] not in (5, 6) or not regulation.KEYS <= data.keys()
                or not 1 <= data.get("balance_alert_mv", 0) <= 500):
            raise ValueError("invalid adaptive telemetry settings")
        regulation.parameters(data)
        for key in ("forge_version", "grid_import_w", "grid_deadband_w", "grid_ramp_w", "balance_alert_mv"):
            values[key] = data[key]
    for key in ("tc", "tf", "lmf", "sg", "o1", "o2"):
        if key in data:
            values[key] = flag(data[key] & 1)
    for i in (1, 2):
        if f"p{i}" in data:
            values[f"input{i}"] = flag(data[f"p{i}"] & 1)
    for src, dst in (("sp", "sp"), ("lv", "limit"), ("lmo", "lmo"), ("lmi", "lmi"),
                     ("bc", "day_in"), ("bs", "day_out"), ("pt", "day_pv"), ("it", "day_inv")):
        if src in data:
            values[dst] = data[src]
    if "vv" in data:
        values["firmware"] = f"V{data['vv']}" + (f".{data['sv']}" if "sv" in data else "")
    if 0 <= data.get("ct_t", -1) < len(METER_TYPES):
        values["ct_type"] = METER_TYPES[data["ct_t"]]
    for i, (prefix, _, _) in enumerate(PACKS):
        if abs(data.get(f"m{i}", 60000)) < 60000:
            values[f"clip{i + 1}"] = data[f"m{i}"]
        if i:
            if f"b{i}" not in data:
                continue
            values[prefix + "connected"] = flag(data[f"b{i}"] & 1)
            if not data[f"b{i}"] & 1:
                continue
        if 0 <= data.get(f"a{i}", -1) <= 100:
            values[prefix + "soc"] = data[f"a{i}"]
        key = "l1" if i else "l0"
        if key in data:
            bits = data[key] >> (4 if i == 1 else 0)
            for bit, field in enumerate(("discharging", "charging", "dod", "uv_alarm")):
                values[prefix + field] = flag(bits & (1 << bit))
    return values


def diagnosis(data):
    phase, mode = data["seq_s"], data["dchrg_t"]
    values = {}
    if 0 <= phase <= 3:
        values["phase"] = ("Idle", "Detecting", "Failed", "Done")[phase]
        values["phase_fault"] = flag(phase == 2)
    if mode in (0, 1):
        values["recharge"] = ("Single phase", "Three phase")[mode]
    return values


def cells(data, spread_limit=None):
    """Exclude absent extensions. Never calculate spread across gaps or across packs."""
    values = {}
    if any(field in data for field in balance_forecast.FIELDS):
        host, threshold, mask, alert = (data.get(key, -1) for key in balance_forecast.FIELDS)
        if (host not in (0, 1) or not 20 <= threshold <= 5100 or threshold % 20
                or not 0 <= mask <= 0x3fff or alert not in (0, 1)):
            raise ValueError("invalid balance forecast")
        values.update(balance_host=flag(host), balance_threshold_mv=threshold,
                      balance_estimate=mask, balance_alert=flag(alert))
        values["estimated_cells"] = ", ".join(str(i + 1) for i in range(14) if mask & (1 << i)) or "None"
    if any(field in data for field in balance_forecast.DETAIL):
        flags, low, high, count = (data.get(key, -1) for key in balance_forecast.DETAIL)
        main = [data.get(f"a{i:x}", 0) for i in range(14)]
        if (not 0 <= flags <= 15 or not 0 < low <= high <= 5120
                or (min(main), max(main)) != (low, high)
                or "balance_estimate" not in values or count != values["balance_estimate"].bit_count()
                or (flags and count)):
            raise ValueError("inconsistent balancing details")
        values.update({key: data[key] for key in balance_forecast.DETAIL})
    if "bal" in data:
        mask = data["bal"]
        if not 0 <= mask <= 0xFFFF:
            raise ValueError("invalid balance mask")
        values["bal"] = mask
        values["balance_bits"] = ", ".join(str(i + 1) for i in range(16) if mask & (1 << i)) or "None"
    if "bstat" in data:
        status = data["bstat"]
        if not 0 <= status <= 255:
            raise ValueError("invalid AFE status")
        values.update(bstat=status, discharge_fet=flag(status & 1), charge_fet=flag(status & 2),
                      afe_discharge=flag(status & 64), afe_charge=flag(status & 128))
    for prefix, keys in CELL_KEYS.items():
        samples = [data.get(k, 0) for k in keys]
        if prefix and not any(samples):
            continue
        if samples[-2:] == [0, 0]:
            samples = samples[:-2]
        for k, mv in zip(keys, samples):
            if mv > 0:
                values[prefix + k] = mv
        incomplete = min(samples) <= 0
        values[prefix + "incomplete"] = flag(incomplete)
        if incomplete:
            continue
        low, high = min(samples), max(samples)
        values[prefix + "low"] = low
        values[prefix + "high"] = high
        values[prefix + "spread"] = high - low
        values[prefix + "mean"] = round(sum(samples) / len(samples), 1)
        values[prefix + "sum"] = sum(samples) / 1000
        if high != low:
            for field, mv in (("lowest", low), ("highest", high)):
                values[prefix + field] = f"#{samples.index(mv) + 1:02}"
        if spread_limit is not None:
            values[prefix + "wide"] = flag(high - low >= spread_limit)
    return values

def heatsinks(data):
    """Inverse of Marsemu's heatsink_adc B3950 model. Exclude rail values."""
    values = {}
    for key in ("ntc1", "ntc2"):
        if key not in data:
            continue
        adc = data[key]
        if not 0 <= adc <= 4095:
            raise ValueError("invalid 12-bit ADC reading")
        values[key] = adc
        if 0 < adc < 4095:
            resistance_kohm = 3.09 * adc / (4096 - adc)
            kelvin = 1 / (1 / 298.15 + math.log(resistance_kohm / 10) / 3950)
            values[key + "_c"] = round(kelvin - 273.15, 1)
    return values
