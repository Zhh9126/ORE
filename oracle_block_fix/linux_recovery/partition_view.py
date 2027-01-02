"""Bounded read-only view of a partition in a regular disk image."""
import os
import stat

class PartitionView:
    def __init__(self, path, offset, length):
        if not isinstance(offset, int) or not isinstance(length, int) or offset < 0 or length <= 0:
            raise ValueError("invalid partition bounds")
        self._file = open(path, "rb")
        try:
            info = os.fstat(self._file.fileno())
            if not stat.S_ISREG(info.st_mode) or offset + length > info.st_size:
                raise ValueError("partition exceeds regular image")
        except Exception:
            self._file.close()
            raise
        self.offset, self.length, self.pos = offset, length, 0

    def seek(self, offset, whence=0):
        if whence not in (0, 1, 2):
            raise ValueError("invalid seek mode")
        pos = offset + (0, self.pos, self.length)[whence]
        if pos < 0:
            raise ValueError("negative partition seek")
        self.pos = pos
        return pos

    def tell(self):
        if self._file.closed:
            raise ValueError("closed partition")
        return self.pos

    def read(self, size=-1):
        if self._file.closed:
            raise ValueError("closed partition")
        remaining = max(0, self.length - self.pos)
        size = remaining if size < 0 else min(size, remaining)
        if not size:
            return b""
        self._file.seek(self.offset + self.pos)
        data = self._file.read(size)
        if len(data) != size:
            raise OSError("partition image truncated during read")
        self.pos += len(data)
        return data

    def close(self):
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
