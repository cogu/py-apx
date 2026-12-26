"""Definition packaging helpers: zlib pre-compression, SHA-256 digest, and ECDSA P-256 signing."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import zlib

RMF_SHA256_SIZE = 32
RMF_SIGNATURE_SIZE_ECDSA_P256 = 64


@dataclass(frozen=True)
class PackagedDefinition:
    """Pre-processed APX definition metadata ready to embed into ``apx_static_node_desc_t``.

    Attributes:
        uncompressed_bytes: Canonical logical ``APX/1.3`` UTF-8 definition bytes.
        compressed_bytes: Zlib-wrapped DEFLATE bytes when pre-compression is enabled, or ``None``.
        sha256_digest: 32-byte SHA-256 digest of ``uncompressed_bytes``, or ``None``.
        ecdsa_p256_signature: 64-byte raw big-endian ``(r || s)`` ECDSA P-256 signature, or ``None``.
    """

    uncompressed_bytes: bytes
    compressed_bytes: bytes | None = None
    sha256_digest: bytes | None = None
    ecdsa_p256_signature: bytes | None = None


def compute_definition_sha256(definition_bytes: bytes) -> bytes:
    """Compute the 32-byte SHA-256 digest of logical APX definition bytes.

    Args:
        definition_bytes: Logical uncompressed ``APX/1.3`` UTF-8 definition bytes.

    Returns:
        32-byte raw SHA-256 digest.
    """
    return hashlib.sha256(definition_bytes).digest()


def compress_definition(definition_bytes: bytes, *, level: int = 9) -> bytes:
    """Compress logical APX definition bytes using RFC 1950 zlib-wrapped DEFLATE.

    Args:
        definition_bytes: Logical uncompressed ``APX/1.3`` UTF-8 definition bytes.
        level: Compression level ``0..9`` (defaults to ``9`` for smallest ROM footprint).

    Returns:
        Compressed zlib byte stream compatible with ``c-apx`` static node descriptors.
    """
    return zlib.compress(definition_bytes, level)


def _import_crypto():
    try:
        from cryptography import x509  # pylint: disable=import-outside-toplevel
        from cryptography.exceptions import InvalidSignature  # pylint: disable=import-outside-toplevel
        from cryptography.hazmat.primitives import hashes, serialization  # pylint: disable=import-outside-toplevel
        from cryptography.hazmat.primitives.asymmetric import ec, utils  # pylint: disable=import-outside-toplevel
    except ImportError as exc:
        raise ImportError(
            "ECDSA P-256 definition signing requires the optional 'crypto' dependency: "
            "install with 'pip install py-apx[crypto]'"
        ) from exc
    return x509, InvalidSignature, hashes, serialization, ec, utils


def sign_definition_ecdsa_p256(
    definition_bytes: bytes,
    *,
    private_key_pem: bytes | str | None = None,
    private_key_path: str | Path | None = None,
    password: bytes | None = None,
) -> bytes:
    """Sign logical APX definition bytes with an ECDSA P-256 (SECP256R1) private key.

    Produces a raw 64-byte big-endian ``(r || s)`` signature over ``SHA-256(definition_bytes)``,
    matching ``RMF_SIGNATURE_TYPE_ECDSA_P256`` in ``c-apx``.

    Args:
        definition_bytes: Logical uncompressed ``APX/1.3`` UTF-8 definition bytes.
        private_key_pem: PEM-encoded ECDSA P-256 private key bytes or text.
        private_key_path: Filesystem path to a PEM-encoded ECDSA P-256 private key.
        password: Optional passphrase bytes for encrypted PEM private keys.

    Returns:
        64-byte raw ``(r || s)`` signature.

    Raises:
        ImportError: If ``cryptography`` is not installed.
        ValueError: If neither or both key sources are supplied, or if the key is not ECDSA P-256.
    """
    if (private_key_pem is None) == (private_key_path is None):
        raise ValueError("Specify exactly one of private_key_pem or private_key_path")
    pem_bytes = (
        Path(private_key_path).read_bytes()
        if private_key_path is not None
        else (private_key_pem.encode("utf-8") if isinstance(private_key_pem, str) else private_key_pem)
    )
    assert pem_bytes is not None

    _, _, hashes, serialization, ec, utils = _import_crypto()
    key = serialization.load_pem_private_key(pem_bytes, password=password)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("APX definition signing requires an ECDSA P-256 (SECP256R1) private key")

    der_sig = key.sign(definition_bytes, ec.ECDSA(hashes.SHA256()))
    r_int, s_int = utils.decode_dss_signature(der_sig)
    return r_int.to_bytes(32, "big") + s_int.to_bytes(32, "big")


def verify_definition_ecdsa_p256(
    definition_bytes: bytes,
    signature: bytes,
    *,
    public_key_pem: bytes | str | None = None,
    public_key_path: str | Path | None = None,
) -> bool:
    """Verify a raw 64-byte ECDSA P-256 signature against a PEM public key or X.509 certificate.

    Args:
        definition_bytes: Logical uncompressed ``APX/1.3`` UTF-8 definition bytes.
        signature: 64-byte raw ``(r || s)`` signature.
        public_key_pem: PEM-encoded public key or X.509 certificate bytes or text.
        public_key_path: Filesystem path to a PEM-encoded public key or X.509 certificate.

    Returns:
        ``True`` if ``signature`` is valid for ``definition_bytes``, ``False`` otherwise.

    Raises:
        ImportError: If ``cryptography`` is not installed.
        ValueError: If neither or both key sources are supplied, or if the key is not ECDSA P-256.
    """
    if (public_key_pem is None) == (public_key_path is None):
        raise ValueError("Specify exactly one of public_key_pem or public_key_path")
    if len(signature) != RMF_SIGNATURE_SIZE_ECDSA_P256:
        return False
    pem_bytes = (
        Path(public_key_path).read_bytes()
        if public_key_path is not None
        else (public_key_pem.encode("utf-8") if isinstance(public_key_pem, str) else public_key_pem)
    )
    assert pem_bytes is not None

    x509, invalid_sig_cls, hashes, serialization, ec, utils = _import_crypto()
    if b"BEGIN CERTIFICATE" in pem_bytes:
        pub = x509.load_pem_x509_certificate(pem_bytes).public_key()
    else:
        pub = serialization.load_pem_public_key(pem_bytes)
    if not isinstance(pub, ec.EllipticCurvePublicKey) or not isinstance(pub.curve, ec.SECP256R1):
        raise ValueError("APX signature verification requires an ECDSA P-256 (SECP256R1) public key")

    r_int = int.from_bytes(signature[:32], "big")
    s_int = int.from_bytes(signature[32:], "big")
    der_sig = utils.encode_dss_signature(r_int, s_int)
    try:
        pub.verify(der_sig, definition_bytes, ec.ECDSA(hashes.SHA256()))
        return True
    except invalid_sig_cls:
        return False


def package_definition(
    definition_bytes: bytes,
    *,
    compress: bool = False,
    embed_sha256: bool = False,
    sign_key_path: str | Path | None = None,
    sign_key_pem: bytes | str | None = None,
    sign_key_password: bytes | None = None,
) -> PackagedDefinition:
    """Package logical APX definition bytes with optional compression, SHA-256, and ECDSA P-256 signature.

    When signing is requested, ``sha256_digest`` is always populated automatically alongside the
    signature to satisfy ``c-apx``'s signed static-node descriptor contract.

    Args:
        definition_bytes: Logical uncompressed ``APX/1.3`` UTF-8 definition bytes.
        compress: When ``True``, pre-compress with zlib (level 9) for ROM storage.
        embed_sha256: When ``True``, compute and embed the 32-byte SHA-256 digest.
        sign_key_path: Optional path to a PEM ECDSA P-256 private key.
        sign_key_pem: Optional PEM ECDSA P-256 private key bytes or string.
        sign_key_password: Optional passphrase bytes for encrypted PEM keys.

    Returns:
        Populated :class:`PackagedDefinition`.
    """
    compressed = compress_definition(definition_bytes) if compress else None
    signature: bytes | None = None
    if sign_key_path is not None or sign_key_pem is not None:
        signature = sign_definition_ecdsa_p256(
            definition_bytes,
            private_key_pem=sign_key_pem,
            private_key_path=sign_key_path,
            password=sign_key_password,
        )
    digest = compute_definition_sha256(definition_bytes) if (embed_sha256 or signature is not None) else None
    return PackagedDefinition(
        uncompressed_bytes=definition_bytes,
        compressed_bytes=compressed,
        sha256_digest=digest,
        ecdsa_p256_signature=signature,
    )
