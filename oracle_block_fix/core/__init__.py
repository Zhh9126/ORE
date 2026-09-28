"""core package: block parsing layer.

Exposes the three main building blocks used by every other layer:
BlockIO, OracleBlock, DatafileHeader.
"""
from __future__ import annotations

from core import constants as C
from core.blockio import BlockIO
from core.oracle import OracleBlock
from core.header import DatafileHeader

__all__ = [
    "C",
    "BlockIO",
    "OracleBlock",
    "DatafileHeader",
]
