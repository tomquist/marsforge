"""Full application boot checks for the cross-version communications recipe."""
from .build import digest
from .catalog import commands


def boot(image):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    from marsemu.profiles import detect

    profile = detect(image)
    device = B2500(image, pv=[300, 300],
                   control_kwargs=dict(network=Network(), uid=bytes(range(12))))
    try:
        connect_house(device, House({'A': 400}))
        at, subscribed = [], []

        def observe(line):
            if line.startswith(('AT+QBLEADVPARAM=', 'AT+QMTCFG="keepalive"')):
                at.append(line)

        device.control.on('at', observe)
        device.control.on('mqtt_subscribe', subscribed.append)
        device.run(60, until=lambda: bool(subscribed))
        if not subscribed:
            raise ValueError(f'{digest(image)}: no MQTT subscription in 60 simulated seconds')
        return dict(sha256=digest(image), model=profile.name, at=sorted(set(at)),
                    topic_root=subscribed[0].split('/')[0], subscribed=True)
    finally:
        device.close()


def compare(stock, candidate, entry, options):
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=2) as pool:
        before, after = pool.map(boot, (stock, candidate))
    for image, report in [(stock, before), (candidate, after)]:
        expected = [cmd[:-3].decode('ascii') for _, cmd in commands(image, entry['app'])]
        if sorted(expected) != report['at']:
            raise ValueError(f'expected {expected}, observed {report["at"]}')
    if before['topic_root'] != after['topic_root']:
        raise ValueError('unexpected change in subscription root')
    return {'stock': before, 'candidate': after, 'scope': 'communications boot'}, []
