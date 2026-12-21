#!/usr/bin/env bash
set -euo pipefail

IMAGE=ore-pagezip.ibd
docker rm -f ore-mysql >/dev/null 2>&1 || true
docker run -d --name ore-mysql -e MYSQL_ROOT_PASSWORD=ore-ci-root \
  mysql:8.0 --innodb-file-per-table=1
cleanup() {
  docker rm -f ore-mysql >/dev/null 2>&1 || true
}
trap cleanup EXIT

for attempt in $(seq 1 90); do
  if docker exec ore-mysql mysqladmin ping -uroot -pore-ci-root --silent >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
docker exec ore-mysql mysqladmin ping -uroot -pore-ci-root

docker exec ore-mysql mysql -uroot -pore-ci-root -e "
CREATE DATABASE ore;
CREATE TABLE ore.zip_test (
  id BIGINT NOT NULL PRIMARY KEY,
  payload VARCHAR(2000) NOT NULL,
  filler VARBINARY(400) NOT NULL
) ENGINE=InnoDB ROW_FORMAT=COMPRESSED KEY_BLOCK_SIZE=8;
SET SESSION cte_max_recursion_depth=2000;
INSERT INTO ore.zip_test (id, payload, filler)
WITH RECURSIVE seq(n) AS (
  SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < 1500
)
SELECT n, REPEAT(CONCAT('payload-', n, '-'), 20), REPEAT('f', 300)
FROM seq;
"

docker exec ore-mysql mysql -uroot -pore-ci-root -e "FLUSH TABLES ore.zip_test FOR EXPORT"
docker cp ore-mysql:/var/lib/mysql/ore/zip_test.ibd "$IMAGE"
docker exec ore-mysql mysql -uroot -pore-ci-root -e "UNLOCK TABLES"

PYTHONPATH=oracle_block_fix python3 - <<'PY'
from mysqlrec.innodb import InnoDBError, InnodbScanner

scanner = InnodbScanner("ore-pagezip.ibd", page_size=8192)
candidates = scanner.index_pages()
if not candidates:
    raise SystemExit("MySQL generated no compressed INDEX pages")
decoded = []
failures = []
for page_number in candidates:
    try:
        frame = scanner.view_page_zip(page_number, logical_page_size=16384)
    except InnoDBError as exc:
        failures.append((page_number, str(exc)))
        continue
    if frame["field_descriptor_decoded"]:
        decoded.append(frame)
if not decoded:
    raise SystemExit("No real MySQL Page-Zip field descriptor decoded; candidates=%r failures=%r" %
                     (candidates[:10], failures[:10]))
if any(frame["record_stream_decoded"] for frame in decoded):
    raise SystemExit("record decoder capability must not be overstated")
print("ORE_MYSQL_REAL_PAGEZIP_FRAME_OK pages=%d decoded_descriptors=%d" %
      (len(candidates), len(decoded)))
PY
