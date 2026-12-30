# Oracle SecureFile v1 out-of-line BLOB recovery

Run from oracle_block_fix on read-only copies. Supply the complete locator as
hex, the relative file number (smallfile RDBA), and a trusted SHA-256 of the
original **binary BLOB**. An existing output is never replaced.

```sh
python -m recovery.securefile_inode "$LOCATOR_HEX" recovered.bin \
  --file 6 file6.dbf --size 8192 --order little --sha256 "$BLOB_SHA256"
```

The short INODE decoder interprets a single contiguous run. The numeric example
in [Oracle's NoCOUG slides 39–40](https://www.nocoug.org/download/2014-11/NoCOUG-2014_11_LOB_Internals.pdf#page=20)
has length 0x2acf, start 0x018000eb, count 2. The first block dump corroborates
the address, LOBID and 8060-byte high water mark. The second block and payload
are simulated in the test. Other layouts are not inferred from allocation order.

For externally documented extents add `--lobmap listing.txt --file 7 file7.dbf`.
Provide a single BLOB's ASCII GETLOBMAP diagnostic fields, one key=value per
line, starting each extent with LOBID (20 hex characters). Required remaining
keys are EXTENT#, rdba (decimal), nblks, offset and length. Number extents and
byte offsets from zero. See [example diagnostic format](https://berxblog.blogspot.com/2017/09/).
An opaque INODE supplies identity only in this mode. A recognized direct run
must agree with the supplied mapping. This is assisted recovery, not native
multi-level ITREE or hash-bucket traversal.

Only plain data blocks with matching addresses, LOBID, tail, HWM and checksum
(when enabled) are accepted. No holes, overlapping runs, compression, encryption,
deduplication or bigfile addressing. Limit 16 MiB per BLOB, 4096 extents.
JSON records the ordering source, block hashes, offsets, lengths and whole digest.

For row export use `Unloader(io, lob_files={6: reader}, secure_maps=maps)` where
`maps = {hashlib.sha256(locator).hexdigest(): dict(length=size, sha256=digest)}`.
Absent or mismatched proof leaves the locator in hex. Forensic scans without
a reference digest label the result inode_candidate and require review.

## Reproduction

`python -m unittest discover -s tests -p test_securefile_inode.py -v`

The synthetic two-block case produces 10959 bytes with SHA-256
`bbe295fb2f546b9f71f226e12f7388172073a6c87e6b22179adc6200306d9146`.
The two-file listing case produces the seven bytes `abcdefg` from reversed
listing order. These fixtures do not establish production DBF compatibility.
