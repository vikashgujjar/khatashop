"""The parts of the Juspay "expresscheckout-php-sdk" 2.0.0 the old app used, against HDFC SmartGateway.

Encrypted calls (JuspayJWT): the JSON body is signed (JWS, RS256, our private key, header
{"alg":"RS256","kid":<key id>}), the signed parts are wrapped as {"header","payload","signature"},
that is encrypted (JWE, RSA-OAEP-256 + A256GCM, the gateway's public key, header
{"alg":"RSA-OAEP-256","enc":"A256GCM","kid":<key id>}) and sent as
{"header","encryptedKey","iv","encryptedPayload","tag"}. Answers come back the same way.
Answer keys are camelised (payment_links -> paymentLinks), as JuspayResponse does.
"""
from __future__ import annotations

import base64
import json as _json
import socket
import ssl
import urllib.error
import urllib.request

from ..core import g
from . import crypto
from .php import json_decode, to_str

API_VERSION = "2016-10-27"
SDK_VERSION = "2.0.0"


class JuspayException(Exception):
    def __init__(self, http_code, status, error_code, error_message):
        super().__init__(error_message or "")
        self.http_code, self.status, self.error_code, self.error_message = http_code, status, error_code, error_message


def _php_json(value) -> str:
    from . import phpjson
    return phpjson.dumps(value)


class JuspayJWT:
    def __init__(self, key_id: str, public_pem: str, private_pem: str):
        self.key_id = key_id
        self.public_key = crypto.RSAKey.from_pem(public_pem)
        self.private_key = crypto.RSAKey.from_pem(private_pem)

    def prepare(self, payload: str) -> str:
        try:
            header = crypto.b64url_encode(_php_json({"alg": "RS256", "kid": self.key_id}).encode())
            body = crypto.b64url_encode(payload.encode())
            signature = crypto.b64url_encode(crypto.rs256_sign(self.private_key, f"{header}.{body}".encode()))
            signed = f'{{"header":"{header}","payload":"{body}","signature":"{signature}"}}'
            jwe_header = crypto.b64url_encode(_php_json({"alg": "RSA-OAEP-256", "enc": "A256GCM", "kid": self.key_id}).encode())
            import os
            cek, iv = os.urandom(32), os.urandom(12)
            ciphertext, tag = crypto.aes_gcm_encrypt(cek, iv, signed.encode(), jwe_header.encode())
            encrypted_key = crypto.oaep_encrypt(self.public_key, cek)
            return (f'{{"header":"{jwe_header}","encryptedKey":"{crypto.b64url_encode(encrypted_key)}",'
                    f'"iv":"{crypto.b64url_encode(iv)}","encryptedPayload":"{crypto.b64url_encode(ciphertext)}",'
                    f'"tag":"{crypto.b64url_encode(tag)}"}}')
        except Exception as exc:  # noqa: BLE001
            raise JuspayException(-1, "ERROR", "jwt_error", str(exc)) from exc

    def consume(self, body: str) -> str:
        try:
            outer = _json.loads(body)
            cek = crypto.oaep_decrypt(self.private_key, crypto.b64url_decode(outer["encryptedKey"]))
            plain = crypto.aes_gcm_decrypt(cek, crypto.b64url_decode(outer["iv"]),
                                           crypto.b64url_decode(outer["encryptedPayload"]),
                                           outer["header"].encode(), crypto.b64url_decode(outer["tag"]))
            signed = _json.loads(plain.decode("utf-8"))
            signing_input = f"{signed['header']}.{signed['payload']}".encode()
            if not crypto.rs256_verify(self.public_key, signing_input, crypto.b64url_decode(signed["signature"])):
                raise JuspayException(-1, "ERROR", "jws_error", "unable to verify token")
            return crypto.b64url_decode(signed["payload"]).decode("utf-8")
        except JuspayException as exc:
            raise JuspayException(-1, "ERROR", "jwt_error", exc.error_message) from exc
        except Exception as exc:  # noqa: BLE001
            raise JuspayException(-1, "ERROR", "jwt_error", str(exc)) from exc


def service_call(base_url: str, path: str, params: dict, jwt: JuspayJWT, merchant_id: str | None,
                 customer_id: str | None, connect_timeout: int = 15, read_timeout: int = 30):
    """JuspayEntity::makeServiceCall for an encrypted JSON POST."""
    headers = {"version": API_VERSION, "Content-Type": "application/json", "User-Agent": SDK_VERSION,
               "Authorization": "Basic " + base64.b64encode(b":").decode()}
    if merchant_id:
        headers["x-merchantid"] = to_str(merchant_id)
    if customer_id:
        headers["x-customerid"] = to_str(customer_id)
    body = jwt.prepare(_php_json(params))
    req = urllib.request.Request(base_url + path, data=body.encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=read_timeout, context=ssl.create_default_context()) as resp:
            code, text = resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        code, text = exc.code, exc.read().decode("utf-8", "replace")
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
        raise JuspayException(-1, "connection_error", "connection_error", str(getattr(exc, "reason", exc))) from exc
    if 200 <= code < 300:
        return json_decode(jwt.consume(text), assoc=True)
    data = json_decode(text, assoc=True)
    status = error_code = error_message = None
    if isinstance(data, dict):
        status, error_code, error_message = data.get("status"), data.get("error_code"), data.get("error_message")
    if code in (400, 404):
        raise JuspayException(code, status, error_code, error_message)
    if code == 401:
        raise JuspayException(code, status, error_code, error_message)
    raise JuspayException(code, "internal_error", "internal_error", "Something went wrong.")


def camelize(value):
    """JuspayEntity::camelizeArrayKeysRecursive"""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            words = str(k).replace("_", " ").split(" ")
            key = "".join(w[:1].upper() + w[1:] for w in words)
            key = key[:1].lower() + key[1:]
            out[int(key) if key.isdigit() and not (len(key) > 1 and key.startswith("0")) else key] = camelize(v)
        return out
    if isinstance(value, list):
        return [camelize(v) for v in value]
    return value


def result() -> dict:
    """JuspayResponse::$result: one store per request that every answer is merged into."""
    store = g.get("_juspay_result")
    if store is None:
        store = {}
        g._juspay_result = store
    return store


def remember(response) -> dict:
    """new JuspayResponse($response)"""
    store = result()
    if isinstance(response, dict):
        store.update(camelize(response))
    return store
