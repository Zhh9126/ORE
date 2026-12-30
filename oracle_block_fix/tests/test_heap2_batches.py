import struct
import unittest
from pathlib import Path

from pgrec.redo import multi_insert_images
from pgrec.wal import WalReader, extract_rows
from pgrec.wal_integrity import validate_record
from test_kes_insert_images import insert
from test_kes_old_image import TABLES, NODE


class Batches(unittest.TestCase):
    def test_captured_heap2(self):
        # The historical filename is not proof of KES V9. Select by RMID.
        path = Path(__file__).resolve().parents[2]/"docs/kes_multi_insert_samples.txt"
        reader = WalReader("")
        total = full = 0
        with path.open() as stream:
            for line in stream:
                if not line.startswith("lsn="):
                    continue
                raw = bytes.fromhex(next(stream))
                if raw[17] != 9 or raw[16] & 0x70 != 0x50:
                    continue
                lsn = int(line.split()[0][4:])
                validate_record(raw, lsn)
                rec = reader._finish_record(raw, lsn)
                reader.records.append(rec)
                full += bool(rec.blocks[0].get("fpi"))
                batch = multi_insert_images(rec)
                self.assertEqual(len(batch), struct.unpack_from("<H", rec.main_data, 2)[0])
                total += len(batch)
        self.assertEqual((reader._summary()["multi_insert"], full, total), (588,5,2150))

    def test_kes_offsets(self):
        rows = extract_rows(insert(), TABLES[NODE].columns, kes=True)
        self.assertEqual([(r["slot"], r["values"]) for r in rows], [(2,[89]),(1,[88])])

    def test_bad_second_tuple_discards_whole_batch(self):
        rec = insert(init=True)
        block = rec.blocks[0]
        raw = block.pop("fpi")
        data = b"".join(struct.pack("<H",5)+raw[p:p+10] for p in (8018,8050))
        block.update(has_data=True,data=data)
        self.assertEqual(len(extract_rows(rec,TABLES[NODE].columns,kes=True)),2)
        for bad in (data[:-1],data+b"x",data[:18]+b"\xff"+data[19:]):
            block["data"] = bad
            self.assertEqual(extract_rows(rec,TABLES[NODE].columns,kes=True),[])

    def test_duplicate_block(self):
        rec = insert()
        rec.blocks *= 2
        self.assertFalse(multi_insert_images(rec, kes=True))
