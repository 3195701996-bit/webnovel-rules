"""Use Android's JCA for NTLM's key exchange when its OpenSSL omits RC4.

This is not an SMB encryption fallback: smbprotocol still negotiates SMB 3 AES.
Only pyspnego 0.13's small RC4 handle interface is adapted, once before use.
"""
import sys
from threading import Lock

from .private_dav import DavError

_lock = Lock()
_prepared = False


class AndroidRC4Handle:
    def __init__(self, key):
        from java import jclass
        self._key = bytes(key)
        self._cipher = jclass("javax.crypto.Cipher").getInstance("ARC4/ECB/NoPadding")
        self._spec = jclass("javax.crypto.spec.SecretKeySpec")(self._key, "ARC4")
        self.reset()

    def update(self, data):
        return bytes(self._cipher.update(data) or b"") if data else b""

    def reset(self):
        self._cipher.init(1, self._spec)  # Cipher.ENCRYPT_MODE


def prepare():
    global _prepared
    with _lock:
        if _prepared:
            return
        from cryptography.exceptions import UnsupportedAlgorithm
        from spnego._ntlm_raw import crypto
        try:
            crypto.RC4Handle(bytes(16))
        except UnsupportedAlgorithm:
            # Do not override a desktop administrator's OpenSSL crypto policy.
            if not hasattr(sys, "getandroidapilevel"):
                raise DavError("此环境缺少 SMB 账号认证所需的密码算法", 503) from None
            try:
                # RFC 6229 section 2: 40-bit key, offsets 0 and 16. Check
                # incremental state and reset before changing the dependency.
                handle = AndroidRC4Handle(bytes.fromhex("0102030405"))
                expected = bytes.fromhex("b2396305f03dc027ccc3524a0a1118a86982944f18fc82d589c403a47a0d0919")
                if handle.update(bytes(7)) + handle.update(bytes(25)) != expected:
                    raise ValueError("RC4 known-answer mismatch")
                handle.reset()
                if handle.update(bytes(32)) != expected or handle.update(b"") != b"":
                    raise ValueError("RC4 state mismatch")
            except Exception:
                raise DavError("此 Android 设备无法完成 SMB 账号认证", 503) from None
            crypto.RC4Handle = AndroidRC4Handle
        _prepared = True
