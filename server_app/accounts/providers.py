"""Provider names and Apple's server-side signing-key configuration."""
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.exceptions import ImproperlyConfigured


SIGNIN_SERVICES = (("google", "Google"), ("microsoft", "Microsoft"), ("apple", "Apple"))


def apple_app_from_environment(base_dir, environ=None):
    environ = os.environ if environ is None else environ
    client_id, team_id, key_id, filename = (
        environ.get(name, "").strip()
        for name in ("APPLE_CLIENT_ID", "APPLE_TEAM_ID", "APPLE_KEY_ID", "APPLE_PRIVATE_KEY_PATH")
    )
    if not all((client_id, team_id, key_id, filename)):
        return None
    path = Path(filename).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    try:
        certificate = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise ImproperlyConfigured("APPLE_PRIVATE_KEY_PATH must point to a readable Apple .p8 private key.") from None
    try:
        key = serialization.load_pem_private_key(certificate.encode("utf-8"), password=None)
        valid = isinstance(key, ec.EllipticCurvePrivateKey) and isinstance(key.curve, ec.SECP256R1)
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise ImproperlyConfigured("APPLE_PRIVATE_KEY_PATH must contain an unencrypted P-256 Apple .p8 private key.")
    # allauth calls Apple's Key ID `secret`, and its Team ID `key`.
    return {"client_id": client_id, "secret": key_id, "key": team_id,
            "settings": {"certificate_key": certificate}}
