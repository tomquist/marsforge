# Previous Marsemu compatibility check · v3.1

Tested [upstream main at c6917e9](https://github.com/tomquist/marsemu/commit/c6917e9c7df6e7b0d642bda9de7eaca9751c7291)
in a clean separate checkout. The previous workshop run used 5f222f3.
Both revisions report version 0.1.0, so use the commit to reproduce this run.

## Results

* The [catalog sweep](../../verification/b2500/matrix.jsonl) reproduced all 99 fingerprints.
  It includes 96 application reset and radio command checks plus three
  migration resets. These are short checks. The [combined V232 trial](../../verification/b2500/combined.json)
  separately booted stock and candidate and returned the same [MQTT capture](../../verification/b2500/combined.txt).
* All 67 [staged install and restore pairs](../../verification/b2500/staged.jsonl) matched
  the earlier run. The older loader rewrites its header page. The restored
  application matches stock. Staged tests start after a simulated download.
* [BLE recovery](ota.md) uses the stock radio model with the MCU already in
  update mode. The V222.1, V230, V232 and HMJ-2 V118 runs cover the three
  known loaders. Cuts occur after one changed page has been written.
  Recovery requires a separate complete stock transfer.
* [Automatic balancing](balance.md) showed why the host mask alone is
  insufficient. With cell 4 elevated, the model bled about 5.57 mA from
  that cell while the reported host mask stayed zero. The new diagnostic
  fields are model observations. No battery settings were written.
* The [separate v3.1 radio experiment](../../verification/b2500/latest/radio.json) booted the compiled replacement with
  the combined V232 MCU, saw a virtual IP lease and checked the authenticated
  dashboard page. This build has no BLE server. Do not combine the
  conclusions of the BLE and replacement radio tests into a claim of
  working recovery with this replacement installed.
* The V230.7 MQTT test toggled both routing preferences and restored them.
  The full-pack experiment is separate from the loopback test.

## Differences and test counts

Of [13 compared reports](../../verification/b2500/latest/reproduction.json), 12 matched
byte for byte, including all four BLE round trips and all four interrupted
recoveries. The [full-pack trace](../../verification/b2500/latest/fullpack.jsonl) changed
only in intermediate solar input measurements by 1–4 W per channel.
Simulated AC output remained 763.8 W eight seconds after disabling surplus
feed-in. A confirmed setting is not an export limit or emergency stop.

All 62 workshop tests passed with optional integrations enabled. Two new
record checks passed separately. The upstream B2500, B2500 bus, plant
and SH367309 suites passed 133 tests in the sandbox. The remaining HTTP
test passed separately with loopback socket permission. These counts do
not represent all Marsemu device families.

## Reproduce

Use the workshop root, a Python environment with the pinned Marsemu
checkout installed, and a private copy of the stock archive. The matrix
and OTA tests require no network access. The two broker tests require
loopback access, amqtt and paho-mqtt 2.x. Use fresh output directories.

```sh
python -m b2500.matrix "$B2500_ARCHIVE" > matrix.jsonl
python -m b2500.matrix "$B2500_ARCHIVE" --staged > staged.jsonl
python -m b2500 trial "$B2500_STOCK" recipes/b2500/observatory.json observatory
python -m b2500.balance observatory/active.bin --soc 95 --lift 5 --seconds 30
python -m b2500 build "$B2500_STOCK" recipes/b2500/extended.json extended
python -m b2500.fullpack extended/patched.bin
python -m b2500.ota extended
python -m b2500.ota extended --direction interrupted
```

For V230 use the lab recipe. For V222.1 and HMJ-2 V118 use the portable
recipe. Repeat both OTA commands with each bundle.
No hardware, vendor OTA initiator, authenticated live API session, or
physical power routing was tested.
