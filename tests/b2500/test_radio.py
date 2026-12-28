"""Exercise both V230.7 energy-save dispatchers through the stock state store."""
import os
from pathlib import Path
import unittest

from devices.b2500 import build, radio
from devices.b2500.profile.targets import BASIC, LOCAL


class RadioRetry(unittest.TestCase):
    def test_scope(self):
        for target, options in [(LOCAL, {'mqtt_discovery': True}), (BASIC, {'local_json': True})]:
            self.assertFalse(list(radio.edits(b'', options, target)))

    @unittest.skipUnless(os.getenv('B2500_V230'), 'requires V230.7')
    def test_accounting(self):
        try:
            import unicorn as uc
            from unicorn import arm_const as arm
        except ImportError:
            self.skipTest('requires Unicorn')
        stock = Path(os.environ['B2500_V230']).read_bytes()
        folder = Path(__file__).parents[2] / 'recipes/b2500'
        for name in ('discovery', 'controls', 'adaptive'):
            image, _ = build.build(stock, build.read_json(folder / f'{name}.json'))
            for offset, old, new in radio.edits(stock, {'mqtt_discovery': True}, BASIC):
                self.assertEqual(stock[offset:offset+len(old)], old)
                self.assertEqual(image[offset:offset+len(new)], new)
        vm = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB | uc.UC_MODE_MCLASS)
        base = 0x08000000
        vm.mem_map(base, len(image))
        vm.mem_write(base, image)
        vm.mem_map(0x20007000, 0x1000)
        # Replace only the actual flash writer. Exercise the original
        # dispatch branches, retry code, continuation and state-byte store.
        save = base + radio.SAVE
        vm.mem_write(save, b'\x70\x47')
        calls = []
        vm.hook_add(uc.UC_HOOK_CODE, lambda *args: calls.append(args[1]), begin=save, end=save)

        def step(age, busy, now):
            calls.clear()
            stamp = (now - age) & 0xffff
            vm.mem_write(0x20007872, now.to_bytes(2, 'little'))
            vm.mem_write(0x20007c90, bytes([busy, 0]) + stamp.to_bytes(2, 'little'))
            vm.reg_write(arm.UC_ARM_REG_SP, 0x20008000)
            vm.emu_start(base + start + 1, base + stop, count=48)
            self.assertEqual(vm.reg_read(arm.UC_ARM_REG_PC), base + stop)
            self.assertEqual(vm.reg_read(arm.UC_ARM_REG_SP), 0x20008000)
            return vm.mem_read(address, 1)[0], len(calls)

        for start, stop, address, pending in [(0x1d8d6, 0x1dbd8, 0x20007bc6, 4),
                                               (0x1dbdc, 0x1dd70, 0x20007bd0, 3)]:
            for now in (100, 400, 30000):
                for busy in (0, 1, 2):
                    for age in (0, 398, 399, 400, 500, 501, 65535):
                        vm.mem_write(address, bytes([pending]))
                        if busy == 1 and age != now and 399 <= age <= 500:
                            self.assertEqual(step(age, busy, now), (pending, 0))
                            # Even if the radio clears its busy flag first, the
                            # pending save prevents a new discovery burst.
                            vm.mem_write(0x20007c90, b'\0')
                            layout = BASIC.binding.telemetry
                            vm.emu_start(base + layout.guard_slot + 1, base + layout.mqtt_task, count=48)
                            self.assertEqual(vm.reg_read(arm.UC_ARM_REG_PC), base + layout.mqtt_task)
                            # With the same start timestamp, a later pass saves once.
                            self.assertEqual(step(501, busy, now + 501 - age), (0, 1))
                        else:
                            self.assertEqual(step(age, busy, now), (0, 1))
