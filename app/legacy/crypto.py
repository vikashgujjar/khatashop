"""Cryptography the payment gateway needs, on the Python standard library only (the server cannot
install packages):

* PEM / DER RSA keys (PKCS#1 and PKCS#8 private, SPKI and PKCS#1 public)
* RSA PKCS#1 v1.5 signatures with SHA-256 (RS256)        - openssl_sign / openssl_verify
* RSA-OAEP with SHA-256 and MGF1-SHA-256 (RSA-OAEP-256)  - phpseclib withHash('sha256')->withMGFHash('sha256')
* AES-256-CBC with PKCS#7 padding                        - openssl_encrypt / openssl_decrypt
* AES-256-GCM (96-bit IV, 128-bit tag)                   - phpseclib AES('gcm')
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re

from .php import _INV_SBOX, _SBOX, _decrypt_block, _expand_key, _mul, _xtime


# ------------------------------------------------------------------------------------- base64 ---

def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def b64url_decode(text: str) -> bytes:
    """Base64Url::decode: PHP's base64_decode is lenient about padding."""
    text = text.replace("-", "+").replace("_", "/")
    text = re.sub(r"[^A-Za-z0-9+/]", "", text)
    return base64.b64decode(text + "=" * (-len(text) % 4))


# ---------------------------------------------------------------------------------------- DER ---

def _der_read(data: bytes, pos: int):
    tag = data[pos]
    length = data[pos + 1]
    pos += 2
    if length & 0x80:
        n = length & 0x7F
        length = int.from_bytes(data[pos:pos + n], "big")
        pos += n
    return tag, data[pos:pos + length], pos + length


def _der_children(data: bytes) -> list:
    out, pos = [], 0
    while pos < len(data):
        tag, value, pos = _der_read(data, pos)
        out.append((tag, value))
    return out


def _der_int(value: bytes) -> int:
    return int.from_bytes(value, "big")


class RSAKey:
    def __init__(self, n: int, e: int, d: int | None = None, p: int | None = None, q: int | None = None):
        self.n, self.e, self.d, self.p, self.q = n, e, d, p, q
        self.size = (n.bit_length() + 7) // 8
        if p and q and d:
            self.dp, self.dq, self.qi = d % (p - 1), d % (q - 1), pow(q, -1, p)

    @classmethod
    def from_pem(cls, pem: str) -> "RSAKey":
        body = re.sub(r"-----[^-]+-----|\s", "", pem)
        der = base64.b64decode(body)
        kind = re.search(r"-----BEGIN ([A-Z ]+)-----", pem)
        kind = kind.group(1) if kind else ""
        _, seq, _ = _der_read(der, 0)
        parts = _der_children(seq)
        if kind == "PRIVATE KEY":  # PKCS#8: version, algorithm, OCTET STRING(RSAPrivateKey)
            _, inner, _ = _der_read(parts[2][1], 0)
            parts = _der_children(inner)
            kind = "RSA PRIVATE KEY"
        if kind == "RSA PRIVATE KEY":
            ints = [_der_int(v) for _, v in parts[1:9]]
            n, e, d, p, q = ints[:5]
            return cls(n, e, d, p, q)
        if kind == "PUBLIC KEY":  # SPKI: algorithm, BIT STRING(RSAPublicKey)
            bits = parts[1][1][1:]  # skip the unused-bits byte
            _, inner, _ = _der_read(bits, 0)
            ints = _der_children(inner)
            return cls(_der_int(ints[0][1]), _der_int(ints[1][1]))
        if kind == "RSA PUBLIC KEY":
            return cls(_der_int(parts[0][1]), _der_int(parts[1][1]))
        raise ValueError("Unable to load the key")

    def _private(self, m: int) -> int:
        if self.p and self.q:
            m1 = pow(m % self.p, self.dp, self.p)
            m2 = pow(m % self.q, self.dq, self.q)
            h = (self.qi * (m1 - m2)) % self.p
            return m2 + h * self.q
        return pow(m, self.d, self.n)

    def _public(self, m: int) -> int:
        return pow(m, self.e, self.n)


SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def rs256_sign(key: RSAKey, data: bytes) -> bytes:
    digest = SHA256_PREFIX + hashlib.sha256(data).digest()
    em = b"\x00\x01" + b"\xff" * (key.size - len(digest) - 3) + b"\x00" + digest
    return key._private(int.from_bytes(em, "big")).to_bytes(key.size, "big")


def rs256_verify(key: RSAKey, data: bytes, signature: bytes) -> bool:
    if len(signature) != key.size:
        return False
    em = key._public(int.from_bytes(signature, "big")).to_bytes(key.size, "big")
    digest = SHA256_PREFIX + hashlib.sha256(data).digest()
    expected = b"\x00\x01" + b"\xff" * (key.size - len(digest) - 3) + b"\x00" + digest
    return hmac.compare_digest(em, expected)


def _mgf1(seed: bytes, length: int) -> bytes:
    out, counter = b"", 0
    while len(out) < length:
        out += hashlib.sha256(seed + counter.to_bytes(4, "big")).digest()
        counter += 1
    return out[:length]


def oaep_encrypt(key: RSAKey, message: bytes, label: bytes = b"") -> bytes:
    k, h_len = key.size, 32
    if len(message) > k - 2 * h_len - 2:
        raise ValueError("Message too long")
    l_hash = hashlib.sha256(label).digest()
    db = l_hash + b"\x00" * (k - len(message) - 2 * h_len - 2) + b"\x01" + message
    seed = os.urandom(h_len)
    masked_db = bytes(a ^ b for a, b in zip(db, _mgf1(seed, k - h_len - 1)))
    masked_seed = bytes(a ^ b for a, b in zip(seed, _mgf1(masked_db, h_len)))
    em = b"\x00" + masked_seed + masked_db
    return key._public(int.from_bytes(em, "big")).to_bytes(k, "big")


def oaep_decrypt(key: RSAKey, ciphertext: bytes, label: bytes = b"") -> bytes:
    k, h_len = key.size, 32
    em = key._private(int.from_bytes(ciphertext, "big")).to_bytes(k, "big")
    masked_seed, masked_db = em[1:1 + h_len], em[1 + h_len:]
    seed = bytes(a ^ b for a, b in zip(masked_seed, _mgf1(masked_db, h_len)))
    db = bytes(a ^ b for a, b in zip(masked_db, _mgf1(seed, k - h_len - 1)))
    if em[0] != 0 or db[:h_len] != hashlib.sha256(label).digest():
        raise ValueError("Decryption error")
    rest = db[h_len:].lstrip(b"\x00")
    if not rest or rest[0] != 1:
        raise ValueError("Decryption error")
    return rest[1:]


# ---------------------------------------------------------------------------------------- AES ---

def _encrypt_block(block: bytes, round_keys: list) -> bytes:
    rounds = len(round_keys) - 1
    s = [b ^ k for b, k in zip(block, round_keys[0])]
    for r in range(1, rounds + 1):
        s = [_SBOX[b] for b in s]
        s = [s[((c + row) % 4) * 4 + row] for c in range(4) for row in range(4)]
        if r != rounds:
            out = []
            for c in range(4):
                a = s[4 * c:4 * c + 4]
                out += [
                    _mul(a[0], 2) ^ _mul(a[1], 3) ^ a[2] ^ a[3],
                    a[0] ^ _mul(a[1], 2) ^ _mul(a[2], 3) ^ a[3],
                    a[0] ^ a[1] ^ _mul(a[2], 2) ^ _mul(a[3], 3),
                    _mul(a[0], 3) ^ a[1] ^ a[2] ^ _mul(a[3], 2),
                ]
            s = out
        s = [b ^ k for b, k in zip(s, round_keys[r])]
    return bytes(s)


def aes_cbc_encrypt(data: bytes, key: bytes, iv: bytes) -> bytes:
    """openssl_encrypt($data, 'AES-256-CBC', $key, OPENSSL_RAW_DATA, $iv)"""
    key = (key + b"\0" * 32)[:32]
    iv = (iv + b"\0" * 16)[:16]
    pad = 16 - len(data) % 16
    data += bytes([pad]) * pad
    round_keys = _expand_key(key)
    out, prev = bytearray(), iv
    for i in range(0, len(data), 16):
        block = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        prev = _encrypt_block(block, round_keys)
        out += prev
    return bytes(out)


def _gf_mult(x: int, y: int) -> int:
    r = 0xE1 << 120
    z = 0
    for i in range(127, -1, -1):
        if (y >> i) & 1:
            z ^= x
        x = (x >> 1) ^ r if x & 1 else x >> 1
    return z


def _ghash(h: int, aad: bytes, ciphertext: bytes) -> int:
    def blocks(data: bytes):
        for i in range(0, len(data), 16):
            yield int.from_bytes(data[i:i + 16].ljust(16, b"\0"), "big")

    y = 0
    for b in blocks(aad):
        y = _gf_mult(y ^ b, h)
    for b in blocks(ciphertext):
        y = _gf_mult(y ^ b, h)
    lengths = ((len(aad) * 8) << 64) | (len(ciphertext) * 8)
    return _gf_mult(y ^ lengths, h)


def _gcm_ctr(round_keys, counter: int, data: bytes) -> bytes:
    out = bytearray()
    for i in range(0, len(data), 16):
        counter = (counter & ~0xFFFFFFFF) | ((counter + 1) & 0xFFFFFFFF)
        stream = _encrypt_block(counter.to_bytes(16, "big"), round_keys)
        out += bytes(a ^ b for a, b in zip(data[i:i + 16], stream))
    return bytes(out)


def aes_gcm_encrypt(key: bytes, iv: bytes, plaintext: bytes, aad: bytes) -> tuple[bytes, bytes]:
    round_keys = _expand_key(key)
    h = int.from_bytes(_encrypt_block(b"\0" * 16, round_keys), "big")
    j0 = int.from_bytes(iv + b"\0\0\0\1", "big")
    ciphertext = _gcm_ctr(round_keys, j0, plaintext)
    s = _ghash(h, aad, ciphertext)
    tag = (s ^ int.from_bytes(_encrypt_block(j0.to_bytes(16, "big"), round_keys), "big")).to_bytes(16, "big")
    return ciphertext, tag


def aes_gcm_decrypt(key: bytes, iv: bytes, ciphertext: bytes, aad: bytes, tag: bytes) -> bytes:
    round_keys = _expand_key(key)
    h = int.from_bytes(_encrypt_block(b"\0" * 16, round_keys), "big")
    j0 = int.from_bytes(iv + b"\0\0\0\1", "big")
    s = _ghash(h, aad, ciphertext)
    expected = (s ^ int.from_bytes(_encrypt_block(j0.to_bytes(16, "big"), round_keys), "big")).to_bytes(16, "big")
    if not hmac.compare_digest(expected, tag):
        raise ValueError("Integrity check failed")
    return _gcm_ctr(round_keys, j0, ciphertext)
