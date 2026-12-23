# PostgreSQL WAL archive audit

From oracle_block_fix run `python -m pgrec.wal_archive spec.json /archive /mirror`.
Use trusted immutable directories and a separately authenticated JSON manifest. Example (replace the digest with the actual trusted value):

    {"start":"0/10","stop":"0/100000","segment_size":1048576,"system_id":42,"timeline":1,"hashes":{"000000010000000000000000":"0000000000000000000000000000000000000000000000000000000000000000"}}

The half-open byte LSN range expands to complete segments. JSON gaps are unavailable or untrusted byte intervals. Attempts stop at the first matching copy per segment. Exit 0 requires strict manifest parsing. A reader returned by inspect_archive contains **whole segment** records, including records outside the request. No replay or transaction visibility inference. Single timeline, uncompressed regular files only. Limit ranges to fit memory because the reader retains records. Run python -m unittest discover -s tests -p 'test_wal*.py'.
