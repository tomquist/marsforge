"""Isolated Thumb dispatch check, complementary to the full Marsemu tests."""
from itertools import product
import os
from pathlib import Path
import unittest

from devices.b2500 import post_space, relay
from devices.b2500.profile.targets import BASIC, LOCAL

FLASH = 0x08000000
RAM = 0x20000000


def dispatcher(image, task, end, state, slots):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.mem_map(FLASH, 0x40000)
    cpu.mem_write(FLASH, image)
    cpu.mem_map(RAM, 0x24000)
    trace = []
    result = 0

    def hook(cpu, pc, size, user):
        trace.append(pc)
        if not FLASH + task <= pc < FLASH + end:
            # Simulate each external call returning a controlled value.
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))
            cpu.reg_write(UC_ARM_REG_R0, result)
        elif any(FLASH + start <= pc < FLASH + start + n for start,n in slots):
            raise AssertionError(f'ran reclaimed bytes at {pc:#x}')

    cpu.hook_add(UC_HOOK_CODE, hook)

    def run(index, value, seed):
        nonlocal result
        result = value
        trace.clear()
        cpu.mem_write(RAM, bytes([seed])*0x24000)
        cpu.mem_write(state, bytes([index]))
        cpu.reg_write(UC_ARM_REG_SP, RAM + 0x20000)
        cpu.reg_write(UC_ARM_REG_LR, FLASH + 0x40001)
        cpu.emu_start((FLASH + task) | 1, FLASH + 0x40000, count=300)
        if cpu.reg_read(UC_ARM_REG_PC) != FLASH + 0x40000:
            raise AssertionError('dispatcher did not return')
        return tuple(trace), cpu.mem_read(state, 1)[0]

    return run


class Dispatch(unittest.TestCase):
    @unittest.skipUnless(all(os.getenv(key) for key in
                             ('B2500_V230', 'B2500_STOCK', 'B2500_INTEGRATED_230', 'B2500_INTEGRATED_232')),
                         'opt-in stock and compact images required')
    def test_dispatch(self):
        for env, target in [('B2500_V230', BASIC), ('B2500_STOCK', LOCAL)]:
            stock = bytearray(Path(os.environ[env]).read_bytes())
            slots, _ = post_space.layout(stock, target)
            _, task, literals, _, end, _ = post_space._LAYOUTS[target.sha256]
            state = int.from_bytes(stock[literals+4:literals+8], 'little')
            # The prior local profile already disabled vendor POST.
            call = relay.HOOKS[target.sha256].post_call
            stock[call:call+4] = bytes.fromhex('00bf00bf')
            reference = dispatcher(bytes(stock), task, end, state, slots)
            image = Path(os.environ['B2500_INTEGRATED_'+('230' if target is BASIC else '232')]).read_bytes()
            candidate = dispatcher(image, task, end, state, slots)
            for index, value, seed in product(range(256), (0,1,2,7), (0,1,2)):
                # Remapping the branch leaves its input state byte alone
                # until the retry timer permits the stock reset to zero.
                retired = 3 <= index <= 10
                trace, state_after = reference(11 if retired else index, value, seed)
                if retired:
                    self.assertEqual(state_after, 0 if value else 11)
                    state_after = 0 if value else index
                self.assertEqual(candidate(index, value, seed), (trace, state_after),
                                 (env, index, value, seed))
