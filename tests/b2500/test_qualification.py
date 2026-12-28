"""Integrity checks for the qualification records and error paths."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from devices.b2500 import cold, ota, qualification as q, resetcheck, sweep

DATA=Path(__file__).parents[2]/'verification/b2500'/'v4'


class Boundaries(unittest.TestCase):
    def test_partition(self):
        key='a'*64
        self.assertEqual(q.page_count({'cut_states':{key:[0,1]}},1),2)
        for group in ([0,0],[1],[0,2],[0,1,2],[]):
            with self.assertRaises(ValueError):
                q.page_count({'cut_states':{key:group}},1)

    def test_duplicate_identity(self):
        with self.assertRaises(ValueError):
            q.index([dict(stock='a')]*2,['a'])

    def test_two_edited_pages(self):
        original=bytes(ota.APP+ota.PAGE*3)
        patch=bytearray(original)
        patch[ota.APP+5]=1
        patch[-1]=1
        initial=bytearray(original.ljust(262144,b'\xff'))
        initial[ota.RECORD+16:ota.RECORD+20]=bytes([2,0,0,0])
        cases=cold.states(original,bytes(patch),bytes(initial))
        self.assertEqual(len(cases),4)
        for direction in ('install','restore'):
            self.assertEqual(sorted(n for _,case in cases.values() for n in case.get(direction,[])),list(range(4)))
        initial[ota.RECORD+16]=0
        with self.assertRaises(ValueError):
            cold.states(original,bytes(patch),bytes(initial))

    def test_only_exact_header_normalized(self):
        header=bytes.fromhex('00100000123456784433221188776655')
        image=bytes(8192)+header
        ram=bytes(24)+header
        signature,flag=resetcheck.memory_signature(ram,image,10240)
        self.assertTrue(flag)
        self.assertFalse(resetcheck.memory_signature(ram,image,30720)[1])
        self.assertFalse(resetcheck.memory_signature(ram[:-1]+b'x',image,10240)[1])
        self.assertNotEqual(signature,resetcheck.memory_signature(ram+b'x',image,10240)[0])

    def test_empty_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'test.jsonl'
            sweep.collect(Path(tmp),out)
            self.assertEqual(out.read_text(),'')

    def test_wrong_transfer_identity(self):
        with self.assertRaises(ValueError):
            cold.crosscheck({'stock':'a','patched':'b'}, {'stock':'a','patched':'c'})


class Reports(unittest.TestCase):
    def test_archive(self):
        archive=Path(os.environ['B2500_ARCHIVE']) if os.getenv('B2500_ARCHIVE') else None
        result=q.audit(DATA,archive)
        self.assertEqual(result['hardware'],'unverified')
        self.assertEqual(len(result['rows']),99)
        self.assertEqual([result['totals'][s] for s in ('BLE','Staged','File only','Excluded')],[25,67,4,3])

    def test_reject_incomplete_transfer(self):
        record=json.loads((DATA/'ble.jsonl').read_text().splitlines()[0])
        cold_report=next(r for r in map(json.loads,(DATA/'cold.jsonl').read_text().splitlines()) if r['stock']==record['stock'])
        entry=q.CATALOG[record['stock']]
        for key in ('reset','blocks_acknowledged','pending_cleared','final_ack'):
            altered=copy.deepcopy(record)
            altered['restore'][key]=0
            with self.assertRaises(ValueError):
                q.validate(altered,entry,cold_report)
        next(iter(cold_report['cold'].values()))['handshake']=False
        with self.assertRaises(ValueError):
            q.validate(record,entry,cold_report)
