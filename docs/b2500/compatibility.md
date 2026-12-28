# B2500 version coverage

See [firmware profiles](firmware-profiles.md) for per-image recipes and the MCU memory maps.

Scope is the local HMA, HMB and HMJ B2500 archive. 139 paths collapse to
99 unique files by SHA-256. See [the catalog](../../devices/b2500/catalog.json) for all
aliases and full hashes. No filename can override a fingerprint mismatch.

| Images | Application offset | Build and verification |
|---:|---|---|
| 4 | 0 | Early single images. No known container checksum. Emulator only. |
| 67 | 0x2800 | Portable settings and [staged install and restore](../../verification/b2500/v4/staged.jsonl) |
| 25 | 0x7800 | Portable settings and [BLE round trips](../../verification/b2500/v4/ble.jsonl) on all 25. See [limits](qualification.md). |
| 3 | Migration tools | Identification and reset only. Patching refused. |

All 96 applications support the [portable recipe](../../recipes/b2500/portable.json).
The [matrix](../../verification/b2500/matrix.jsonl) checks local activation and rollback,
5 ms of Marsemu execution, and replay of the actual advertising and
keepalive commands from flash through a fresh simulated FC41D parser.
The replay proves command acceptance. It cannot establish that the MCU
reaches those calls or stays online. The optional HTTP domain replacement
takes exactly 12 ASCII characters on portable builds. It was checked
statically, without contacting external servers. Use trusted endpoints only.

Longer stock and candidate runs reached MQTT subscription on
[HMA V119](../../verification/b2500/hma-v119.json), [HMB V121](../../verification/b2500/hmb-v121.json), [HMB V144.1](../../verification/b2500/hmb-v144.json),
[HMJ V118](../../verification/b2500/hmj-v118.json), [V230](../../verification/b2500/v230-lab.json) and
[V232](../../verification/b2500/v232-extended.json). The last two have additional
version-specific edits and programmer export. The balance experiment is
excluded from programmer export. No hardware installation has been verified.

## Reproduce from a local archive

Use the directory containing the relative paths in the catalog.
Matrix commands process available images. Archive tests expect all files.

```sh
export B2500_ARCHIVE=../hm2500/firmware/downloads
python -m b2500.matrix "$B2500_ARCHIVE" --jobs 2 > reset.jsonl
python -m b2500.matrix "$B2500_ARCHIVE" --staged --jobs 2 > staged.jsonl
python -m unittest tests.b2500.test_catalog tests.b2500.test_records
```

The last command checks the reports shipped in evidence against the local
images. A flash digest covers all simulated flash, including runtime data.
Use the application digest when comparing staged restores.

## Stock fingerprints

| Image | SHA-256 prefix | Update test |
|---|---|---|
| HMA B2500V23_All_V163 | 595ff7ef2603ba | Staged round trip |
| HMA B2500V23_All_V200.1 | 0b76e195905c18 | Staged round trip |
| HMA B2500V23_All_V200.2 | 9f31137058fb54 | Staged round trip |
| HMA B2500V23_All_V200.5 | fab1341c685738 | Staged round trip |
| HMA B2500V23_All_V210.21 | 865caaf7a42b26 | Staged round trip |
| HMA B2500V23_All_V210.22 | 78f84593c3dcef | Staged round trip |
| HMA B2500V23_All_V210.23 | 75812168e13a2a | Staged round trip |
| HMA B2500V23_All_V210.26 | cb42fad9b65b38 | Staged round trip |
| HMA B2500V23_All_V211.1 | 9440fff0cb8e5f | Staged round trip |
| HMA B2500V23_All_V211.10 | 7ce54fe838aea8 | Staged round trip |
| HMA B2500V23_All_V211.2 | 8b9d0f4d97e54f | Staged round trip |
| HMA B2500V23_All_V212.18 | 33435dbca4e2f1 | Staged round trip |
| HMA B2500V23_All_V214.13 | 03fbc0e97beeb8 | Staged round trip |
| HMA B2500V23_All_V214.2 | d5d2f9e18a3e86 | Staged round trip |
| HMA B2500V23_All_V215.1_AP_test | 04b95ef9a016b5 | Staged round trip |
| HMA B2500V23_All_V215.3 | f8dfd33f0f6bf8 | Staged round trip |
| HMA B2500V23_All_V215.5 | e7a51c7da6cb45 | Staged round trip |
| HMA B2500V23_All_V216.17 | e97ba997da17d5 | Staged round trip |
| HMA B2500V23_All_V217.18 | 0618866df678f0 | Staged round trip |
| HMA B2500V23_All_V217.21 | 619874b935b21e | Staged round trip |
| HMA B2500V23_All_V217.22 | 12219dd24f4052 | Staged round trip |
| HMA B2500V23_All_V218.10 | d1d592e70b2859 | Staged round trip |
| HMA B2500V23_All_V218.5 | 43662ecbc13921 | Staged round trip |
| HMA B2500V23_All_V218.6 | cd965eb3382198 | Staged round trip |
| HMA B2500V23_All_V218.7 | a686022b687254 | Staged round trip |
| HMA B2500V23_All_V218.8 | bb5945d276d1b9 | Staged round trip |
| HMA B2500V23_All_V219.1 | b9f6246cb3de43 | Staged round trip |
| HMA B2500V23_All_V219.10 | 030d683eceaec2 | Staged round trip |
| HMA B2500V23_All_V219.11 | 07ac4944271cca | Staged round trip |
| HMA B2500V23_All_V219.2 | a713c02ce703d9 | Staged round trip |
| HMA B2500V23_All_V219.7 | bd9652c51b28ee | Staged round trip |
| HMA B2500V23_All_V219.8 | c0b4b0ffac0fea | Staged round trip |
| HMA B2500V23_All_V220.11 | 3e5e8ba45c4c53 | Staged round trip |
| HMA B2500V23_All_V220.12 | a21940390eecd9 | Staged round trip |
| HMA B2500V23_All_V221.1 | 1dccbaa753ed19 | Reset only |
| HMA B2500V23_All_V221.1 | fa82781b2169e5 | Reset only |
| HMA B2500V23_All_V221.2 | 70e1ae9c85c268 | Staged round trip |
| HMA B2500V23_All_V221.3 | d355dc238f7561 | Staged round trip |
| HMA B2500V23_All_V221.4 | 0a360e68f1b34e | Staged round trip |
| HMA B2500V23_All_V221.5 | 69178e7574e4d4 | Staged round trip |
| HMA B2500V23_All_V221.6 | 8c566aed85899a | Staged round trip |
| HMA B2500V23_All_V221.7 | 753c2841476426 | Staged round trip |
| HMA B2500V23_All_V222.1 | 27dda84e0c9f81 | BLE round trip |
| HMA B2500V23_All_V223.1 | d728076f9276f0 | Reset only |
| HMA B2500V23_All_V224.1 | 07748346beb382 | BLE package |
| HMA B2500V23_All_V224.14 | 768769b52730be | BLE package |
| HMA B2500V23_All_V224.3 | 8e71910c1f62b8 | BLE package |
| HMA B2500V23_All_V224.5 | 5384dfdbf0d8bd | BLE package |
| HMA B2500V23_All_V224.8 | 4c03afdbd3fcae | BLE package |
| HMA B2500V23_All_V226.5 | 222e2634c19f4b | BLE package |
| HMA B2500V23_All_V241.1 | 8de5ae9218dabe | Staged round trip |
| HMA B2500V23_All_V243.1 | 0bfa906c80c924 | Staged round trip |
| HMA B2500V23_All_V251.1 | cfee19e5053248 | Staged round trip |
| HMA B2500V23_All_V253.1 | 836e4fe03a85c5 | Staged round trip |
| HMA B2500V23_All_V255.1 | 9d859dc2d46a74 | Staged round trip |
| HMA B2500V23_All_V255.2 | 09a0d60fde6f2b | Staged round trip |
| HMA B2500V2_All_V119 | 029a1a17c1e0fc | Staged round trip |
| HMA B2500V2_All_V157 | 7dbbcaf84a20a4 | Staged round trip |
| HMA B2500V2_All_V160.1 | 133fd91cf57011 | Staged round trip |
| HMA V228-20250515160229 | 5b6d44fb85df5a | BLE package |
| HMA V228-20250523152959 | c654eb9fa0fe9f | BLE package |
| HMA V229-20250617093653 | 6cc1c3a9c43908 | BLE package |
| HMA V230-20250805102235 | 73d8f642a08dfe | BLE round trip |
| HMA V232-20250811142555 | c7e818e2b00085 | BLE round trip |
| HMB B2500_All_V121 | f6b2b69c0c20b9 | File rollback |
| HMB B2500_All_V123 | 53dae70b91380d | File rollback |
| HMB B2500_All_V124 | fde305fc337a9c | File rollback |
| HMB B2500_All_V128 | a4922da82137b6 | File rollback |
| HMB B2500_All_V131 | 44eb92f9fc6071 | Staged round trip |
| HMB B2500_All_V132 | 75a5930fa12f51 | Staged round trip |
| HMB B2500_All_V133 | b69e64bc14dc2d | Staged round trip |
| HMB B2500_All_V134 | 6ebfc113d2a85d | Staged round trip |
| HMB B2500_All_V135 | f119210d5c6995 | Staged round trip |
| HMB B2500_All_V136 | 947dd5bb8aa58e | Staged round trip |
| HMB B2500_All_V137 | 64f3f8a35ee498 | Staged round trip |
| HMB B2500_All_V138 | ca5ef8ea0fcb8a | Staged round trip |
| HMB B2500_All_V138.3 | 3e6e14d9aaff5e | Staged round trip |
| HMB B2500_All_V139 | d3dba5115f341f | Staged round trip |
| HMB B2500_All_V140 | 80488741f137e3 | Staged round trip |
| HMB B2500_All_V141.11 | c082414cc45d92 | Staged round trip |
| HMB B2500_All_V141.5 | 3aa64571d64b14 | Staged round trip |
| HMB B2500_All_V142.11 | 281fa1f86c352d | Staged round trip |
| HMB B2500_All_V142.255 | e2b2ef59140271 | Staged round trip |
| HMB B2500_All_V142.6 | 8e1ab93032e815 | Staged round trip |
| HMB B2500_All_V144.1 | 613fe4ec4757d6 | Staged round trip |
| HMJ V100-20241223165647 | 2daed8c459d442 | Staged round trip |
| HMJ V104-20250220175152 | eeb740834d1306 | BLE package |
| HMJ V106-20250324145203 | 8f6280a02d3787 | BLE package |
| HMJ V108-20250409115220 | 345c7050470f21 | BLE package |
| HMJ V108-20250423094637 | 87c70eecc540f0 | BLE package |
| HMJ V110-20250515160355 | 2ca14fc27f2c05 | BLE package |
| HMJ V110-20250523160631 | 7374c355262242 | BLE package |
| HMJ V112-20250606174922 | 97ce64fc8b44a6 | BLE package |
| HMJ V113-20250630145213 | d59ca981a70f34 | BLE package |
| HMJ V114-20250711181729 | 072e0de1021d78 | BLE package |
| HMJ V115-20250716114701 | 05cd2df5daff85 | BLE package |
| HMJ V116-20250805105053 | a7c8f9d9d66577 | BLE package |
| HMJ V118-20250828094716 | b304d3b1644da0 | BLE round trip |
| HMJ V226-20250415175951 | aa811b91cbc4fd | BLE package |
