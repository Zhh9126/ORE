#!/bin/sh
# Build a dedicated MySQL recovery executable without changing the full ORE build.
set -eu
cd "$(dirname "$0")"
PYTHON=${PYTHON:-python3}

if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "Python interpreter not found: $PYTHON" >&2
    exit 1
fi
"$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else "Python 3.8+ required")'
"$PYTHON" -m PyInstaller --version >/dev/null 2>&1 || {
    echo "PyInstaller 6.x is required; install it in the build environment." >&2
    exit 1
}

# CLI handlers import engines lazily, so collect their submodules explicitly.
# The executable still exposes only the MySQL command allow-list.
"$PYTHON" -m PyInstaller --noconfirm --clean --onefile \
    --name ore-mysql \
    --paths . \
    --collect-submodules mysqlrec \
    --collect-submodules cli \
    --collect-submodules core \
    mysqlrec/__main__.py

echo "Built: dist/ore-mysql"
echo "Smoke test: ./dist/ore-mysql help"
echo "Version:    ./dist/ore-mysql --version"
