"""Read-only, bounded filesystem view inside a disk image or device."""
import os


class ImageSlice:
    """Expose filesystem-relative seek/read without reading adjacent partitions."""

    def __init__(self, path, offset=0, length=None):
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise ValueError('image offset must be a nonnegative integer')
        if length is not None and (not isinstance(length, int) or
                                   isinstance(length, bool) or length <= 0):
            raise ValueError('image length must be a positive integer')
        self._file = open(path, 'rb')
        try:
            size = self._file.seek(0, os.SEEK_END)
            if offset >= size or (length is not None and length > size - offset):
                raise ValueError('filesystem view exceeds source image size')
            self.offset = offset
            self.length = size - offset if length is None else length
            self._position = 0
            self._file.seek(offset)
        except Exception:
            self._file.close()
            raise

    def seek(self, offset, whence=os.SEEK_SET):
        if whence == os.SEEK_SET:
            position = offset
        elif whence == os.SEEK_CUR:
            position = self._position + offset
        elif whence == os.SEEK_END:
            position = self.length + offset
        else:
            raise ValueError('invalid seek origin')
        if position < 0 or position > self.length:
            raise ValueError('seek outside filesystem view')
        self._file.seek(self.offset + position)
        self._position = position
        return position

    def tell(self):
        return self._position

    def read(self, size=-1):
        remaining = self.length - self._position
        size = remaining if size is None or size < 0 else min(size, remaining)
        data = self._file.read(size)
        self._position += len(data)
        return data

    def close(self):
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
