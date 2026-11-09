#!/usr/bin/env bash
# Reproducible extreme scene: Oracle 19c CDB @ ora171 (AL32UTF8, ARCHIVELOG).
# The recovery side gets ONLY cold .dbf copies - no redo, no archivelog, no
# undo/flashback, no backup, no instance.  A dedicated tablespace keeps the
# whole scene in one small datafile.
set -euo pipefail
W=/tmp/aidbm_ext_ora
ORA_DIR=/opt/oracle/oradata/ORCL
DBF=$ORA_DIR/aidbm_ext01.dbf
export NLS_LANG=AMERICAN_AMERICA.AL32UTF8
SQLPLUS="sqlplus -S / as sysdba"

rm -rf "$W"
mkdir -p "$W/scenes"
chmod 777 "$W" "$W/scenes"

cat > "$W/drop.sql" <<'SQL'
WHENEVER SQLERROR CONTINUE
DROP TABLE SYS.T_EXT PURGE;
DROP TABLESPACE aidbm_ext_ts INCLUDING CONTENTS AND DATAFILES;
exit
SQL
su - oracle -c "export NLS_LANG=$NLS_LANG; $SQLPLUS @$W/drop.sql" >/dev/null 2>&1 || true
rm -f "$DBF"

cat > "$W/create.sql" <<'SQL'
WHENEVER SQLERROR EXIT SQL.SQLCODE
CREATE TABLESPACE aidbm_ext_ts DATAFILE '/opt/oracle/oradata/ORCL/aidbm_ext01.dbf'
  SIZE 20M AUTOEXTEND ON NEXT 10M MAXSIZE 100M;
CREATE TABLE SYS.T_EXT (id NUMBER(10), name VARCHAR2(60), amt NUMBER(10,2),
  note VARCHAR2(60)) TABLESPACE aidbm_ext_ts;
INSERT INTO SYS.T_EXT SELECT level, '用户'||level, level*1.25, '备注-'||level
  FROM dual CONNECT BY level <= 100;
COMMIT;
SET HEADING OFF FEEDBACK OFF PAGESIZE 0 LINESIZE 32767 TRIMSPOOL ON
SPOOL /tmp/aidbm_ext_ora/truth_all.csv
SELECT id||','||name||','||amt||','||note FROM SYS.T_EXT ORDER BY id;
SPOOL OFF
SPOOL /tmp/aidbm_ext_ora/objd.txt
SELECT data_object_id FROM dba_objects WHERE owner='SYS' AND object_name='T_EXT';
SPOOL OFF
exit
SQL
su - oracle -c "export NLS_LANG=$NLS_LANG; $SQLPLUS @$W/create.sql" 2>&1 | tail -5

freeze() {
  su - oracle -c "export NLS_LANG=$NLS_LANG; printf 'ALTER SYSTEM CHECKPOINT;\nALTER SYSTEM FLUSH BUFFER_CACHE;\nexit;\n' | $SQLPLUS" >/dev/null 2>&1
}
copy_scene() { cp "$DBF" "$W/scenes/$1"; }

freeze
copy_scene 00_base.dbf

cat > "$W/ud.sql" <<'SQL'
WHENEVER SQLERROR EXIT SQL.SQLCODE
UPDATE SYS.T_EXT SET amt=amt+1000, name=name||'_改' WHERE id BETWEEN 1 AND 20;
DELETE FROM SYS.T_EXT WHERE id BETWEEN 31 AND 40;
COMMIT;
SET HEADING OFF FEEDBACK OFF PAGESIZE 0 LINESIZE 32767 TRIMSPOOL ON
SPOOL /tmp/aidbm_ext_ora/truth_live_after_ud.csv
SELECT id||','||name||','||amt||','||note FROM SYS.T_EXT ORDER BY id;
SPOOL OFF
exit
SQL
su - oracle -c "export NLS_LANG=$NLS_LANG; $SQLPLUS @$W/ud.sql" 2>&1 | tail -3
freeze
copy_scene A_delete_update.dbf
copy_scene pre_truncate.dbf

cat > "$W/trunc.sql" <<'SQL'
WHENEVER SQLERROR EXIT SQL.SQLCODE
TRUNCATE TABLE SYS.T_EXT;
exit
SQL
su - oracle -c "export NLS_LANG=$NLS_LANG; $SQLPLUS @$W/trunc.sql" 2>&1 | tail -3
freeze
copy_scene B_truncate.dbf

cat > "$W/drop_table.sql" <<'SQL'
WHENEVER SQLERROR EXIT SQL.SQLCODE
DROP TABLE SYS.T_EXT PURGE;
exit
SQL
su - oracle -c "export NLS_LANG=$NLS_LANG; $SQLPLUS @$W/drop_table.sql" 2>&1 | tail -3
freeze
copy_scene C_drop.dbf

python3 - "$W" <<'PY'
import sys
w = sys.argv[1]
rows = [l.strip() for l in open(w + '/truth_all.csv', encoding='utf-8')
        if l.strip() and l[0].isdigit()]
def dump(name, pred):
    with open(w + '/' + name, 'w', encoding='utf-8') as f:
        for r in rows:
            i = int(r.split(',')[0])
            if pred(i):
                f.write(r + '\n')
dump('truth_deleted.csv', lambda i: 31 <= i <= 40)
dump('truth_update_old.csv', lambda i: 1 <= i <= 20)
PY

echo "objd=$(tr -d ' \r\n' < $W/objd.txt)"
head -2 "$W/truth_all.csv"
wc -l "$W"/truth_*.csv
ls -lh "$W/scenes"
