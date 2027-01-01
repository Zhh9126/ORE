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

# mysqladmin ping can return success when mysqld is alive but rejects
# authentication. Wait for an authenticated SQL round-trip instead.
ready=0
for attempt in $(seq 1 90); do
  if docker exec ore-mysql mysql --connect-timeout=2 -uroot -pore-ci-root \
      -Nse "SELECT 1" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 2
done
if [ "$ready" -ne 1 ]; then
  docker logs ore-mysql
  echo "MySQL did not become ready for authenticated SQL" >&2
  exit 1
fi

docker exec ore-mysql mysql -uroot -pore-ci-root -e "
CREATE DATABASE ore;
CREATE TABLE ore.zip_test (
  id BIGINT NOT NULL PRIMARY KEY,
  payload VARCHAR(2000) NOT NULL,
  filler VARBINARY(400) NOT NULL,
  KEY payload_idx (payload(100))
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
PAYLOAD_INDEX_ID=$(docker exec ore-mysql mysql -N -uroot -pore-ci-root -e "SELECT INDEX_ID FROM INFORMATION_SCHEMA.INNODB_INDEXES WHERE NAME = 'payload_idx' AND TABLE_ID = (SELECT TABLE_ID FROM INFORMATION_SCHEMA.INNODB_TABLES WHERE NAME = 'ore/zip_test')")
export PAYLOAD_INDEX_ID

PYTHONPATH=oracle_block_fix python3 - <<'PY'
import os
from mysqlrec.innodb import InnoDBError, InnodbScanner

scanner = InnodbScanner("ore-pagezip.ibd", page_size=8192)
payload_index_id = int(os.environ["PAYLOAD_INDEX_ID"])
candidates = scanner.index_pages()
if not candidates:
    raise SystemExit("MySQL generated no compressed INDEX pages")
decoded = []
reconstructed = []
failures = []
for page_number in candidates:
    try:
        frame = scanner.view_page_zip(page_number, logical_page_size=16384)
    except InnoDBError as exc:
        failures.append((page_number, str(exc)))
        continue
    if frame["field_descriptor_decoded"]:
        decoded.append(frame)
        if frame["index_id"] == payload_index_id and frame["page_level"] == 0:
            try:
                page_result = scanner.view_page_zip_records(
                    page_number, index_is_clustered=False,
                    logical_page_size=16384)
            except InnoDBError as exc:
                failures.append((page_number, str(exc)))
                continue
            if page_result["record_bodies_reconstructed"] and page_result["record_count"]:
                reconstructed.append(page_result)
if not decoded:
    raise SystemExit("No real MySQL Page-Zip field descriptor decoded; candidates=%r failures=%r" %
                     (candidates[:10], failures[:10]))
if not reconstructed:
    raise SystemExit("No real secondary Page-Zip leaf record bodies reconstructed; failures=%r" %
                     (failures[:10],))
print("ORE_MYSQL_REAL_PAGEZIP_OK pages=%d decoded_descriptors=%d secondary_leaf_pages=%d records=%d" %
      (len(candidates), len(decoded), len(reconstructed),
       sum(item["record_count"] for item in reconstructed)))
PY
