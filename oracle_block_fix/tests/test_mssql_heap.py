import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from mssql_heap import PAGE, decode, inspect_page, layout

FIELDS = layout("i32,nvarchar,var,raw:2,var")


def record(text="数据库"):
    body = text.encode("utf-16-le")
    end = 19 + len(body)
    return (struct.pack("<BBHi2sHBHHH", 48, 0, 10, -77, b"AB", 5, 16, 2, end, end)
            + body)


def fixture():
    page = bytearray(PAGE)
    page[:2] = bytes([1, 1])
    struct.pack_into("<IH", page, 32, 1, 3)
    struct.pack_into("<H", page, 22, 2)
    struct.pack_into("<HH", page, PAGE-4, 100, 150)
    for off in [100, 150]:
        row = record()
        page[off:off+len(row)] = row
    return page


class HeapTest(unittest.TestCase):
    def inspect(self, data):
        return inspect_page(bytes(data), 1, 3, FIELDS)

    def test_reverse_slots(self):
        rows = self.inspect(fixture())["rows"]
        self.assertEqual([r["offset"] for r in rows], [150, 100])
        self.assertEqual(rows[0]["values"], [-77, "数据库", "", "4142", None])
        self.assertEqual(rows[0]["raw"], record().hex())

    def test_fixed_null(self):
        data = struct.pack("<BBHqHB", 16, 0, 12, -8, 1, 1)
        self.assertEqual(decode(data, layout("i64")), ([None], 15))

    def test_bad_slot(self):
        data = fixture()
        struct.pack_into("<H", data, PAGE-2, 8191)
        report = self.inspect(data)
        self.assertEqual(report["rows"][0]["slot"], 1)
        self.assertEqual(report["rejected"][0]["slot"], 0)

    def test_duplicate(self):
        data = fixture()
        struct.pack_into("<H", data, PAGE-2, 100)
        self.assertFalse(self.inspect(data)["rows"])

    def test_neighbor(self):
        data = fixture()
        struct.pack_into("<HH", data, 115, 51, 51)
        report = self.inspect(data)
        self.assertEqual(len(report["rows"]), 1)
        self.assertEqual(report["rejected"][0]["error"], "bad_variable_range")

    def test_invalid_unicode(self):
        data = bytearray(record("A"))
        data[-2:] = bytes([0, 216])
        self.assertEqual(decode(data, FIELDS)[0][1]["hex"], "00d8")

    def test_no_guess(self):
        for off, value in [(0, 0x3c), (1, 1), (12, 0), (16, 128)]:
            data = bytearray(record())
            data[off] = value
            with self.assertRaises(ValueError):
                decode(data, FIELDS)

    def test_identity(self):
        for off in (0, 1, 3, 32, 36):
            page = fixture()
            page[off] ^= 1
            with self.assertRaises(ValueError):
                self.inspect(page)

    def test_short(self):
        for n in range(len(record())):
            with self.assertRaises(ValueError):
                decode(record()[:n], FIELDS)

    def test_corruption_stays_local(self):
        import random
        rng = random.Random(712)
        for _ in range(500):
            data = fixture()
            data[rng.randrange(100, 125)] ^= rng.randrange(1, 256)
            report = self.inspect(data)
            self.assertEqual(report["rows"][0]["raw"], record().hex())
            for row in report["rows"]:
                if row["offset"] == 100:
                    self.assertLessEqual(row["length"], 50)

    def test_partial_columns(self):
        data = fixture()
        struct.pack_into("<H",data,117,51)
        report = self.inspect(data)
        self.assertEqual(report["rejected"][0]["partial_columns"],
                         {"1":-77,"2":"数据库","4":"4142"})
        self.assertEqual(len(report["rows"]),1)
        data[100] = 255
        self.assertNotIn("partial_columns",self.inspect(data)["rejected"][0])

    def test_verified_repair_cli(self):
        import hashlib
        good = fixture()
        digest = hashlib.sha256(good).hexdigest()
        layouts = ("byte_lanes", "word_swap", "stripe_merge", "reverse_sectors", "zero_sector", "torn_join")
        for mode in (*layouts, "unaligned", "rotate", "swap", "runs", "bit_vote", "missing", "sectors", "vote", "slices", "carve", "gap", "wrong", "identity"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, mirror, extra, manifest = [root/n for n in ("a","b","c","hashes")]
                manifest.write_text(json.dumps(dict(file_id=3,pages={"1":digest})))
                export = root/"verified"
                args = ["--hashes",str(manifest),"--export-pages",str(export)]
                if mode in layouts:
                    original = bytearray(good)
                    for i in range(1,15):
                        if i != 8:
                            original[i*512] = i
                    manifest.write_text(json.dumps(dict(file_id=3,pages={
                        "1":hashlib.sha256(original).hexdigest()})))
                    sectors = [original[i:i+512] for i in range(0,PAGE,512)]
                    words = bytearray(original)
                    words[::2], words[1::2] = original[1::2], original[::2]
                    damaged = {
                        "byte_lanes": original[::2]+original[1::2],
                        "word_swap": words,
                        "stripe_merge": b"".join(sectors[::2]+sectors[1::2]),
                        "reverse_sectors": b"".join(reversed(sectors)),
                        "zero_sector": original[:4096]+bytes([255])*512+original[4608:],
                        "torn_join": original[:115]+bytes([255])*21+original[136:],
                    }[mode]
                    src.write_bytes(bytes(PAGE)+damaged)
                    if mode == "torn_join":
                        mirror.write_bytes(bytes(PAGE)+original[:100]+bytes([254])*15+original[115:])
                        args += ["--mirror",str(mirror)]
                elif mode == "identity":
                    bad = bytearray(good)
                    struct.pack_into("<H",bad,36,4)
                    src.write_bytes(bytes(PAGE)+bad)
                    manifest.write_text(json.dumps(dict(file_id=3,pages={
                        "1":hashlib.sha256(bad).hexdigest()})))
                elif mode == "missing":
                    mirror.write_bytes(bytes(PAGE)+good)
                    args += ["--mirror",str(extra),"--mirror",str(mirror)]
                elif mode == "unaligned":
                    src.write_bytes(bytes(PAGE*2))
                    extra.write_bytes(bytes(65535)+good)
                    args += ["--carve",str(extra)]
                elif mode == "rotate":
                    src.write_bytes(bytes(PAGE)+good[512:]+good[:512])
                elif mode == "swap":
                    src.write_bytes(bytes(PAGE)+good[-512:]+good[512:-512]+good[:512])
                elif mode == "carve":
                    src.write_bytes(bytes(PAGE*2))
                    extra.write_bytes(bytes(PAGE*3)+good)
                    args += ["--carve",str(extra)]
                elif mode in ("slices","gap"):
                    src.write_bytes(bytes(PAGE)+good[:123])
                    start = 124 if mode == "gap" else 123
                    extra.write_bytes(good[start:4097])
                    mirror.write_bytes(good[4097:])
                    args += ["--slice",str(PAGE+4097),str(mirror),
                             "--slice",str(PAGE+start),str(extra)]
                else:
                    positions = {"sectors":[119,8190], "vote":[119,120,121],
                                 "runs":[110,160], "bit_vote":[119]*3, "wrong":[119,119]}[mode]
                    for path,pos in zip((src,mirror,extra),positions):
                        page = bytearray(good)
                        page[pos] ^= (1 << (src,mirror,extra).index(path)) if mode == "bit_vote" else 1
                        path.write_bytes(bytes(PAGE)+page)
                        if path != src:
                            args += ["--mirror",str(path)]
                before = {p:p.read_bytes() for p in root.iterdir()}
                result = subprocess.run([sys.executable,"-m","mssql_heap",str(src),"1",
                    "--file-id","3","--layout","i32,nvarchar,var,raw:2,var","--strict",
                    "--summary",*args],cwd=Path(__file__).resolve().parents[1],capture_output=True)
                self.assertEqual(before,{p:p.read_bytes() for p in root.iterdir() if p.is_file()})
                self.assertEqual(result.returncode, int(mode in ("gap","wrong","identity")),result.stderr)
                page, stats = map(json.loads,result.stdout.splitlines())
                if mode in ("gap","wrong","identity"):
                    self.assertEqual(list(export.iterdir()), [])
                    self.assertNotIn("rows",page)
                    self.assertTrue(page["incomplete"])
                    continue
                expected = original if mode in layouts else good
                self.assertEqual(page["page_sha256"],hashlib.sha256(expected).hexdigest())
                dest = export/"3-1.page"
                self.assertEqual(dest.read_bytes(),expected)
                if mode in (*layouts, "runs", "bit_vote", "rotate", "swap", "unaligned"):
                    self.assertEqual(len(page["rows"]),2)
                    manifest.write_text(json.dumps(dict(file_id=3,pages={"1":"0"*64})))
                    rejected = root/"rejected"
                    cmd = list(result.args)
                    cmd[cmd.index(str(export))] = str(rejected)
                    bad = subprocess.run(cmd, cwd=Path(__file__).resolve().parents[1],
                                         capture_output=True)
                    self.assertEqual(bad.returncode,1)
                    self.assertNotIn("rows",json.loads(bad.stdout.splitlines()[0]))
                    self.assertEqual(list(rejected.iterdir()),[])
                if mode == "sectors":
                    dest.write_bytes(b"existing")
                    again = subprocess.run(result.args,cwd=Path(__file__).resolve().parents[1],
                                           capture_output=True)
                    self.assertNotEqual(again.returncode,0)
                    self.assertEqual(dest.read_bytes(), b"existing")
                self.assertEqual(page["rows"][0]["values"][1],"数据库")
                self.assertEqual(stats["summary"]["fallback"],1)
                if mode == "unaligned":
                    self.assertEqual(page["repair"]["source_offset"],65535)
                elif mode == "missing":
                    self.assertEqual(page["selected_copy"],2)
                else:
                    self.assertEqual(page["repair"]["method"],mode)

    def test_batch(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            src, copy, mf, prior = [Path(tmp)/n for n in ("src","mirror","hash","retry")]
            good = fixture()
            torn = fixture()
            torn[119:121] = bytes([0,216])
            image = bytes(PAGE)+torn
            src.write_bytes(image)
            copy.write_bytes(bytes(PAGE)+good)
            mf.write_text(json.dumps(dict(file_id=3,pages={"1":hashlib.sha256(good).hexdigest()})))
            def scan(*args):
                return subprocess.run([sys.executable,"-m","mssql_heap",str(src),*args,
                    "--file-id","3","--layout","i32,nvarchar,var,raw:2,var","--summary"],
                    cwd=Path(__file__).resolve().parents[1],capture_output=True)
            run = scan("1:3","1","--strict")
            self.assertEqual(run.returncode,1,run.stderr)
            warn,error,summary = map(json.loads,run.stdout.splitlines())
            self.assertEqual(summary["summary"]["pages"],2)
            self.assertEqual(warn["warnings"][0]["column"],2)
            self.assertEqual(error["error"],"short_page")
            self.assertEqual(scan("1","--strict").returncode,1)
            self.assertEqual(scan("1").returncode,0)
            prior.write_bytes(run.stdout)
            run = scan("2","--retry",str(prior),"--mirror",str(copy),"--hashes",str(mf))
            error,recovered,summary = map(json.loads,run.stdout.splitlines())
            self.assertEqual(error["error"],"missing_or_invalid_digest")
            self.assertEqual(recovered["rows"][1]["values"][1],"数据库")
            self.assertEqual(summary["summary"]["fallback"],1)
            self.assertEqual(recovered["attempts"][0]["error"],"digest_mismatch")
            self.assertEqual(src.read_bytes(),image)
            self.assertEqual(copy.read_bytes(),bytes(PAGE)+good)
            self.assertNotEqual(scan("1","--mirror",str(copy)).returncode,0)
            prior.write_text(json.dumps(dict(warn,file_id=2)))
            self.assertNotEqual(scan("--retry",str(prior)).returncode,0)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"offline.ndf"
            original = bytes(PAGE) + fixture()
            path.write_bytes(original)
            run = subprocess.run([sys.executable, "-m", "mssql_heap", str(path), "2", "1",
                                  "--file-id", "3", "--layout", "i32,nvarchar,var,raw:2,var"],
                                 cwd=Path(__file__).resolve().parents[1], capture_output=True)
            self.assertEqual(run.returncode, 1)
            error, report = map(json.loads, run.stdout.splitlines())
            self.assertEqual(error["error"], "short_page")
            self.assertEqual(len(report["rows"]), 2)
            self.assertEqual(path.read_bytes(), original)

    def test_version_and_complex_bounds(self):
        row = bytearray(record())
        row[0] |= 64
        with self.assertRaisesRegex(ValueError,"short_version_tag"):
            decode(row+bytes(13), FIELDS)
        row[0] |= 12
        with self.assertRaisesRegex(ValueError,"unsupported_record"):
            decode(row+bytes(14), FIELDS)
        self.assertEqual(decode(row+bytes(14), FIELDS, ghosts=True)[1],len(row)+14)
        row = bytearray(record())
        struct.pack_into("<H",row,15,0xffff)
        with self.assertRaisesRegex(ValueError,"bad_variable_range"):
            decode(row,FIELDS,opaque_complex=True)
        with self.assertRaisesRegex(ValueError,"layout_mismatch"):
            decode(record(),layout("i64,nvarchar,var,raw:2,var,u8"),allow_short_layout=True)

    def test_record_modes_cli(self):
        def run(row, spec, *options):
            data = fixture()
            for off in (100,150):
                data[off:off+len(row)] = row
            with tempfile.TemporaryDirectory() as d:
                src = Path(d)/"copy.mdf"
                image = bytes(PAGE)+data
                src.write_bytes(image)
                proc = subprocess.run([sys.executable,"-m","mssql_heap",str(src),"1",
                    "--file-id","3","--layout",spec,"--summary",*options],
                    cwd=Path(__file__).resolve().parents[1],capture_output=True)
                self.assertEqual(src.read_bytes(),image)
                self.assertTrue(proc.stdout,proc.stderr)
                report, stats = map(json.loads,proc.stdout.splitlines())
                return proc.returncode, report, stats["summary"]

        spec = "i32,nvarchar,var,raw:2,var"
        for mode in ("bits","ghost","version","complex","short","codepage"):
            with self.subTest(mode=mode):
                row = bytearray(record())
                if mode == "bits":
                    packed = struct.pack("<BBHBBBHH",16,0,7,5,1,42,10,2)
                    rc,r,_ = run(packed, "bit,"*9+"u8")
                    self.assertEqual(rc,0)
                    self.assertEqual(r["rows"][0]["values"],
                        [True,None,True,False,False,False,False,False,True,42])
                elif mode == "ghost":
                    row[0] |= 12
                    self.assertEqual(run(row,spec)[0],1)
                    rc,r,s = run(row,spec,"--ghosts")
                    self.assertEqual(s["ghosts"],2)
                    self.assertTrue(r["rows"][0]["ghost"])
                    self.assertEqual(r["rows"][0]["values"][1],"数据库")
                elif mode == "version":
                    row[0] |= 64
                    row.extend(bytes(range(14)))
                    rc,r,_ = run(row,spec)
                    self.assertEqual(rc,0)
                    self.assertEqual(r["rows"][0]["version_tag"],bytes(range(14)).hex())
                    self.assertEqual(r["rows"][0]["raw"],row.hex())
                elif mode == "complex":
                    row[16] |= 128
                    rc,r,_ = run(row,spec,"--opaque-complex","--strict")
                    self.assertEqual(rc,1)
                    values = r["rows"][0]["values"]
                    self.assertEqual(values[1]["hex"],row[19:].hex())
                    self.assertEqual(values[2],"")
                    self.assertTrue(r["incomplete"])
                elif mode == "short":
                    rc,r,_ = run(row,spec+",nvarchar","--allow-short-layout")
                    self.assertEqual(r["rows"][0]["values"][1],"数据库")
                    self.assertEqual(r["rows"][0]["values"][5]["warning"],"not_stored")
                else:
                    payload = "Привет".encode("cp1251")
                    row[19:] = payload
                    rc,r,_ = run(row,spec.replace("nvarchar","varchar:cp1251"))
                    self.assertEqual(r["rows"][0]["values"][1],"Привет")

    def test_legacy_heap_cli(self):
        from datetime import date
        day = (date(2024,2,29).toordinal()-1).to_bytes(3,"little")
        ticks = (86399*10**7+1234567).to_bytes(5,"little")
        for kind, raw, expected, variable in [
            ("datetime", struct.pack("<iI",-1,2), "1899-12-31T00:00:00.007", False),
            ("smalldatetime", struct.pack("<HH",1,1439), "1900-01-02T23:59:00", False),
            ("datetimeoffset:7", ticks+day+struct.pack("<h",330),
             "2024-03-01T05:29:59.1234567+05:30", False),
            ("datetimeoffset:0", bytes(3)+day+struct.pack("<h",-30),
             "2024-02-28T23:30:00-00:30", False),
            ("smallmoney",struct.pack("<i",-2147483648),"-214748.3648",False),
            ("char:5:cp936","数据 ".encode("gbk"),"数据 ",False),
            ("varchar:cp1252",b"\x80","€",True),
            ("varchar:cp936","恢复".encode("gbk"),"恢复",True),
            ("datetime",struct.pack("<iI",0,25920000),None,False),
            ("smalldatetime",struct.pack("<HH",0,1440),None,False),
            ("datetimeoffset:0",bytes(6)+struct.pack("<h",-1),None,False),
            ("varchar:cp936",b"\x81",None,True),
        ]:
            with self.subTest(kind=kind, raw=raw), tempfile.TemporaryDirectory() as tmp:
                fixed = (b"" if variable else raw)+b"\x2a"
                row = struct.pack("<BBH",48 if variable else 16,0,4+len(fixed))+fixed
                row += struct.pack("<HB",2,0)
                if variable:
                    row += struct.pack("<HH",1,len(row)+4+len(raw))+raw
                data = fixture()
                for off in (100,150):
                    data[off:off+len(row)] = row
                image = bytes(PAGE)+data
                src = Path(tmp)/"copy.mdf"
                src.write_bytes(image)
                run = subprocess.run([sys.executable,"-m","mssql_heap",str(src),"1",
                    "--file-id","3","--layout",kind+",u8","--strict","--summary"],
                    cwd=Path(__file__).resolve().parents[1],capture_output=True)
                self.assertEqual(src.read_bytes(),image)
                self.assertEqual(run.returncode,int(expected is None),run.stderr)
                report, totals = map(json.loads,run.stdout.splitlines())
                self.assertEqual(totals["summary"]["rows"],2)
                for item in report["rows"]:
                    value, tail = item["values"]
                    self.assertEqual(tail,42)
                    if expected is None:
                        self.assertEqual(value["hex"],raw.hex())
                        self.assertTrue(report["incomplete"])
                    else:
                        self.assertEqual(value,expected)

    def test_typed_cli(self):
        import datetime
        fields = "date,datetime2:7,time:3,decimal:38:7,uuid,nchar:3,u8,i16,real,float64,utf8"
        day = (datetime.date(2024,2,29).toordinal()-1).to_bytes(3,"little")
        ticks = (86399*10**7+1234567).to_bytes(5,"little")
        amount = 10**37+12345
        fixed = (day+ticks+day+(1234).to_bytes(4,"little")+bytes([0])+amount.to_bytes(16,"little")
                 +bytes.fromhex("33221100554477668899aabbccddeeff")
                 +"金仓 ".encode("utf-16-le")+struct.pack("<Bhfd",255,-32768,1.25,-2.5))
        text = "恢复".encode()
        record = (struct.pack("<BBH",48,0,len(fixed)+4)+fixed+
                  struct.pack("<HHHH",11,0,1,len(fixed)+12+len(text))+text)
        data = fixture()
        struct.pack_into("<HH",data,PAGE-4,300,100)
        for off in (100,300):
            data[off:off+len(record)] = record
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"copy.mdf"
            def run():
                image = bytes(PAGE)+data
                src.write_bytes(image)
                result = subprocess.run([sys.executable,"-m","mssql_heap",str(src),"1",
                    "--file-id","3","--layout",fields,"--strict","--summary"],
                    cwd=Path(__file__).resolve().parents[1],capture_output=True)
                self.assertEqual(src.read_bytes(),image)
                report, totals = map(json.loads,result.stdout.splitlines())
                self.assertEqual(totals["summary"]["rows"],2)
                return result.returncode,report
            rc,report = run()
            self.assertEqual(rc,0)
            expected = ["2024-02-29","2024-02-29T23:59:59.1234567","00:00:01.234",
                        "-1000000000000000000000000000000.0012345",
                        "00112233-4455-6677-8899-aabbccddeeff","金仓 ",255,-32768,1.25,-2.5,"恢复"]
            self.assertEqual(report["rows"][0]["values"],expected)
            data[104:107] = bytes([255])*3
            data[119] = 8
            data[100+len(record)-1] = 255
            rc,report = run()
            self.assertEqual(rc,1)
            self.assertEqual([w["column"] for w in report["warnings"]],[1,4,11])
            self.assertEqual(report["rows"][1]["values"],expected)
            self.assertEqual(report["rows"][0]["values"][4:10],expected[4:10])

    def test_variable_suffix(self):
        data = fixture()
        row = struct.pack("<BBHHBHHHH",48,0,4,3,0,3,65535,17,19)+b"abCD"
        data[100:100+len(row)] = row
        report = inspect_page(data,1,3,layout("var,var,utf8"))
        self.assertEqual(report["rejected"][-1]["partial_columns"],{"3":"CD"})

    def test_typed_bounds(self):
        for spec in ("decimal:39:1","decimal:1:2","time:8","datetime2:9","nchar:4001"):
            with self.assertRaises(ValueError):
                layout(spec)
        for precision,width in ((9,5),(10,9),(19,9),(20,13),(28,13),(29,17)):
            self.assertEqual(layout("decimal:%d:0"%precision)[0][1],width)
        for scale,width in enumerate((3,3,3,4,4,5,5,5)):
            self.assertEqual(layout("time:%d"%scale)[0][1],width)

    def test_spatial_heap_cli(self):
        def spatial(points, figures=(), shapes=(), flags=4, extra=b""):
            data = struct.pack("<iBB", 4326, 1, flags)
            if not flags & 24:
                data += struct.pack("<I", len(points))
            data += b"".join(struct.pack("<dd", *p) for p in points)+extra
            if not flags & 24:
                data += struct.pack("<I", len(figures))
                data += b"".join(struct.pack("<BI", *f) for f in figures)
                data += struct.pack("<I", len(shapes))
                data += b"".join(struct.pack("<iiB", *s) for s in shapes)
            return data

        a, b, c = [1,2], [3,4], [5,1]
        ring = [a,b,c,a]
        hole = [[2,2],[2.5,2.5],[3,2],[2,2]]
        other = [[x+10,y] for x,y in ring]
        multi = lambda t: [(-1,0,t+3),(0,0,t),(0,1,t)]
        for kind, raw, shape, coords in [
            ("geometry", spatial([a], flags=15, extra=struct.pack("<dd",3,4)),
             "Point", [1,2,3,4]),
            ("geography", spatial([[31,121]], flags=12), "Point", [121,31]),
            ("geometry", spatial([a,b], flags=20), "LineString", [a,b]),
            ("geometry", spatial([a,b,c], [(1,0)], [(-1,0,2)]), "LineString", [a,b,c]),
            ("geometry", spatial(ring+hole, [(2,0),(0,4)], [(-1,0,3)]), "Polygon", [ring,hole]),
            ("geometry", spatial([a,b], [(1,0),(1,1)], multi(1)), "MultiPoint", [a,b]),
            ("geometry", spatial([a,b,b,c], [(1,0),(1,2)], multi(2)), "MultiLineString", [[a,b],[b,c]]),
            ("geometry", spatial(ring+other, [(2,0),(2,4)], multi(3)), "MultiPolygon", [[ring],[other]]),
            ("geometry", spatial([a,b], [(1,0),(1,7)], multi(1)), None, None),
            ("geometry", spatial(ring[:-1], [(2,0)], [(-1,0,3)]), None, None),
            ("geography", spatial([[91,1]], flags=12), None, None),
            ("geometry", spatial([a], flags=12)[:-1], None, None),
        ]:
            with self.subTest(kind=kind, shape=shape), tempfile.TemporaryDirectory() as tmp:
                data = fixture()
                struct.pack_into("<H", data, 22, 1)
                row = struct.pack("<BBHBHBHHH",48,0,5,42,3,0,2,14+len(raw),16+len(raw))+raw+b"ok"
                data[150:150+len(row)] = row
                src = Path(tmp)/"copy.mdf"
                image = bytes(PAGE)+data
                src.write_bytes(image)
                run = subprocess.run([sys.executable,"-m","mssql_heap",str(src),"1",
                    "--file-id","3","--layout","u8,"+kind+",utf8","--strict"],
                    cwd=Path(__file__).resolve().parents[1], capture_output=True)
                self.assertEqual(run.returncode, int(shape is None), run.stderr)
                self.assertEqual(src.read_bytes(), image)
                head, value, tail = json.loads(run.stdout)["rows"][0]["values"]
                self.assertEqual((head,tail), (42,"ok"))
                if shape:
                    self.assertEqual((value["srid"],value["type"],value["coordinates"]),
                                     (4326,shape,coords))
                else:
                    self.assertEqual(value["hex"], raw.hex())

    def test_verified_row_boundaries_cli(self):
        import hashlib

        good = fixture()
        # Use ASCII UTF-16 units so a misbound can still decode as a
        # complete but incorrect row, without raising a codec error.
        row = record("ABC")
        for off in (100, 150):
            good[off:off+len(row)] = row
        scenarios = (
            ("page_kind", 0, b"\xff\xfe"),
            ("row_status", 100, b"\xff\xff"),
            ("variable_count", 113, b"\xff\xff"),
            ("variable_split", 115, struct.pack("<H", 21)),
            ("occupied_null_bitmap", 112, b"\x12"),
        )
        for method, offset, bad in scenarios:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, manifest = root/"copy.mdf", root/"hashes.json"
                damaged = bytearray(good)
                damaged[offset:offset+len(bad)] = bad
                if method == "variable_split":
                    unverified = self.inspect(damaged)
                    self.assertFalse(unverified["incomplete"])
                    self.assertEqual(unverified["rows"][1]["values"][1:3], ["A", "42004300"])
                image = bytes(PAGE)+damaged
                src.write_bytes(image)
                for verified in (True, False):
                    dest = root/str(verified)
                    digest = hashlib.sha256(good).hexdigest() if verified else "0"*64
                    manifest.write_text(json.dumps(dict(file_id=3, pages={"1":digest})))
                    run = subprocess.run([sys.executable, "-m", "mssql_heap", str(src), "1",
                        "--file-id", "3", "--layout", "i32,nvarchar,var,raw:2,var",
                        "--hashes", str(manifest), "--export-pages", str(dest), "--strict"],
                        cwd=Path(__file__).resolve().parents[1], capture_output=True)
                    self.assertEqual(src.read_bytes(), image)
                    self.assertEqual(run.returncode, int(not verified), (run.stderr, run.stdout))
                    report = json.loads(run.stdout)
                    if verified:
                        self.assertEqual(report["repair"]["method"], method)
                        self.assertEqual((dest/"3-1.page").read_bytes(), good)
                        self.assertEqual([r["values"] for r in report["rows"]],
                                         [[-77, "ABC", "", "4142", None]]*2)
                    else:
                        self.assertNotIn("rows", report)
                        self.assertEqual(list(dest.iterdir()), [])

    def test_verified_partial_and_displaced_page_cli(self):
        import hashlib
        original = fixture()
        # Distinguish all sector pairs as well as the populated record area.
        for sector in range(1, 16):
            original[512*sector:512*sector+4] = bytes([sector, sector+20, sector+40, sector+60])
        original[-32:-4] = bytes(28)
        for mode in ("dword_swap", "four_byte_lanes", "adjacent_sectors",
                     "zero_fill", "slice_seam"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, fragment, manifest = (root/name for name in ("a.mdf", "fragment", "sha.json"))
                good = bytearray(original)
                flags = []
                if mode == "dword_swap":
                    damaged = b"".join(good[i:i+4][::-1] for i in range(0, PAGE, 4))
                elif mode == "four_byte_lanes":
                    damaged = b"".join(good[i::4] for i in range(4))
                elif mode == "adjacent_sectors":
                    damaged = b"".join(good[i*512:(i+1)*512] for i in
                                       (index^1 for index in range(16)))
                elif mode == "zero_fill":
                    # A sparse acquisition omitted bytes between the data rows and tail.
                    damaged = good[:300]
                    fragment.write_bytes(good[500:])
                    flags = ["--slice", str(PAGE+500), str(fragment)]
                else:
                    # Both fragments cover the middle range but each has a
                    # damaged piece at a different side of that overlap.
                    damaged = good[:181]
                    damaged[150:181] = bytes([255])*31
                    data = good[107:]
                    data[:20] = bytes([254])*20
                    fragment.write_bytes(data)
                    flags = ["--slice", str(PAGE+107), str(fragment)]
                src.write_bytes(bytes(PAGE)+damaged)
                before = {path: path.read_bytes() for path in (src, fragment) if path.exists()}
                for verified in (True, False):
                    expected = hashlib.sha256(good).hexdigest() if verified else "0"*64
                    manifest.write_text(json.dumps(dict(file_id=3,pages={"1":expected})))
                    export = root/str(verified)
                    cli = subprocess.run([sys.executable,"-m","mssql_heap",str(src),"1",
                        "--file-id","3","--layout","i32,nvarchar,var,raw:2,var","--strict",
                        "--hashes",str(manifest),"--export-pages",str(export),*flags],
                        cwd=Path(__file__).resolve().parents[1],capture_output=True)
                    self.assertEqual({p:p.read_bytes() for p in before}, before)
                    self.assertEqual(cli.returncode, int(not verified), cli.stdout)
                    report = json.loads(cli.stdout)
                    if verified:
                        self.assertEqual(report["repair"]["method"], mode)
                        self.assertEqual((export/"3-1.page").read_bytes(), good)
                        self.assertEqual([row["values"][1] for row in report["rows"]], ["数据库"]*2)
                    else:
                        self.assertNotIn("rows", report)
                        self.assertFalse(list(export.iterdir()))

    def test_structural_repair_cli(self):
        import hashlib
        good = fixture()
        for mode, losses in {
            "identity": [(32,6)],
            "slot_count": [(22,2)],
            "directory": [(PAGE-4,4)],
            "mispointed": [],
            "row_layout": [(102,2),(110,2),(152,2)],
            "null_bitmap": [(112,1)],
            "variable_end": [(115,2)],
        }.items():
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, manifest = root/"a.mdf", root/"hashes"
                damaged = bytearray(good)
                for start, length in losses:
                    damaged[start:start+length] = bytes(length)
                if mode == "mispointed":
                    struct.pack_into("<H",damaged,PAGE-2,107)
                image = bytes(PAGE)+damaged
                src.write_bytes(image)
                for valid in (True, False):
                    digest = hashlib.sha256(good).hexdigest() if valid else "0"*64
                    manifest.write_text(json.dumps(dict(file_id=3,pages={"1":digest})))
                    dest = root/str(valid)
                    result = subprocess.run([sys.executable,"-m","mssql_heap",str(src),"1",
                        "--file-id","3","--layout","i32,nvarchar,var,raw:2,var",
                        "--hashes",str(manifest),"--export-pages",str(dest),"--strict"],
                        cwd=Path(__file__).resolve().parents[1],capture_output=True)
                    self.assertEqual(src.read_bytes(),image)
                    self.assertEqual(result.returncode,int(not valid),result.stdout)
                    report = json.loads(result.stdout)
                    if not valid:
                        self.assertNotIn("rows",report)
                        self.assertFalse(list(dest.iterdir()))
                        continue
                    self.assertEqual(report["repair"]["method"],"directory" if mode=="mispointed" else mode)
                    self.assertEqual((dest/"3-1.page").read_bytes(),good)
                    self.assertEqual([r["offset"] for r in report["rows"]],[150,100])
                    self.assertEqual(report["rows"][1]["values"][1],"数据库")
                    self.assertIsNone(report["rows"][1]["values"][-1])

    def test_verified_capture_reconstruction_cli(self):
        import hashlib

        for mode in ("page_header_identity", "damaged_carve", "sparse_slices",
                     "multi_copy_runs", "sector_move"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, manifest = root/"primary.mdf", root/"hashes.json"
                good = fixture()
                damaged = good.copy()
                sources = []
                args = []
                if mode == "page_header_identity":
                    damaged[:2] = bytes(2)
                    damaged[32:38] = bytes(6)
                elif mode == "damaged_carve":
                    damaged[22:24] = bytes(2)
                    displaced = root/"cache.bin"
                    sources.append((displaced, b"X"*65535+damaged))
                    args += ["--carve", str(displaced)]
                    damaged = b""
                elif mode == "sparse_slices":
                    damaged[120] ^= 1
                    damaged = damaged[:512]
                    left, right = root/"overlap.bin", root/"tail.bin"
                    sources += [(left, good[96:512]), (right, good[-512:])]
                    args += ["--slice", str(PAGE+96), str(left),
                             "--slice", str(2*PAGE-512), str(right)]
                elif mode == "multi_copy_runs":
                    offsets = (106, 120, 132)
                    for offset in offsets[1:]:
                        damaged[offset] ^= 1
                    for index in (1, 2):
                        replica = good.copy()
                        for pos, offset in enumerate(offsets):
                            if pos != index:
                                replica[offset] ^= 1
                        path = root/f"mirror{index}.mdf"
                        sources.append((path, bytes(PAGE)+replica))
                        args += ["--mirror", str(path)]
                else:
                    for index in range(1, PAGE//512-1):
                        good[index*512] = index
                    sectors = [good[i:i+512] for i in range(0, PAGE, 512)]
                    sectors.insert(7, sectors.pop(2))
                    damaged = b"".join(sectors)

                sources.append((src, bytes(PAGE)+damaged))
                for path, data in sources:
                    path.write_bytes(data)
                for verified in (True, False):
                    digest = hashlib.sha256(good).hexdigest() if verified else "0"*64
                    manifest.write_text(json.dumps(dict(file_id=3, pages={"1": digest})))
                    dest = root/str(verified)
                    run = subprocess.run([sys.executable, "-m", "mssql_heap", str(src), "1",
                        "--file-id", "3", "--layout", "i32,nvarchar,var,raw:2,var",
                        "--hashes", str(manifest), "--export-pages", str(dest), "--strict", *args],
                        cwd=Path(__file__).resolve().parents[1], capture_output=True)
                    self.assertEqual(run.returncode, int(not verified), (run.stdout, run.stderr))
                    for path, data in sources:
                        self.assertEqual(path.read_bytes(), data)
                    report = json.loads(run.stdout)
                    if not verified:
                        self.assertFalse(list(dest.iterdir()))
                        self.assertNotIn("rows", report)
                        continue
                    self.assertEqual((dest/"3-1.page").read_bytes(), good)
                    self.assertEqual([r["values"][1] for r in report["rows"]], ["数据库"]*2)
                    method = "slot_count" if mode == "damaged_carve" else mode
                    self.assertEqual(report["repair"]["method"], method)
                    if mode == "damaged_carve":
                        self.assertTrue(any(a.get("source_offset") == 65535 and
                                            a["error"] == "digest_mismatch" for a in report["attempts"]))

    def test_heap_targeting_and_row_evidence_cli(self):
        import hashlib

        for case in ("free_data", "version_boundary", "slot", "money", "row_digest"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src = root/"copy.mdf"
                data = fixture()
                spec = "i32,nvarchar,var,raw:2,var"
                args = []
                if case == "free_data":
                    struct.pack_into("<H", data, 30, 175)
                    struct.pack_into("<H", data, PAGE-2, 500)
                    data[500:500+len(record())] = record("旧数据")
                elif case == "version_boundary":
                    end = 100+len(record())+13
                    data[100] |= 64
                    data[end:end+len(record())] = record()
                    struct.pack_into("<H", data, PAGE-2, end)
                elif case == "slot":
                    args += ["--slot", "1"]
                elif case == "money":
                    spec = "money"
                    for offset, value in ((100, -9223372036854775808), (150, 9223372036854775807)):
                        raw = struct.pack("<BBHqHB", 16, 0, 12, value, 1, 0)
                        data[offset:offset+len(raw)] = raw
                image = bytes(PAGE)+data
                src.write_bytes(image)
                command = [sys.executable, "-m", "mssql_heap", str(src), "1",
                           "--file-id", "3", "--layout", spec, *args]

                def run(*extra):
                    return subprocess.run([*command, *extra], capture_output=True,
                                          cwd=Path(__file__).resolve().parents[1])

                result = run()
                self.assertEqual(result.returncode, int(case in ("free_data", "version_boundary")),
                                 (result.stdout, result.stderr))
                report = json.loads(result.stdout)
                rows = report["rows"]
                if case == "free_data":
                    self.assertEqual([r["offset"] for r in rows], [100])
                    self.assertEqual(report["rejected"][0]["error"], "slot_outside_page_body")
                elif case == "version_boundary":
                    rejected, = report["rejected"]
                    self.assertEqual(rejected["error"], "short_version_tag")
                    self.assertNotIn("2", rejected["partial_columns"])
                    self.assertEqual(len(rows), 1)
                elif case == "slot":
                    self.assertEqual([r["slot"] for r in rows], [1])
                    missing = run("--slot", "3")
                    self.assertEqual(missing.returncode, 1)
                    self.assertEqual(json.loads(missing.stdout)["rejected"][0]["error"], "slot_missing")
                elif case == "money":
                    self.assertEqual([r["values"][0] for r in rows],
                                     ["922337203685477.5807", "-922337203685477.5808"])
                else:
                    expected = hashlib.sha256(record()).hexdigest()
                    self.assertEqual([r["row_sha256"] for r in rows], [expected]*2)
                self.assertEqual(src.read_bytes(), image)

    def test_heap_recovery_retries_and_capture_evidence_cli(self):
        import hashlib

        for mode in ("retry_slots", "complex_suffix", "partial_digest", "carve_identity", "rotate_with_mirror"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                source, donor, prior, manifest = [folder/n for n in ("src", "donor", "prior", "hash")]
                data = fixture()
                original = bytes(data)
                inputs = {}
                spec = "i32,nvarchar,var,raw:2,var"
                target = ["1"]
                if mode == "retry_slots":
                    prior.write_text(json.dumps({"page": 1, "file_id": 3, "layout": spec,
                                                "incomplete": True, "requested_slots": [1]}))
                    target = ["--retry", str(prior)]
                elif mode == "complex_suffix":
                    spec = "i32,var,var,var,var"
                    raw = struct.pack("<BBHiHB5H",48,0,8,-77,5,0,4,0,23,0x8000|24,25)
                    raw = raw[:21] + b"ABCD"
                    data[100:100+len(raw)] = raw
                    target += ["--slot", "1", "--opaque-complex"]
                elif mode == "partial_digest":
                    struct.pack_into("<H", data, 115, 0x7fff)
                    target += ["--slot", "1"]
                elif mode == "carve_identity":
                    struct.pack_into("<H", data, 36, 9)
                    inputs[donor] = b"wrap" + data
                    data = bytearray(PAGE)
                    target += ["--carve", str(donor), "--hashes", str(manifest)]
                else:
                    raw = bytearray(original)
                    for sector in range(1, 16):
                        raw[sector*512+100] = sector
                    original = bytes(raw)
                    data = raw[1536:] + raw[:1536]
                    inputs[donor] = bytes(PAGE*2)
                    target += ["--mirror", str(donor), "--hashes", str(manifest)]
                if mode in ("carve_identity", "rotate_with_mirror"):
                    manifest.write_text(json.dumps(dict(file_id=3, pages={"1":hashlib.sha256(original).hexdigest()})))
                inputs[source] = bytes(PAGE) + data
                for path, payload in inputs.items():
                    path.write_bytes(payload)
                command = [sys.executable, "-m", "mssql_heap", str(source), *target,
                           "--file-id", "3", "--layout", spec]
                run = subprocess.run(command, capture_output=True, cwd=Path(__file__).resolve().parents[1])
                report = json.loads(run.stdout)
                self.assertEqual(run.returncode, int(mode in ("partial_digest", "complex_suffix")), report)
                if mode == "retry_slots":
                    self.assertEqual([r["slot"] for r in report["rows"]], [1])
                    self.assertEqual(report["requested_slots"], [1])
                elif mode == "complex_suffix":
                    rejected, = report["rejected"]
                    self.assertEqual(rejected["partial_columns"]["4"], {"hex":"43", "warning":"opaque_complex"})
                    self.assertEqual(rejected["partial_columns"]["5"], "44")
                elif mode == "partial_digest":
                    rejected, = report["rejected"]
                    self.assertEqual(rejected["candidate_span"], [100, 150])
                    self.assertEqual(rejected["candidate_sha256"], hashlib.sha256(data[100:150]).hexdigest())
                else:
                    self.assertEqual(report["page_sha256"], hashlib.sha256(original).hexdigest())
                    self.assertEqual(report["repair"]["method"], "identity" if mode=="carve_identity" else "rotate")
                    manifest.write_text(json.dumps(dict(file_id=3, pages={"1":"0"*64})))
                    rejected = subprocess.run(command, capture_output=True,
                                              cwd=Path(__file__).resolve().parents[1])
                    self.assertEqual(rejected.returncode, 1)
                    self.assertNotIn("rows", json.loads(rejected.stdout))
                self.assertEqual({path:path.read_bytes() for path in inputs}, inputs)

    def test_independent_capture_repairs_and_retry_slots_cli(self):
        import hashlib

        good = bytes(fixture())
        for mode in ("bit_vote", "carve_page_number", "carve_page_kind", "slices_identity", "retry_union"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, manifest = root/"copy.mdf", root/"hashes.json"
                spec = "i32,nvarchar,var,raw:2,var"
                args = ["1", "--hashes", str(manifest)]
                prefix = bytes(PAGE)
                inputs = {}
                if mode == "bit_vote":
                    for i in range(5):
                        damaged = bytearray(good)
                        damaged[200] ^= 1 << i
                        path = src if i == 0 else root/f"mirror-{i}"
                        inputs[path] = prefix + damaged
                        if i:
                            args += ["--mirror", str(path)]
                elif mode in ("carve_page_number", "carve_page_kind"):
                    damaged = bytearray(good)
                    if mode == "carve_page_number":
                        struct.pack_into("<I", damaged, 32, 19)
                    else:
                        damaged[0] = 0
                    donor = root/"disk.img"
                    inputs[src] = prefix * 2
                    inputs[donor] = bytes(65529) + damaged
                    args += ["--carve", str(donor)]
                elif mode == "slices_identity":
                    damaged = bytearray(good)
                    struct.pack_into("<H", damaged, 36, 9)
                    donor = root/"slice"
                    inputs[src] = prefix + damaged[:4731]
                    inputs[donor] = damaged[4731:]
                    args += ["--slice", str(PAGE+4731), str(donor)]
                else:
                    prior = root/"retry.jsonl"
                    prior.write_text("\n".join(json.dumps(dict(
                        page=1, file_id=3, layout=spec, requested_slots=[slot], incomplete=True))
                        for slot in (1, 0)))
                    args = ["--retry", str(prior)]
                    inputs[src] = prefix + good
                for path, data in inputs.items():
                    path.write_bytes(data)
                for valid in (True, False) if mode != "retry_union" else (True,):
                    digest = hashlib.sha256(good).hexdigest() if valid else "0"*64
                    manifest.write_text(json.dumps(dict(file_id=3, pages={"1": digest})))
                    run = subprocess.run([sys.executable, "-m", "mssql_heap", str(src), *args,
                                          "--file-id", "3", "--layout", spec], capture_output=True)
                    self.assertEqual(run.returncode, int(not valid), (run.stderr, run.stdout))
                    report = json.loads(run.stdout)
                    if valid:
                        self.assertEqual([row["slot"] for row in report["rows"]], [0, 1])
                        self.assertEqual(report["page_sha256"], digest)
                        if mode != "retry_union":
                            self.assertEqual(report["repair"]["method"], {
                                "carve_page_number": "identity", "carve_page_kind": "page_kind"
                            }.get(mode, mode))
                        else:
                            self.assertEqual(report["requested_slots"], [0, 1])
                    else:
                        self.assertNotIn("rows", report)
                self.assertEqual({path: path.read_bytes() for path in inputs}, inputs)

    def test_recover_displaced_and_torn_pages_cli(self):
        import hashlib

        good = bytes(fixture())
        digest = hashlib.sha256(good).hexdigest()
        for case in ("lost_signature", "identity_collision", "short_carve", "sector_identity",
                     "retry_affected_slots"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source, donor, tail, hashes, prior = [root/name for name in
                                                       ("source", "donor", "tail", "hashes", "prior")]
                spec = "i32,nvarchar,var,raw:2,var"
                inputs = {source: bytes(2*PAGE)}
                target = ["1"]
                arguments = []
                expected = {"lost_signature": "page_kind", "identity_collision": "identity",
                            "short_carve": "slices", "sector_identity": "sectors_identity"}
                changed = bytearray(good)
                mapping = {"1": digest}
                if case == "lost_signature":
                    changed[:2] = bytes(2)
                    inputs[donor] = bytes(65530) + changed
                    arguments = ["--carve", str(donor)]
                elif case == "identity_collision":
                    struct.pack_into("<IH", changed, 32, 2, 4)
                    # Page 2 is independently in scope. Its expected digest
                    # cannot certify the relocated bytes for page 1.
                    page2 = bytearray(good)
                    struct.pack_into("<I", page2, 32, 2)
                    page2[600] = 8
                    mapping["2"] = hashlib.sha256(page2).hexdigest()
                    inputs[donor] = b"raw" + changed + page2
                    arguments = ["--carve", str(donor)]
                    target = ["1:3"]
                elif case == "short_carve":
                    cut = 4077
                    inputs[donor] = bytes(65532) + good[:cut]
                    inputs[tail] = good[cut:]
                    arguments = ["--carve", str(donor), "--slice", str(PAGE + cut), str(tail)]
                elif case == "sector_identity":
                    left, right = bytearray(good), bytearray(good)
                    struct.pack_into("<H", left, 36, 4)
                    struct.pack_into("<H", right, 36, 4)
                    left[700] ^= 1
                    right[1500] ^= 2
                    inputs.update({source: bytes(PAGE) + left, donor: bytes(PAGE) + right})
                    arguments = ["--mirror", str(donor)]
                else:
                    inputs[source] = bytes(PAGE) + good
                    prior.write_text(json.dumps(dict(page=1, file_id=3, layout=spec,
                                                     rejected=[dict(slot=0)],
                                                     warnings=[dict(slot=0, column=2)])))
                    target = ["--retry", str(prior), "--retry-affected-slots"]
                for path, data in inputs.items():
                    path.write_bytes(data)
                command = [sys.executable, "-m", "mssql_heap", str(source), *target,
                           "--file-id", "3", "--layout", spec, "--hashes", str(hashes), *arguments]
                for valid in (True, False) if case in expected else (True,):
                    hashes.write_text(json.dumps(dict(file_id=3, pages={
                        **mapping, "1": digest if valid else "0"*64})))
                    run = subprocess.run(command, capture_output=True)
                    self.assertEqual(run.returncode, int(not valid), (run.stdout, run.stderr))
                    report, *extra = map(json.loads, run.stdout.splitlines())
                    if valid:
                        self.assertEqual(report["page_sha256"], digest)
                        self.assertEqual([row["slot"] for row in report["rows"]],
                                         [0] if case == "retry_affected_slots" else [0, 1])
                        if case in expected:
                            self.assertEqual(report["repair"]["method"], expected[case])
                        else:
                            self.assertEqual(report["requested_slots"], [0])
                    else:
                        self.assertNotIn("rows", report)
                    if case == "identity_collision":
                        self.assertEqual(extra[0]["page_sha256"], mapping["2"])
                self.assertEqual({path: path.read_bytes() for path in inputs}, inputs)

    def test_verified_plausible_metadata_cli(self):
        import hashlib

        good = fixture()
        different = record("恢复行")
        good[150:150+len(different)] = different
        struct.pack_into("<HH", good, 28,
                         PAGE-96-4-len(record())-len(different), 150+len(different))
        cases = (
            ("free_data", 30, struct.pack("<H", 200)),
            ("free_count", 28, struct.pack("<H", 7000)),
            ("free_space", 28, bytes(4)),
            ("slot_transposition", PAGE-4, struct.pack("<HH", 150, 100)),
            ("row_status_flag", 100, bytes([good[100] ^ 0x40])),
            ("variable_storage_flag", 116, bytes([good[116] ^ 0x80])),
            ("row_null_flag", 112, bytes([good[112] ^ 0x01])),
        )
        for method, offset, replacement in cases:
            with self.subTest(method=method), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, manifest = root/"copy.mdf", root/"hashes.json"
                damaged = bytearray(good)
                damaged[offset:offset+len(replacement)] = replacement
                image = bytes(PAGE)+damaged
                src.write_bytes(image)
                for verify in (True, False):
                    digest = hashlib.sha256(good).hexdigest() if verify else "0"*64
                    manifest.write_text(json.dumps(dict(file_id=3, pages={"1": digest})))
                    dest = root/str(verify)
                    run = subprocess.run([sys.executable, "-m", "mssql_heap", str(src), "1",
                        "--file-id", "3", "--layout", "i32,nvarchar,var,raw:2,var",
                        "--hashes", str(manifest), "--export-pages", str(dest), "--strict"],
                        cwd=Path(__file__).resolve().parents[1], capture_output=True)
                    self.assertEqual(src.read_bytes(), image)
                    self.assertEqual(run.returncode, int(not verify), (run.stderr, run.stdout))
                    report = json.loads(run.stdout)
                    if verify:
                        self.assertEqual(report["repair"]["method"], method)
                        self.assertEqual((dest/"3-1.page").read_bytes(), good)
                        self.assertEqual(report["page_sha256"], digest)
                        self.assertEqual([r["values"] for r in report["rows"]],
                            [[-77, "恢复行", "", "4142", None], [-77, "数据库", "", "4142", None]])
                        self.assertFalse(any("version_tag" in row for row in report["rows"]))
                    else:
                        self.assertNotIn("rows", report)
                        self.assertFalse(list(dest.iterdir()))

    def test_recover_damaged_page_headers_cli(self):
        import hashlib

        good = bytes(fixture())
        digest = hashlib.sha256(good).hexdigest()
        for case in ("aligned_header", "displaced_header", "displaced_partial_head"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, donor, tail, manifest = [root/name for name in
                                               ("source", "donor", "tail", "manifest")]
                changed = bytearray(good)
                inputs = {src: bytes(2*PAGE)}
                args = []
                if case == "aligned_header":
                    changed[3] = 219
                    inputs[src] = bytes(PAGE) + changed
                    method = "page_header"
                elif case == "displaced_header":
                    changed[:2] = b"XX"
                    changed[3] = 219
                    inputs[donor] = bytes(65534) + changed
                    args = ["--carve", str(donor)]
                    method = "page_header"
                else:
                    cut = 4077
                    changed[:2] = b"XX"
                    inputs[donor] = bytes(65534) + changed[:cut]
                    inputs[tail] = good[cut:]
                    args = ["--carve", str(donor), "--slice", str(PAGE+cut), str(tail)]
                    method = "slices_page_kind"
                for path, raw in inputs.items():
                    path.write_bytes(raw)
                for trusted in (True, False):
                    manifest.write_text(json.dumps(dict(file_id=3, pages={
                        "1": digest if trusted else "0"*64})))
                    dest = root/str(trusted)
                    run = subprocess.run([sys.executable, "-m", "mssql_heap", str(src), "1",
                        "--file-id", "3", "--layout", "i32,nvarchar,var,raw:2,var", "--strict",
                        "--hashes", str(manifest), "--export-pages", str(dest), *args],
                        capture_output=True)
                    self.assertEqual(run.returncode, int(not trusted), (run.stdout, run.stderr))
                    report = json.loads(run.stdout)
                    if trusted:
                        self.assertEqual(report["repair"]["method"], method)
                        self.assertEqual([row["slot"] for row in report["rows"]], [0, 1])
                        self.assertEqual((dest/"3-1.page").read_bytes(), good)
                    else:
                        self.assertNotIn("rows", report)
                        self.assertFalse(list(dest.iterdir()))
                for path, raw in inputs.items():
                    self.assertEqual(path.read_bytes(), raw)

    def test_reject_duplicate_digest_evidence_cli(self):
        import hashlib

        good = bytes(fixture())
        digest = hashlib.sha256(good).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src, manifest, dest = [root/name for name in ("source", "manifest", "out")]
            src.write_bytes(bytes(PAGE) + good)
            for body in (
                '{"file_id":99,"file_id":3,"pages":{"1":"'+digest+'"}}',
                '{"file_id":3,"pages":{"1":"'+("0"*64)+'","1":"'+digest+'"}}',
            ):
                manifest.write_text(body, encoding="utf-8")
                run = subprocess.run([sys.executable, "-m", "mssql_heap", str(src), "1",
                    "--file-id", "3", "--layout", "i32,nvarchar,var,raw:2,var",
                    "--hashes", str(manifest), "--export-pages", str(dest)], capture_output=True)
                self.assertEqual(run.returncode, 2, run.stdout)
                self.assertIn(b"duplicate_manifest_key", run.stderr)
                self.assertFalse(run.stdout)
                self.assertFalse(dest.exists())

    def test_declared_variable_widths_and_empty_spatial_cli(self):
        empty_point = struct.pack("<iBBIIIiiB", 0, 1, 4, 0, 0, 1, -1, -1, 1)
        empty_collection = struct.pack("<iBBIIIiiB", 4326, 1, 4, 0, 0, 1, -1, -1, 7)
        cases = [
            ("geometry", empty_point, dict(type="Point", srid=0, axes="XY", coordinates=[])),
            ("geography", empty_collection,
             dict(type="GeometryCollection", srid=4326, axes="XY", geometries=[])),
            ("geometry", empty_point+b"x",
             dict(hex=(empty_point+b"x").hex(), warning="invalid_or_unsupported_geometry")),
            ("varchar:2:cp936", "数".encode("cp936"), "数"),
            ("nvarchar:2", "😀".encode("utf-16le"), "😀"),
            ("varbinary:2", b"\x00\xff", "00ff"),
        ]
        for kind, raw in (("varchar:1:cp936", "数".encode("cp936")),
                          ("nvarchar:1", "😀".encode("utf-16le")),
                          ("varbinary:1", b"\x00\xff")):
            cases.append((kind, raw, dict(hex=raw.hex(),
                                         warning="variable_field_exceeds_declared_width")))
        for kind, raw, value in cases:
            with self.subTest(kind=kind, value=value), tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp)/"copy.mdf"
                data = fixture()
                struct.pack_into("<H", data, 22, 1)
                row = struct.pack("<BBHBHBHHH", 48, 0, 5, 42, 3, 0, 2,
                                  14+len(raw), 16+len(raw)) + raw + b"ok"
                data[150:150+len(row)] = row
                image = bytes(PAGE) + data
                src.write_bytes(image)
                run = subprocess.run([sys.executable, "-m", "mssql_heap", str(src), "1",
                    "--file-id", "3", "--layout", "u8,"+kind+",utf8", "--strict"],
                    capture_output=True)
                self.assertEqual(run.returncode, int(isinstance(value, dict) and "warning" in value),
                                 (run.stdout, run.stderr))
                self.assertEqual(json.loads(run.stdout)["rows"][0]["values"], [42, value, "ok"])
                self.assertEqual(src.read_bytes(), image)

    def test_recover_compound_page_header_damage_cli(self):
        import hashlib

        good = bytes(fixture())
        digest = hashlib.sha256(good).hexdigest()
        cases = {
            "displaced_type_and_file": ((1, 36), "page_header_identity"),
            "displaced_type_and_number": ((0, 1, 32), "page_header_identity"),
            "displaced_reserved_and_address": ((3, 32, 36), "page_header_identity"),
            "displaced_short_header": ((0, 1, 3), "slices_page_header"),
            "split_header_and_address": ((0, 1, 3, 32, 36), "slices_page_header_identity"),
        }
        for case, (damaged, method) in cases.items():
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, donor, tail, manifest = [root/name for name in ("src", "donor", "tail", "manifest")]
                altered = bytearray(good)
                for pos in damaged:
                    altered[pos] = 0xf1
                offset = 65534
                cut = 4077
                inputs = {src: bytes(2*PAGE)}
                if case == "split_header_and_address":
                    inputs[donor] = altered[:cut]
                    args = ["--slice", str(PAGE), str(donor)]
                else:
                    inputs[donor] = bytes(offset) + (altered[:cut] if case == "displaced_short_header" else altered)
                    args = ["--carve", str(donor)]
                if case in ("displaced_short_header", "split_header_and_address"):
                    inputs[tail] = good[cut:]
                    args += ["--slice", str(PAGE+cut), str(tail)]
                for path, raw in inputs.items():
                    path.write_bytes(raw)
                for trusted in (True, False):
                    manifest.write_text(json.dumps({"file_id": 3, "pages": {
                        "1": digest if trusted else "0"*64,
                        "241": "f"*64,
                    }}))
                    dest = root / str(trusted)
                    run = subprocess.run([sys.executable, "-m", "mssql_heap", str(src), "1",
                        "--file-id", "3", "--layout", "i32,nvarchar,var,raw:2,var", "--strict",
                        "--hashes", str(manifest), "--export-pages", str(dest), *args],
                        capture_output=True)
                    self.assertEqual(run.returncode, int(not trusted), (run.stdout, run.stderr))
                    report = json.loads(run.stdout)
                    if trusted:
                        self.assertEqual(report["repair"]["method"], method)
                        self.assertEqual(report["integrity"], "sha256_matched")
                        self.assertEqual([row["slot"] for row in report["rows"]], [0, 1])
                        self.assertEqual([row["values"] for row in report["rows"]],
                                         [[-77, "数据库", "", "4142", None]] * 2)
                        self.assertEqual((dest/"3-1.page").read_bytes(), good)
                    else:
                        self.assertNotIn("rows", report)
                        self.assertEqual(list(dest.iterdir()), [])
                for path, raw in inputs.items():
                    self.assertEqual(path.read_bytes(), raw)


class RecoveryBoundaryCliTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = "i32,nvarchar,var,raw:2,var"
        self.source = self.root / "source.mdf"
        self.manifest = self.root / "manifest.json"
        self.good = bytes(fixture())

    def cli(self, *args, pages=()):
        return subprocess.run([sys.executable, "-m", "mssql_heap", str(self.source),
                               *pages, "--file-id", "3", *args],
                              cwd=Path(__file__).resolve().parents[1],
                              capture_output=True, text=True, timeout=15)

    def assert_repaired(self, inputs, options, method):
        import hashlib

        for path, data in inputs.items():
            path.write_bytes(data)
        for valid in (True, False):
            digest = hashlib.sha256(self.good).hexdigest() if valid else "f" * 64
            self.manifest.write_text(json.dumps(dict(file_id=3, pages={"1": digest})))
            target = self.root / str(valid)
            run = self.cli("--layout", self.spec, "--hashes", str(self.manifest),
                           "--export-pages", str(target), *options, pages=("1",))
            self.assertEqual(run.returncode, int(not valid), run.stdout + run.stderr)
            report = json.loads(run.stdout)
            if valid:
                self.assertEqual(report["repair"]["method"], method)
                self.assertEqual([row["values"][1] for row in report["rows"]], ["数据库"] * 2)
                self.assertEqual((target / "3-1.page").read_bytes(), self.good)
            else:
                self.assertNotIn("rows", report)
                self.assertEqual(list(target.iterdir()), [])
            for path, data in inputs.items():
                self.assertEqual(path.read_bytes(), data)

    def test_swapped_sectors_can_be_recovered_with_nonmatching_mirror(self):
        page = bytearray(self.good)
        for index in range(1, 16):
            page[index*512+64] = index
        self.good = bytes(page)
        a, b = 4*512, 11*512
        page[a:a+512], page[b:b+512] = page[b:b+512], page[a:a+512]
        mirror = self.root / "mirror.mdf"
        self.assert_repaired({self.source: bytes(PAGE) + page, mirror: bytes(PAGE*2)},
                             ["--mirror", str(mirror)], "swap")

    def test_combines_disjoint_damage_inside_overlapping_fragments(self):
        left = bytearray(self.good[:5200])
        origin = 1800
        right = bytearray(self.good[origin:])
        for pos in (2201, 2261):
            left[pos] ^= 0x18
        right[2230-origin] ^= 0x19
        fragment = self.root / "suffix.bin"
        self.assert_repaired({self.source: bytes(PAGE) + left, fragment: right},
                             ["--slice", str(PAGE+origin), str(fragment)], "slice_runs")

    def test_repairs_row_status_and_fixed_header_together(self):
        page = bytearray(self.good)
        struct.pack_into("<BBH", page, 100, 0xff, 0x88, 0xffff)
        self.assert_repaired({self.source: bytes(PAGE) + page}, [], "row_status_layout")

    def test_page_targets_can_follow_named_options(self):
        second = bytearray(self.good)
        struct.pack_into("<I", second, 32, 2)
        data = bytes(PAGE) + self.good + second
        self.source.write_bytes(data)
        run = self.cli("--layout", self.spec, "--slot", "0", "2", pages=("1",))
        self.assertEqual(run.returncode, 0, run.stderr)
        reports = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual([(r["page"], [row["slot"] for row in r["rows"]]) for r in reports],
                         [(1, [0]), (2, [0])])
        self.assertEqual(self.source.read_bytes(), data)

    def test_bad_retry_is_rejected_before_exporting_explicit_pages(self):
        import hashlib

        data = bytes(PAGE) + self.good
        self.source.write_bytes(data)
        self.manifest.write_text(json.dumps(dict(file_id=3, pages={
            "1": hashlib.sha256(self.good).hexdigest()})))
        prior, dest = self.root / "retry.jsonl", self.root / "export"
        prior.write_text(json.dumps(dict(page=2, file_id=4, layout=self.spec, incomplete=True)))
        # Put the positional page directly after the input to isolate preflight
        # from the interspersed argument regression.
        run = subprocess.run([sys.executable, "-m", "mssql_heap", str(self.source), "1",
                              "--file-id", "3", "--layout", self.spec,
                              "--hashes", str(self.manifest), "--export-pages", str(dest),
                              "--retry", str(prior)],
                             cwd=Path(__file__).resolve().parents[1],
                             capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("retry_identity_mismatch", run.stderr)
        self.assertEqual(run.stdout, "")
        self.assertFalse(dest.exists())
        self.assertEqual(self.source.read_bytes(), data)

    def test_odd_first_byte_lane_capture(self):
        source = self.good[1::2] + self.good[::2]
        self.assert_repaired({self.source: bytes(PAGE)+source}, [], "odd_first_byte_lanes")

    def test_four_sector_stripe_capture(self):
        page = bytearray(self.good)
        for i in range(1, 16):
            page[i*512+64] = i
        self.good = bytes(page)
        sectors = [page[i:i+512] for i in range(0, PAGE, 512)]
        source = b"".join(sectors[i] for lane in range(4) for i in range(lane, 16, 4))
        self.assert_repaired({self.source: bytes(PAGE)+source}, [], "four_sector_stripes")

    def test_word_swap_and_sector_rotation(self):
        rotated = self.good[512:] + self.good[:512]
        source = bytearray(PAGE)
        source[::2], source[1::2] = rotated[1::2], rotated[::2]
        self.assert_repaired({self.source: bytes(PAGE)+source}, [], "word_swap_sector_rotation")

    def test_byte_rotation_with_wrapped_page_identity(self):
        source = self.good[35:] + self.good[:35]
        self.assert_repaired({self.source: bytes(PAGE)+source}, [], "byte_rotation")

    def test_combines_in_sector_damage_from_complete_and_partial_copy(self):
        original = bytearray(self.good)
        original[2300] = 0xAB
        self.good = bytes(original)
        left = bytearray(self.good)
        origin = 1800
        right = bytearray(self.good[origin:])
        for pos in (2201, 2261):
            left[pos] ^= 0x18
        right[2230-origin] ^= 0x19
        fragment = self.root / "suffix.bin"
        self.assert_repaired({self.source: bytes(PAGE) + left, fragment: right},
                             ["--slice", str(PAGE+origin), str(fragment)], "slice_runs")
