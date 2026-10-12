#!/bin/bash
# =============================================================================
# AIDBM 离线可执行包构建脚本
#   产物: dist/aidbm  (Linux 单文件, 内含 CLI + Web, 零运行时依赖)
#   保护: 授权验证核心 (licensing.rsa_min/machine/license/guard/keys) 与
#         core.audit / core.recovery_store 经 Cython 编译为 .so 机器码,
#         无法从包内提取 .pyc 反编译; 配合内置授权码双重防护.
#   源码: 始终保留在仓库, 构建过程只临时暂离 .py 打包后自动还原.
#   用法: bash build_offline.sh   (需 python3.8+ 与 gcc)
# =============================================================================
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-/root/.workbuddy/binaries/python/versions/3.14.3/bin/python3}
export CC=${CC:-gcc}; export CXX=${CXX:-g++}
CORE_FILES="licensing/rsa_min.py licensing/machine.py licensing/license.py licensing/keys.py licensing/guard.py core/audit.py core/recovery_store.py"
DMREC_FILES="dmrec/pages.py dmrec/rows.py dmrec/carve.py"

echo "==> [1/4] Cython 编译授权/审计核心 + dmrec 恢复引擎为 .so 机器码"
$PY _cy_core.py
$PY _cy_dmrec.py

echo "==> [2/4] 暂离 .py 源文件 (打包后自动还原; __init__.py 保留以维持包结构)"
mkdir -p .build_src_backup
for f in $CORE_FILES $DMREC_FILES; do
  mkdir -p ".build_src_backup/$(dirname "$f")"; mv "$f" ".build_src_backup/$f"
done
trap 'echo "==> 还原源码"; for f in $CORE_FILES $DMREC_FILES; do cp ".build_src_backup/$f" "$f" 2>/dev/null; done; rm -rf .build_src_backup' EXIT

echo "==> [3/4] PyInstaller 单文件打包 (spec: aidbm.spec)"
$PY -m PyInstaller --noconfirm aidbm.spec

echo "==> [4/4] 完成"
ls -lh dist/aidbm
echo "验证: ./dist/aidbm --version && ./dist/aidbm help && ./dist/aidbm machineid"
echo "运行: ./dist/aidbm web    (默认 0.0.0.0:8080)"
echo "部署: scp dist/aidbm user@host:/usr/local/bin/ && chmod +x"
