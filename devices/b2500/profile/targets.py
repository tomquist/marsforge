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
class NativeBinding:
    name: str
    hashes: Mapping[str, str]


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
        'discovery': '87409d34d9e4f7e1d2d4588e9b239021f07e8ff3f60a2c2bdadf90615ab7e4d0',
        'controls': '20afc24739d84677628864b573bcf4634e27e4c04a9d81d77220edaa1132ca84',
        'adaptive': '256bc6c126cd3b0b7864ff2bbbe9436a2c170df92f33a4deb193eab877d6408f',
        'cell_diagnostics': 'ae8df2bff19a0f532fd7ff585f9aa6e3135da4f56d473d927fa52cef94f1955a',
        'live_control': 'f9e29b053dcb1b6894a20725e4c57ad23c51955f1df530b8baf589ddb732c9c0',
    })),
    page_export=True)

TARGETS = MappingProxyType({t.sha256: t for t in (BASIC, LOCAL)})
PAGE_EXPORT = frozenset(t.sha256 for t in TARGETS.values() if t.page_export)
