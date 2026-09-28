"""licensing.keys: vendor RSA public key embedded in the shipped build.

Only the **public** half is embedded: verification happens on the customer
machine, signing stays with the vendor (``licgen --private vendor_private.pem``).

To rotate keys for your own deployment: run ``oracle_block_fix.py lickeygen``
(replace this PUBLIC block with the new public key) and keep the private half
secret.  A leaked public key is harmless; a leaked private key lets anyone
forge licenses for your build.
"""
from __future__ import annotations

from licensing.rsa_min import parse_key

_VENDOR_PUBLIC = """
-----BEGIN PHOENIX RSA PUBLIC KEY-----
Yml0cz04MDAsZT0xMDAwMSxuPWM4OGNmOTNlYzg2NDFiYTViMzBjZWRiNzdhZGUy
MWM0MzNjNzA0MDY2MzlkMmU1MDNmY2NmNWY5Zjc4YzFiYWU0ZDZiNTMxMTY1YmM4
ZmYwMzExMmUwYzdmYTYzNWQ4YmMxMzlkYzA2NGFkZjZkMDZmNjQ5YjRhOGNiNmEw
MGQ4YTgzYjc5NWUxMDU0YTA0ZWJiMTQwYmI5NjU4OTY2NGZjNWNmMzQ0NWI5MmJl
YzQzMmU2MDQ3MjgxN2JlNDMxMDQxYmM5MDkwNWUyZDdlZmRhNGMxYjhjZGYzZmI4
NjU5ZDU0MTRkZjkyNmViZDQxNThiM2NiMmJkMGNmYzk0YWJiNmYzYTU4YzI2Y2Rm
YTExOThkYzhmMDNkODBiNjVhYTVhOWU4ZDU0YmE1NDFiZWUwNDkzMDIyNmFiYTZl
MTMzM2ZlMzExMWMwODQzMDg4ODZkMWM5Mzk5OWNjNmViYTRmMDk0MWYxNzRjZmRl
NzU2NGE0NTk2MDNjOGZmMTU4ZDQ0NWM5MmM5MDlkM2FlZDkwMjBkNmIzYzQyM2U1
YjM0ZTAzZDM0N2JhZjY3OTVjZmJhNWFiOTQwMjIwZGQ0YWFmOThiOWQ5ZDM4ODE2
OTFjMGE0ODg5MDMyYjM0MTk5OTNiNjEzMDlhM2Y5OTE1OTk0MWFjNDczZGM3NjE1
ZjBm
-----END PHOENIX RSA PUBLIC KEY-----
"""

VENDOR_PUBLIC = parse_key(_VENDOR_PUBLIC)
