"""Reviewed application bindings. Offsets are relative to the stock file."""
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class Communications:
    mqtt_open: int
    mqtt_command: int
    keepalive: int
    advertising: int
    duplicate_field: int
    urls: tuple[int, int, int, int, int]
    subscriptions: tuple[int, int]
    echoes: tuple[int, int]
    publications: tuple[int, int]
    parsers: tuple[int, int, int]
    dual_subscription: int


@dataclass(frozen=True)
class Telemetry:
    firmware: str
    runtime_format: int
    electrical_format: int
    cells_format: int
    upload_format: int
    cell_hook: int
    electrical_entry: int
    buffer_limit: int
    mqtt_call: int
    mqtt_task: int
    sprintf: int
    afe_read: int
    adc_buffer: int
    clock_call: int
    timer: int
    at_timer: int
    accounting: int
    guard_slot: int | None = None

    @property
    def gate(self):
        return self.cells_format + 0x100


@dataclass(frozen=True)
class NativeBinding:
    name: str
    hashes: Mapping[str, str]
    telemetry: Telemetry
    compact: bool = True


@dataclass(frozen=True)
class Target:
    sha256: str
    version: int
    communications: Communications
    binding: NativeBinding | None = None
    page_export: bool = False

    @property
    def native_mqtt(self):
        return self.binding is not None and TARGETS.get(self.sha256) is self

    @property
    def name(self):
        return f'HMA-1 V{self.version}'


# Offsets vary independently, even within one build. Never infer a common delta.
BASIC = Target(
    '73d8f642a08dfed39b4f64090fb85d81498ca91f812fb22de657dcafd95a1a3f', 230,
    Communications(
        mqtt_open=0x1851E, mqtt_command=0x2FE00, keepalive=0x1AA38,
        advertising=0xA268, duplicate_field=0x2EEC2,
        urls=(0x2F54C, 0x2F594, 0x2F5E4, 0x2F63C, 0x2F900),
        subscriptions=(0x18970, 0x189B0), echoes=(0x1AC44, 0x1AC88),
        publications=(0x1B57C, 0x1B5C0), parsers=(0x28CD8, 0x28D98, 0x28DBC),
        dual_subscription=0x2F390),
    binding=NativeBinding('compact_mqtt', MappingProxyType({
        'discovery': 'a9c8fef95bf09451567f6e800f692d2935f097438a61e1e49337dadfcaa3bac7',
        'controls': '6559e03828367e91e7c0824c8aab963a35eaf74a86be64b19e3ee3242cb41f5a',
        'adaptive': '1aadb65fea804ee0ebb05e59291942a89dc9d198176f92000e2fef701f9a1e16',
    }),
        Telemetry(firmware='V230.7', runtime_format=0x2EED4, electrical_format=0x2F23C,
                  cells_format=0x2F3E4, upload_format=0x2F68C, cell_hook=0x1AE86,
                  electrical_entry=0x1B19C, buffer_limit=0x1B31E, mqtt_call=0xEBBA,
                  mqtt_task=0x1AA58, sprintf=0x26760, afe_read=0x2A994, adc_buffer=0x20007E8C,
                  clock_call=0x128D8, timer=0x23F90, at_timer=0x20007DB0,
                  accounting=0x20007BC6, guard_slot=0x2FB48)),
    page_export=True)

LOCAL = Target(
    'c7e818e2b0008533c19ae286f5d023e207e840ae7e2f6e171fe9cda22531eb2c', 232,
    Communications(
        mqtt_open=0x1876A, mqtt_command=0x2FE00, keepalive=0x1AC84,
        advertising=0xA3C8, duplicate_field=0x2F16E,
        urls=(0x2F7F8, 0x2F840, 0x2F890, 0x2F8E8, 0x2FBAC),
        subscriptions=(0x18BBC, 0x18BFC), echoes=(0x1AE90, 0x1AED4),
        publications=(0x1B7C8, 0x1B80C), parsers=(0x290CC, 0x2918C, 0x291B0),
        dual_subscription=0x2F63C),
    binding=NativeBinding('local_mqtt', MappingProxyType({
        'discovery': '76626f24d5dfae15ae5e3c73b5c7556b91092da583b3915ed42ab938f5118ffd',
        'controls': 'ed5d0ab07aa2803b35a4f9dc2b55f6170f8fab3859ac364a67a59b1f0c9d3743',
        'adaptive': '6a24ec06a94476d00d8f662c3686d730dd0b2d72e7c933f90da025d00bc4899c',
        'cell_diagnostics': '7dd29acfc13373c49bb887c25a9db121193f8e348b4731d4fd8423c0d9a89ef3',
        'live_control': '8aac147e78aeea4b922f519b1f3aa0b58297109213f34c3b7c001bc16006e6ad',
    }), Telemetry(firmware='V232.2', runtime_format=0x2F180, electrical_format=0x2F4E8,
                  cells_format=0x2F690, upload_format=0x2F938, cell_hook=0x1B0D2,
                  electrical_entry=0x1B3E8, buffer_limit=0x1B56A, mqtt_call=0xEDBA,
                  mqtt_task=0x1ACA4, sprintf=0x26B54, afe_read=0x2ACB4, adc_buffer=0x20007E98,
                  clock_call=0x12AE8, timer=0x24384, at_timer=0x20007DBC,
                  accounting=0x20007BCE), compact=False),
    page_export=True)

TARGETS = MappingProxyType({t.sha256: t for t in (BASIC, LOCAL)})
PAGE_EXPORT = frozenset(t.sha256 for t in TARGETS.values() if t.page_export)
