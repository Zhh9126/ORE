"""licensing: offline-first license subsystem for PHOENIX (zero 3rd-party).

Layout
------
* ``machine``  - stable hardware machine code (multi-source fingerprint)
* ``rsa_min``  - pure-stdlib RSA (keygen / PKCS#1 v1.5 sign / verify)
* ``license``  - license key format: issue (needs private key) / verify (public)
* ``keys``     - embedded keypair for the shipped build (dev/default vendor keys)
* ``guard``    - startup enforcement for CLI and web

License key format (a single text line, easy to paste or e-mail)::

    PHOENIX1.<b64url(payload JSON)>.<b64url(RSA signature)>

payload = {"product","licensee","machine","expiry","features","issued","ver"}

Verification is fully offline: the embedded RSA public key authenticates the
vendor signature, the machine code ties the key to this exact host, and the
expiry field bounds its lifetime.  No network round-trip is ever required.
"""
