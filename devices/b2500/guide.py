"""Shared user-facing explanations for the terminal and local workshop."""
from pathlib import Path
import shlex

from .build import inspect
from .profile.targets import TARGETS


GROUPS = {
    'Connection timing': {
        'keepalive': 'Check an idle MQTT connection every 45 seconds. More idle traffic.',
        'portable': 'Check idle MQTT connections every 45 seconds and set Bluetooth advertising to 200 units. Finding the device may take longer.',
    },
    'Home Assistant and local data': {
        'local': 'Answer requests for JSON readings. Your own software must ask for them.',
        'discovery': 'Show 29 sensors in Home Assistant automatically. No new switches.',
        'controls': 'Show the voltage gap between cells and add five settings for power routing, charging, adaptive mode and discharge depth.',
    },
    'Power and cell monitoring': {
        'adaptive': 'Add balancing estimates to controls. Use a meter to aim for 30 W of grid import.',
        'adaptive-tuned': 'Adaptive with a 5 W buffer and 150 W correction cap. Output may respond more slowly.',
        'quiet-start': 'Adaptive with a 100 W factory schedule and delayed reports during saves. Saved schedules still apply.',
        'cell-diagnostics': 'Include Quiet startup and add temperature warnings, voltage extremes and estimated balancing count.',
        'live-control': 'Include Cell diagnostics and adjust target and buffer without rebuilding. Changes reset on restart. Vendor uploads stop.',
        'balance': 'See which cells the controller asks to balance. You cannot start balancing.',
    },
    'Developer experiments': {
        'radio-retry': 'Adaptive with delayed reports and retried energy saves. A power cut can lose recent totals.',
        'lab': 'Redirect servers and topics to test addresses and change connection timing. The vendor app may stop working.',
        'sensors': 'Include Lab and report two raw heatsink readings. They are not temperatures in degrees.',
        'extended': 'Add to sensors. Hide device details in time requests, shorten the timeout and rename a duplicate field.',
        'observatory': 'Add balancing requests and battery monitor status to extended.',
    },
}
EXPLANATIONS = {key: text for group in GROUPS.values() for key, text in group.items()}


def guide(path):
    info = inspect(Path(path).read_bytes())
    target = TARGETS.get(info['sha256'])
    name = target.binding.telemetry.firmware if target else info['name']
    lines = [f'B2500  /  {name}', 'Simulation only. No file was written and no battery was contacted.']
    if not info['recipes']:
        return '\n'.join(lines + ['No compatible recipes. Use an original application image.'])
    names = {Path(recipe).stem for recipe in info['recipes']}
    if info['native_mqtt']:
        lines += ['', 'For Home Assistant readings, start with discovery. For a first build, try portable.',
                  'Local data needs a private MQTT server and local time service. The vendor app may stop working.',
                  'Power can still flow into the grid. Balancing estimates cannot prove a cell is discharging.']
    for title, group in GROUPS.items():
        rows = [f'  {key}.json  —  {text}' for key, text in group.items() if key in names]
        if rows:
            lines += ['', title, *rows]
    if info['native_mqtt']:
        lines += ['', 'Browser dashboard and Bluetooth radio updates require separate builds.',
                  'See docs/b2500/integrated.md for the combined version.']
    example = 'portable' if 'portable' in names else sorted(names)[0]
    lines += ['', 'Preview a recipe without saving it',
              f'  python -m marsforge b2500 plan {shlex.quote(str(path))} recipes/b2500/{example}.json',
              'Build and undo a local trial with docs/b2500/start.md.']
    return '\n'.join(lines)
