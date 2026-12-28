"""Matrix integrity and sampled grid metrics using synthetic one-second traces."""
import json
from pathlib import Path
import tempfile
import unittest

from core.bundles import read_json
from tools.grid_report import metrics, report
from tools.paired import hardware

DATA = Path(__file__).resolve().parents[2] / 'verification/b2500/v5'


class GridReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.stock, self.local = [Path(temp.name) / n for n in ('stock', 'v5')]
        for path in (self.stock, self.local):
            path.mkdir()
            for i in [0, 6]:
                row = read_json(DATA / f'{path.name}-meter.json')
                row.update(**hardware(i), seed=5+i, ct_status=[4] * 90,
                           grid_w=[s['grid_w'] for s in row['samples'] for _ in range(5)])
                (path / f'{i}.json').write_text(json.dumps(row))

    def test_windows(self):
        row = dict(grid_w=[-360] * 35 + [0] * 40 + [46] * 10 + [15] * 5,
                   ct_status=[4] * 40 + [8] * 38 + [4] * 12, samples=[dict(polls=45)])
        result = metrics(row, 30)
        self.assertEqual(result['total']['export_wh'], 3.5)
        self.assertEqual(result['windows']['before_pairing']['export_samples'], 35)
        self.assertEqual(result['windows']['setup']['export_wh'], 0)
        self.assertEqual(result['settled_after_step_s'], 11)
        self.assertEqual(result['final_10s_mae_w'], 15.5)
        self.assertEqual(result['ct_changes'], [[1, 4], [41, 8], [79, 4]])
        row['grid_w'][-5] = 14
        self.assertIsNone(metrics(row, 30)['settled_after_step_s'])

    def test_matrix(self):
        result = report(self.stock, self.local, [0, 6])
        self.assertEqual(result['identities'], 2)
        self.assertEqual(result['devices'], 1)
        self.assertEqual(result['pairs'][0]['poll_delta'], -1)
        self.assertEqual(result['summary']['candidate']['unsettled'], 0)
        for indices in ([], [0], [0, 6, 6], [0, 1, 6]):
            with self.assertRaises(ValueError):
                report(self.stock, self.local, indices)

    def test_invalid_evidence(self):
        path = self.local / '6.json'
        row = read_json(path)
        for key, value in [('fault', 'stop'), ('strict', False), ('resets', 1), ('balance_writes', [1]),
                           ('image', '1'*64), ('revision', '1'*40), ('uid', '0'*24), ('radio', {}),
                           ('subscriptions', ['marsforge/HMA-1/App/' + 'a'*32 + '/ctrl']),
                           ('seed', 6), ('scenario', 'retry'), ('readback', []),
                           ('readback', [*row['readback'], [89, '0', '3']]),
                           ('samples', row['samples'][:-1]), ('ct_status', [4]*89),
                           ('grid_w', [0]*90), ('grid_w', [float('nan'), *row['grid_w'][1:]]),
                           ('configs', {}), ('violations', [])]:
            with self.subTest(key=key):
                path.write_text(json.dumps(dict(row, **{key: value})))
                with self.assertRaises(ValueError):
                    report(self.stock, self.local, [0, 6])
