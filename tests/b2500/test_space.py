import os
from pathlib import Path
import unittest
from devices.b2500 import build, space


class SpaceTests(unittest.TestCase):
    def test_accounting(self):
        self.assertEqual(space.gaps(32,16,[(1,5),(21,30)]),[(16,21),(30,32)])
        self.assertEqual(space.gaps(32,16,[(14,32)]),[])
        for bad in [[(24,33)],[(19,22),(21,23)],[(32,32)]]:
            with self.assertRaises(ValueError):
                space.gaps(32,16,bad)

    @unittest.skipUnless(os.getenv('B2500_STOCK'),'requires V232')
    def test_combined(self):
        stock=Path(os.environ['B2500_STOCK']).read_bytes()
        options=build.read_json(Path(__file__).parents[2]/'recipes/b2500/observatory.json')
        for host,remaining in [('mqtt.test',185),('a'*58+'.test',131)]:
            config=dict(options,mqtt_host=host)
            image,manifest=build.build(stock,config)
            r=space.measure(stock,image,manifest)
            self.assertEqual(r['growth'],0)
            self.assertEqual(r['original_ff_tail'],524)
            self.assertEqual(r['at_end'],51)
            self.assertEqual(r['unallocated_tail'],remaining)
            self.assertEqual(sum(g['size'] for g in r['gaps']),remaining)
            self.assertEqual(r['largest_gap'],96 if host=='mqtt.test' else 51)
