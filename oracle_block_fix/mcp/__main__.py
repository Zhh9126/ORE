"""``python -m mcp`` shim - the implementation lives in :mod:`mcp.cli`."""
import sys

from mcp.cli import main

if __name__ == "__main__":
    sys.exit(main())
