# -*- mode: python ; coding: utf-8 -*-
# aidbm.spec - AIDBM offline bundle
# build:  bash build_offline.sh   (Cython core .so + PyInstaller onefile)
a = Analysis(
    ['oracle_block_fix.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        'cli.commands', 'cli.handlers', 'cli.bbed',
        'web.api', 'web.server', 'web.jobs', 'web.auth',
        'mysqlrec.recover', 'mysqlrec.binlog', 'mysqlrec.flashback',
        'mysqlrec.sdi', 'mysqlrec.frm', 'mysqlrec.pitr', 'mysqlrec.carve',
        'pgrec.catalog', 'pgrec.recover', 'pgrec.wal', 'pgrec.carve',
        'pgrec.kingbase',
        'dmrec.carve', 'dmrec.pages', 'dmrec.rows',
        'licensing.guard', 'licensing.license', 'licensing.machine',
        'licensing.rsa_min', 'licensing.keys',
        'recovery.unloader', 'recovery.scandev', 'recovery.recoverdev',
        'recovery.extent', 'recovery.dictrec', 'recovery.knowledge_base',
        'repair.engine', 'repair.modify',
        'core.audit', 'core.recovery_store', 'core.blockio',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'unittest', 'pydoc_data'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='aidbm', debug=False, bootloader_ignore_signals=False,
    strip=False, upx=False, upx_exclude=[], runtime_tmpdir=None,
    console=True, disable_windowed_traceback=False,
)
