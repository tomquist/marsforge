"""Estimate per-cell eligibility intervals between consecutive simulated MQTT reports."""
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Sample:
    time: float
    mask: int | None
    model: int | None
    host: str | None
    threshold: int | None
    edge: int
    alert: bool | None
    spread: int | None
    thermal: int | None


class BalanceHistory:
    """Keep unknown states separate from an observed zero mask."""

    def __init__(self, period=10):
        if not 10 <= period <= 30:
            raise ValueError('expected report interval must be 10..30 s')
        self.max_gap = period * 1.5
        self.samples = deque(maxlen=144)

    def record(self, t, values, model=None):
        """Accept values from monitor.decode, or an empty dict for a bad cell frame."""
        mv = [values.get(f'a{i:x}', 0) for i in range(14)]
        complete = (min(mv) > 0 and max(mv) <= 5120 and
                    not values.get('ae') and not values.get('af'))
        mask = values.get('balance_estimate') if complete else None
        threshold = values.get('balance_threshold_mv')
        host = values.get('balance_host')
        # An integer mV report can round a cell just above threshold down to equality.
        edge = 0
        if mask is not None and host == 'OFF':
            edge = sum(1 << i for i, v in enumerate(mv) if v == threshold)
        if self.samples and t < self.samples[-1].time:
            self.samples.clear()
        self.samples.append(Sample(t, mask, model, host, threshold, edge,
                                   values.get('balance_alert') == 'ON' if mask is not None else None,
                                   max(mv) - min(mv) if complete else None,
                                   values.get('balance_thermal') if mask is not None else None))

    def report(self, now):
        """Count only consistent endpoints. Never extrapolate past the last frame."""
        if not self.samples:
            return dict(reports=0, warnings=['no_cell_reports'])
        last = self.samples[-1]
        age = round(now - last.time, 3)
        stale = age > self.max_gap
        elapsed = last.time - self.samples[0].time
        eligible, unknown = [0.] * 14, [0.] * 14
        warnings = set()
        compared = mismatches = alert_run = 0
        thermal_s = 0.
        previous = None
        for current in self.samples:
            if current.mask is None:
                warnings.add('missing_forecast')
            elif current.model is not None:
                compared += 1
                mismatches += current.mask != current.model
            if current.edge:
                warnings.add('threshold_rounding')
            if previous:
                dt = current.time - previous.time
                if dt > self.max_gap:
                    warnings.add('report_gap')
                    alert_run = 0
                valid = (dt <= self.max_gap and previous.mask is not None and
                         current.mask is not None and previous.host == current.host and
                         previous.threshold == current.threshold)
                if valid and previous.thermal and current.thermal:
                    thermal_s += dt
                uncertain = 0x3fff
                if valid:
                    uncertain = (previous.mask ^ current.mask) | previous.edge | current.edge
                    for frame in (previous, current):
                        if frame.model is not None:
                            uncertain |= frame.mask ^ frame.model
                for i in range(14):
                    bit = 1 << i
                    if uncertain & bit:
                        unknown[i] += dt
                    elif current.mask & bit:
                        eligible[i] += dt
            alert_run = alert_run + 1 if current.alert else 0
            previous = current
        if stale:
            warnings.add('stale')
        elif alert_run:
            warnings.add('persistent_spread' if alert_run >= 3 else 'spread_alert')
        if last.thermal and not stale:
            warnings.add('thermal_interlock')
        if mismatches:
            warnings.add('model_mismatch')
        detailed = sum(frame.thermal is not None for frame in self.samples)
        return dict(reports=len(self.samples), window_s=round(elapsed, 3), age_s=age,
                    thermal_reports=detailed, latest_thermal_flags=last.thermal,
                    estimated_thermal_block_s=round(thermal_s, 3) if detailed else None,
                    latest_spread_mv=last.spread, current_estimate=None if stale else last.mask,
                    latest_model=last.model, model_comparisons=compared, model_mismatches=mismatches,
                    warnings=sorted(warnings),
                    cells=[dict(cell=i+1, estimated_eligible_s=round(eligible[i], 3),
                                unknown_s=round(unknown[i], 3)) for i in range(14)])
