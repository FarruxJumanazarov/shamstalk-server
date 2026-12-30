"""Signatures of the official Shams Talk: updates and the list of verified servers.
Only the public keys are here; the private ones never leave the publisher's computer."""
import base64
import json

UPDATE_PUB = "fe47be93c55cda31663bfd8b6d36306d2964e9fcddcf6cc072cafb5891fde56f"
VERIFY_PUB = "09c12e4e5440f0d93fbf27d00f14e76849395c60be6d44fb230a0e71a233917b"
UPDATE_FIELDS = ("version", "sha256", "size", "auto", "notes", "notes_ru")


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def check(pub_hex, data, sig_b64):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(base64.b64decode(sig_b64), data)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def update_part(info):
    return canon({k: info.get(k) for k in UPDATE_FIELDS})


def update_ok(info):
    """True only for an update signed with our key: a broken or foreign server cannot send a program."""
    return bool(info and info.get("sig")) and check(UPDATE_PUB, update_part(info), info["sig"])


def verified_ok(blob):
    """The decoded list of verified servers, or None when its signature is wrong."""
    if not isinstance(blob, dict) or not isinstance(blob.get("data"), str):
        return None
    if not check(VERIFY_PUB, blob["data"].encode(), blob.get("sig", "")):
        return None
    try:
        d = json.loads(blob["data"])
    except ValueError:
        return None
    return d if isinstance(d, dict) and isinstance(d.get("servers"), list) else None
