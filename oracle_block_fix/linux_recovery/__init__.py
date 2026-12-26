"""linux_recovery: OS-level (filesystem) data recovery after accidental
deletion on Linux - the counterpart to the project's database-level recovery.

Modules:
  * ext4_undelete - pure-Python ext4 unlinked-inode scanner + file rebuild
  * carve         - content carving (file-signature scan) for files whose
                    inode the kernel already truncated on delete
  * lsof_recover  - recover files still held open by a process via /proc
  * safety        - freeze-the-disk / image helpers (the "stop the bleeding"
                    workflow from a real rm -rf incident)

All three are exercised by tests/test_linux_recovery.py against real
mkfs.ext4 images (mounted over loop, files written, rm -rf'd, then scanned)
- no mocks for the on-disk part.
"""
from __future__ import annotations

from .ext4_undelete import Ext4Undelete, Inode, EXT4_EXTENTS_FL, EXTENT_MAGIC
from .carve import (ContentCarver, Signature, SIGNATURES,
                    carve as carve_file, carve_source)
from .lsof_recover import LsofRecovery, list_deleted, recover_fd, recover_all
from .safety import (remount_readonly, set_block_readonly,
                     create_lvm_snapshot, dd_image, make_image,
                     have_lvm)

__all__ = [
    "Ext4Undelete", "Inode", "EXT4_EXTENTS_FL", "EXTENT_MAGIC",
    "ContentCarver", "Signature", "SIGNATURES", "carve_file", "carve_source",
    "LsofRecovery", "list_deleted", "recover_fd", "recover_all",
    "remount_readonly", "set_block_readonly", "create_lvm_snapshot",
    "dd_image", "make_image", "have_lvm",
]
