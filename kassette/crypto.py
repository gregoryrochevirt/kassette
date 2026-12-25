"""Mots de passe (scrypt), TOTP (RFC 6238) et chiffrement des secrets d'un fichier de configuration.

Chiffrement des secrets : phrase de passe (12 caractères au moins) → scrypt N=2^15 r=8 p=1 → clé AES-256-GCM,
AAD « kassette-config-file-1 » (même construction que kstore).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets as _secrets
import struct
import time

from .model import EncryptedSecrets, Secrets

AAD = b'kassette-config-file-1'


def hash_password(pw: str, salt: bytes | None = None) -> str:
    if len(pw) < 12:
        raise ValueError('password: 12 characters at least')
    salt = salt or os.urandom(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 << 20, dklen=32)
    return f'scrypt$15$8$1${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}'


def check_password(pw: str, stored: str | None) -> bool:
    try:
        _, n, r, p, salt, dk = (stored or '').split('$')
        calc = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=2 ** int(n), r=int(r), p=int(p),
                              maxmem=64 << 20, dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


def totp_new() -> str:
    return base64.b32encode(os.urandom(20)).decode()


def totp_at(secret: str, t: int) -> str:
    key = base64.b32decode(secret + '=' * (-len(secret) % 8))
    h = hmac.new(key, struct.pack('>Q', t // 30), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f'{(struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}'


def totp_check(secret: str | None, code: str, now: int | None = None) -> bool:
    if not secret or not code or not code.isdigit() or len(code) != 6:
        return False
    now = int(time.time()) if now is None else now
    return any(hmac.compare_digest(totp_at(secret, now + d * 30), code) for d in (-1, 0, 1))


def otpauth_uri(secret: str, user: str, host: str) -> str:
    from urllib.parse import quote
    return (f'otpauth://totp/{quote("kassette (" + host + "):" + user)}?secret={secret}'
            f'&issuer=kassette&algorithm=SHA1&digits=6&period=30')


def chap_secret() -> str:
    """16 caractères base64 = 96 bits aléatoires (maximum accepté par l'initiateur Windows : 16 caractères)."""
    return base64.b64encode(os.urandom(12)).decode()


def token() -> str:
    return _secrets.token_urlsafe(32)


def _key(passphrase: str, salt: bytes) -> bytes:
    if len(passphrase) < 12:
        raise ValueError('passphrase: 12 characters at least')
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 << 20, dklen=32)


def encrypt_secrets(sec: Secrets, passphrase: str, salt: bytes | None = None,
                    nonce: bytes | None = None) -> EncryptedSecrets:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt = salt or os.urandom(16)
    nonce = nonce or os.urandom(12)
    raw = json.dumps(sec.model_dump(exclude_none=True), sort_keys=True, separators=(',', ':')).encode()
    ct = AESGCM(_key(passphrase, salt)).encrypt(nonce, raw, AAD)
    return EncryptedSecrets(salt=base64.b64encode(salt).decode(), nonce=base64.b64encode(nonce).decode(),
                            ct=base64.b64encode(ct).decode())


def decrypt_secrets(enc: EncryptedSecrets | None, passphrase: str | None) -> Secrets:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if enc is None:
        return Secrets()
    if not passphrase:
        raise ValueError('the file holds encrypted secrets: passphrase required')
    try:
        raw = AESGCM(_key(passphrase, base64.b64decode(enc.salt))).decrypt(
            base64.b64decode(enc.nonce), base64.b64decode(enc.ct), AAD)
    except InvalidTag:
        raise ValueError('wrong passphrase or altered secrets') from None
    return Secrets.model_validate(json.loads(raw))
