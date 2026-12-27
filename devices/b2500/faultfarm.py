"""Offline SH367309 model qualification, with no controller firmware or real IO."""
import argparse
from collections import Counter
import hashlib
from itertools import product
import json
import logging
from types import SimpleNamespace


def vectors():
    # The stock model's default EEPROM has 1,800/4,100 mV boundaries,
    # 40 s voltage delay and 2 s temperature delay. Exercise both sides
    # and equality. Recovery always goes back to a nominal pack.
    for soc, amps in product((0, 5, 50, 95, 100), (-5, 0, 5)):
        for cell, mv, cycles in product(range(1, 15), (1799, 1800, 1801, 4099, 4100, 4101), (399, 400)):
            yield "cell", soc, amps, {f"cell{cell}": mv}, cycles
        for n, fault, cycles in product((1, 2, 3), ("open", "short"), (19, 20)):
            yield "temperature", soc, amps, {f"ntc{n}": fault}, cycles
        for cell, fault in product(range(1, 15), ("open", "short")):
            yield "combined", soc, amps, {f"cell{cell}": 4101, f"ntc{(cell - 1) % 3 + 1}": fault}, 400


def bench(profile="b2500-v3", **options):
    from marsemu.core.machine import Machine
    from marsemu.periph import n32g45x
    from marsemu.plant.b2500 import B2500Plant
    machine = Machine()
    n32g45x.build(machine, uid=bytes(12), flash_kb=256)
    emu = SimpleNamespace(machine=machine, profile=SimpleNamespace(name=profile),
                          image=bytes(64), base=0x08000000)
    return B2500Plant(emu, **options)


def exercise(plant, case):
    from marsemu.periph.sh367309 import Sh367309
    group, soc, amps, faults, cycles = case
    for cell in plant.pack.cells:
        cell.soc = soc / 100
    # Frozen sensor inputs, no switching converters or MCU. Fresh front end
    # for each independent trial and no carryover from earlier trips.
    chip = Sh367309()
    plant.override("current", amps)
    for name, value in faults.items():
        plant.override(name, value)
    plant._sense(chip)
    expected = set()
    for name, value in faults.items():
        if name.startswith("cell"):
            if value < 1800:
                expected.add("UV")
            elif value > 4100:
                expected.add("OV")
        elif value == "open":
            expected.update(("UTC", "UTD"))
        elif value == "short":
            expected.update(("OTC", "OTD"))

    def check(i, wanted):
        if chip.trips != wanted:
            return f"cycle {i} expected {sorted(wanted)}, got {sorted(chip.trips)}"
        hot_or_cold = bool(wanted - {"OV", "UV"})
        # The default ENMOS setting requests the charge path during discharge.
        discharge = not (hot_or_cold or "UV" in wanted)
        charge = amps < 0 or not (hot_or_cold or "OV" in wanted)
        if chip.fets() != discharge + 2 * charge:
            return f"unexpected FET state at cycle {i}"
        if hot_or_cold and chip.balancing():
            return f"thermal interlock at cycle {i}"

    error = None
    for i in range(1, cycles + 1):
        chip.cycle()
        wanted = set()
        if i >= 20:
            wanted.update(expected - {"OV", "UV"})
        if i >= 400:
            wanted.update(expected & {"OV", "UV"})
        error = check(i, wanted)
        if error:
            break
    tripped = sorted(chip.trips)
    amps = 0  # No simulated sensor offset during recovery.
    for name in (*faults, "current"):
        plant.override(name)
    for cell in plant.pack.cells:
        cell.soc = 0.5
    plant._sense(chip)
    for i in range(1, 21):
        chip.cycle()
        remaining = set(tripped) if i < 2 else set(tripped) - {"OV", "UV"} if i < 20 else set()
        error = error or check(cycles + i, remaining)
    return tripped, error


def campaign(cases):
    from marsemu.periph.sh367309 import DEFAULT_EEPROM
    p = bench()
    categories, trips = Counter(), Counter()
    failures, failed, cycles = [], 0, 0
    evidence = hashlib.sha256()
    for case in cases:
        observed, error = exercise(p, case)
        categories[case[0]] += 1
        trips.update(observed)
        cycles += case[-1] + 20
        record = {"vector": case, "trips": observed, "error": error}
        evidence.update((json.dumps(record, sort_keys=True) + "\n").encode())
        if error:
            failed += 1
            if len(failures) < 20:
                failures.append(record)
    total = sum(categories.values())
    if not total:
        raise ValueError("no test vectors")
    return dict(scope="Marsemu SH367309 default EEPROM, frozen B2500 plant inputs, no MCU",
                eeprom_sha256=hashlib.sha256(DEFAULT_EEPROM).hexdigest(),
                status="fail" if failed else "pass", cases=total, passed=total-failed, failed=failed,
                categories=categories, trips=trips, planned_cycles=cycles, first_failures=failures,
                results_sha256=evidence.hexdigest())


def dynamic_case(profile, soc, extra, fault):
    """Run a fixed switch schedule against Marsemu's converters and battery."""
    import math
    from marsemu.plant.battery import LfpPack
    def battery(percent):
        return LfpPack(cells_n=14, capacity_ah=50, soc=percent / 100)
    plant = bench(profile, pack=battery(soc), pv=[300, 300],
                  extension_packs=[battery(level) for level in (5, 95)[:extra]])
    # No processor is running. Tick the model by hand, like Marsemu's
    # standalone plant tests. Avoid queuing events on the inactive clock.
    plant._schedule = lambda: None
    plant._layout_pending = False
    plant.tim8.regs.update({0x3C: int(4374 - 62 * plant.arrays[0].vmp), 0x40: 0})
    plant.tim2.regs.update({0x40: int(4374 - 62 * plant.arrays[1].vmp), 0x3C: 0})
    plant.dac.regs.update({0x00: 0x10001, 0x08: 1456, 0x14: 1456})
    pins = (12,) if plant.v1 else (6, 7, 14, 15)
    plant.gpiob.regs[0x0C] = sum(1 << pin for pin in pins)
    peak = 0.0
    trips = set()
    errors = set()
    inv = "inverter2" if plant.v1 else "inverter1"
    for tick in range(2000):
        if tick == 1300:
            plant.override(inv, "off")
            for n in range(1, extra + 1):
                plant.override(f"ext{n}", "off")
            plant.override("ntc2", fault)
            plant.set_pv([0, 0])
        if tick == 1600:
            for name in list(plant.overrides):
                plant.override(name)
            plant.set_pv([300, 300])
        before = plant.afe.fets()
        plant._tick()
        current = plant.pack.current_a
        trips.update(plant.afe.trips)
        peak = max(peak, plant.ac_power)
        if not math.isfinite(current) or not 0 <= plant.ac_power <= 764.001:
            errors.add("current or output outside model bounds")
        if (current > 0 and not before & 2) or (current < 0 and not before & 1):
            errors.add("pack current through open FET")
        if any(not x.connected and x.pack.current_a != 0 for x in plant.ext):
            errors.add("current through unplugged extension")
        if any(not invr.connected and o.power != 0 for invr, o in zip(plant.inverters, plant.out)):
            errors.add("power through unplugged inverter")
        if plant.v1 and tick < 1300:
            if not plant.passthrough_on or plant.pv[1].power + plant.out[1].power > 301:
                errors.add("v1 panel routing or power limit")
    expected = {"UTC", "UTD"} if fault == "open" else {"OTC", "OTD"}
    if not expected <= trips or plant.afe.trips or plant.overrides:
        errors.add("thermal trip or release")
    if peak <= 0:
        errors.add("no output before dropout")
    return dict(profile=profile, soc=soc, extensions=extra, ntc2=fault, peak_ac_w=round(peak, 2),
                trips=sorted(trips), errors=sorted(errors))


def dynamic():
    results = [dynamic_case(profile, soc, extra, fault)
               for profile, extra in (("b2500-v1", 0), ("b2500-v3", 0), ("b2500-v3", 1), ("b2500-v3", 2))
               for soc, fault in product((0, 5, 50, 95, 100), ("open", "short"))]
    failed = sum(bool(r["errors"]) for r in results)
    return dict(scope="Marsemu B2500 plant only, fixed virtual switch schedule, no MCU",
                cases=len(results), status="fail" if failed else "pass",
                passed=len(results)-failed, failed=failed, ticks_per_case=2000, results=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plant", action="store_true", help="dynamic converter and disconnect campaign")
    args = parser.parse_args()
    logging.getLogger("marsemu.periph.sh367309").setLevel(logging.ERROR)
    result = dynamic() if args.plant else campaign(vectors())
    print(json.dumps(result, indent=2))
    raise SystemExit(int(bool(result["failed"])))
