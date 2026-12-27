# V232 clock privacy and HTTP timeouts

These two recipe keys are independent. Example for an offline lab

```json
{
  "http_domain": "lab.test",
  "private_clock": true,
  "http_timeout_s": 15
}
```

With `private_clock`, the MCU requests
`http://eu.lab.test/app/neng/getDateInfoeu.php?clock=1` in the EU region.
The original query sent its unique ID, module version, product type and three
firmware versions in clear text. The patch keeps both region fields and
removes all six identifiers and version parameters from that request. It
does not change other requests, conceal network addresses or add encryption.
Use a trusted local network and a clock responder that accepts this query.
An incompatible responder may cause repeated requests and delay meter polling.
The vendor's response to the reduced query is untested.

`http_timeout_s` sets the FC41D GET and READ timeout parameters in the cloud
routine to an integer from 10 through 59 seconds. Stock uses 60 seconds.
The other GET/READ pair and the POST timeouts remain unchanged. A smaller
value may help release the module sooner during a stalled HTTP exchange
but can also interrupt a slow response. The MCU has its own timers.
Marsemu simulates HTTP responses without enforcing the FC41D timeout
parameters, so the test observes the requested values only.

## Offline recovery test

With Marsemu installed, run the opt-in test from the project directory

```sh
B2500_STOCK=lab/stock.bin B2500_MARSEMU=1 python -m unittest tests.b2500.test_reliability
```

The test builds the recipe above, checks the exact FC41D date URL and
timeout commands, then drops the simulated broker connection at 36 virtual
seconds. It injects a runtime query six seconds after each subscription
and checks that the MCU can publish both before and after the interruption.
The fault injection uses the private Marsemu method `_mqtt_drop` at the
revision in [verification.md](verification.md).

All five tests passed with the V232 image. The simulated FC41D received
`AT+QHTTPGET=15` and `AT+QHTTPREAD=15` for the reduced clock URL, and the MCU
reported charge again after the disconnect within the 68-second test window.
Stock also recovered under this fault. This checks for a regression in
reconnection behavior and does not establish a speedup.

## Local clock responder

```sh
python -m b2500.clock --region eu --zone Europe/Berlin
```

Choose the IANA time zone that matches your intended server clock. This
listens only on 127.0.0.1:8767. In a private lab, map the region-specific
hostname (for example eu.lab.test) to a local proxy on port 80. Forward
only GET /app/neng/getDateInfoeu.php?clock=1 to the listener. Restrict
access to the battery and turn off query logging on the proxy too.
The response uses the date format and four trailing fields expected by
the B2500. Other endpoints need separate handling. HTTP is unauthenticated,
so do not rely on this clock for safety-critical timing.
