"""Select or combine two read-only 8 KiB captures against a trusted page digest."""
import hashlib
import re

SIZE = 8192


def recover_page(left, right, digest, *, budget=None):
    if not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{64}",digest):
        raise ValueError("expected lowercase page SHA-256")
    for index, data in enumerate((left,right)):
        if len(data) == SIZE and hashlib.sha256(data).hexdigest() == digest:
            return bytes(data), dict(method="copy",copy=index)
    if len(left) != SIZE or len(right) != SIZE:
        raise ValueError("missing or truncated page")
    # Two independent tears can be adjacent, with no common byte separating
    # them. Split at physical sector boundaries as well as disagreement runs.
    if budget is None:
        budget = [4096]
    spans = []
    for pos,(a,b) in enumerate(zip(left,right)):
        if a == b:
            continue
        if spans and spans[-1][1] == pos and pos%512:
            spans[-1][1] += 1
        else:
            spans.append([pos,pos+1])
    def checked(candidate):
        if budget[0] <= 0:
            raise ValueError("page reconstruction budget exhausted")
        budget[0] -= 1
        return hashlib.sha256(candidate).hexdigest() == digest

    if 2 <= len(spans) <= 12:
        for mask in range(1,(1<<len(spans))-1):
            buf, used = bytearray(left), []
            for i,(lo,hi) in enumerate(spans):
                if mask & (1<<i):
                    buf[lo:hi] = right[lo:hi]
                    used.append([lo,hi])
            if checked(buf):
                return bytes(buf),dict(method="disjoint",ranges_from_second=used)
    # A contiguous disagreement can also have an arbitrary byte seam.
    for lo,hi in spans:
        for cut in range(lo+1,hi):
            for first,second,index in ((left,right,0),(right,left,1)):
                buf = first[:cut]+second[cut:]
                if checked(buf):
                    return bytes(buf),dict(method="byte_seam",prefix_copy=index,cut=cut)
    raise ValueError("no matching reconstruction")
