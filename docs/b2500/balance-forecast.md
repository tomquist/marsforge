# Main pack balancing in the adaptive profile

The [V232.2 adaptive recipe](../../recipes/b2500/adaptive.json) adds four readings to
periodic cell reports. They help distinguish an idle host register from
an automatically balancing chip. The existing Charge first switch can
change when the pack reaches higher voltages. It does not start balancing.

| Discovery entity | JSON index on `mf/<id>/13` | Interpretation |
| --- | --- | --- |
| Balance host mode | 51 | `0` for automatic, `1` for host-selected cells |
| Balance threshold | 52 | Cached automatic threshold in mV, derived from `BALV × 20` |
| Estimated balance mask | 53 | Bit 0 for cell 1 through bit 13 for cell 14. `8` identifies cell 4. |
| Cell spread alert | 54 | `1` when the main pack spread reaches `balance_alert_mv`, otherwise `0` |

Set `balance_alert_mv` in the recipe to a whole number from 1 to 500 mV.
The sample uses 50 mV. With cells from 3300 to 3350 mV a 50 mV alert fires
even though no cell exceeds a 3500 mV automatic threshold. Changing this
alert has no effect on the chip configuration or power paths. Cell spread
can rise briefly under load. It cannot diagnose a damaged cell by itself.

## Where the values come from

The stock driver loads 26 bytes of EEPROM into `0x200089c0` via the call
at `0x0800a59a`. It also refreshes `BSTATUS2` at `0x2000ac3d` via the call
at `0x0800aa94`. The [native estimator](../../devices/b2500/native/balance_forecast.c)
uses these cached values and the exact 14 reported main cell readings.
It adds no I²C transactions to the [existing host mask read](balance.md).
The first 51 positions stay unchanged, including host mask at 49 and
`BSTATUS3` at 50. Direct `cd=13` requests retain the previous layout.

In automatic mode the estimate includes every reported cell strictly
above the cached threshold. In host mode it uses the low 14 bits of
the host mask. Any of the four cached temperature protection flags
clears the estimate. A missing host read, wrong cell count, EEPROM read
error flag, zero threshold or missing main cell drops the four extra
fields. Old frames remain decodable. Home Assistant templates default to
unknown on missing indices.

This is an estimate of eligible cells. Physical bleed current and the
instantaneous odd/even switching phase are unobserved. The chip can
compare fractional mV while the stock report rounds down to whole mV.
At a threshold edge, during temperature transitions or with stale cached
readings, the forecast can differ from the actual chip. There are no new
writes to the AFE, EEPROM, balancing mask or protection parameters.

## Checks

`python -m unittest tests.b2500.test_balance_forecast` runs the decoder and
recipe validation. With Unicorn installed it also executes the bundled
Thumb routine with controlled formatter inputs. Cases cover host and
automatic modes, high unused mask bits, all four temperature interlocks,
threshold equality, invalid samples and failed register reads.

Run `python -m tools.strict_comparison IMAGE uneven` with stock and the adaptive image
under the same Marsemu revision and seed. Compare the simulated chip mask
and accepted host writes with each reported estimate. The simulated pack
starts at 95% except cell 4 at 100%. These checks cannot establish physical
cell wiring or justify changing protection settings on a real battery.

### Temperature protection trial

Run `python -m devices.b2500.balance_forecast BUNDLE_DIRECTORY` against a checked
adaptive bundle. Both images run independently on the same initial pack and
strict-mode seed. The test substitutes 85 °C for the first thermistor at
20 simulated seconds and restores the normal sensor at 39 seconds. It
compares the sequence of model transitions sampled at one-second intervals.
Each transition records `[second, effective_mask, FET_bits, trips]`.
The charge and discharge over-temperature trips are `OTC` and `OTD`.
`reports[].fields` contains positions 49 through 54. Strict-mode notes
are retained even when they match stock. The test is isolated from live
devices, brokers and physical sensors.

In the adaptive trial on Marsemu `0e5ccfb` with seed 5, all four unheated
reports gave a threshold of 3500 mV and mask 8, matching the model even
though the host mask was zero. Spread ranged from 250 to 268 mV. With the
thermistor fault the estimate fell to zero in both reports during the trip
and returned to 8 in the next report after recovery. These outcomes apply
to this pack, seed and observation window. Displayed values can lag changes
in the chip between periodic reports.

[The paired thermal evidence](../../verification/b2500/v5/thermal.json)
shows identical sampled transitions for stock and candidate. Both FETs
opened and the mask dropped to zero at second 22. At second 41 both FETs
were back on and the mask was 8. Both runs had the same six strict clock
notes by type, address and count, with a 0.329 ms startup timing difference
on the ADC notes. Neither controller reset or wrote the balance registers.
