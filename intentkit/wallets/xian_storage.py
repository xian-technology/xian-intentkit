"""Protect compatibility-runtime wallet backups with the v4 server keyring."""

import base64
import json
import os
import re
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from intentkit.config.config import config


def _keys() -> dict[str, AESGCM]:
    keys = {}
    for entry in (config.load("ENCRYPTION_KEYS", "") or "").split(","):
        name, _, encoded = entry.strip().partition(":")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", name) or name in keys:
            raise ValueError("Configure ENCRYPTION_KEYS before creating a Xian wallet.")
        key = base64.b64decode(encoded, validate=True)
        if len(key) != 32:
            raise ValueError("Xian wallet encryption requires a 32-byte key.")
        keys[name] = AESGCM(key)
    return keys


def seal_wallet(data: dict[str, Any]) -> str:
    """Match server/secret's enc:v1 format. The first configured key seals new rows."""
    name, cipher = next(iter(_keys().items()))
    nonce = os.urandom(12)
    ciphertext = cipher.encrypt(nonce, json.dumps(data).encode(), None)
    value = base64.urlsafe_b64encode(nonce + ciphertext).decode().rstrip("=")
    return f"enc:v1:{name}:{value}"


def load_wallet(value: str) -> dict[str, Any]:
    if not value.startswith("enc:v1:"):
        data = json.loads(value)
        if "private_key" not in data or "master_seed" in data:
            raise ValueError("Expected an encrypted Xian account backup.")
        return data
    _, _, name, encoded = value.split(":", 3)
    cipher = _keys().get(name)
    if cipher is None:
        raise ValueError("Missing encryption key for stored Xian wallet.")
    raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    return json.loads(cipher.decrypt(raw[:12], raw[12:], None))
