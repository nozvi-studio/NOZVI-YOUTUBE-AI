import json
import os
import time
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ENCRYPTED_TOKEN_PREFIX = "v1:"
OAUTH_TX_COOKIE_NAME = "nozvi_drive_oauth_tx"
OAUTH_TX_TTL_SECONDS = 600

_NONCE_BYTES = 12
_GCM_TAG_BYTES = 16
_OAUTH_TX_AAD = b"nozvi-drive-oauth-tx"


def _decode_aes256_key(key_hex: str) -> bytes:
    cleaned = (key_hex or "").strip()
    if len(cleaned) != 64:
        raise ValueError("Khóa mã hóa không hợp lệ.")
    try:
        raw_key = bytes.fromhex(cleaned)
    except ValueError as err:
        raise ValueError("Khóa mã hóa không hợp lệ.") from err
    if len(raw_key) != 32:
        raise ValueError("Khóa mã hóa không hợp lệ.")
    return raw_key


def encrypt_refresh_token(plaintext: str, user_id: str, key_hex: str) -> str:
    """Encrypt Google OAuth refresh token with AES-256-GCM and AAD=user_id."""
    if not plaintext or not isinstance(plaintext, str):
        raise ValueError("Chuỗi token cần mã hóa không hợp lệ.")
    if not user_id or not isinstance(user_id, str):
        raise ValueError("Mã định danh người dùng không hợp lệ.")

    key = _decode_aes256_key(key_hex)
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(
        nonce,
        plaintext.encode("utf-8"),
        user_id.encode("utf-8"),
    )
    return f"{ENCRYPTED_TOKEN_PREFIX}{(nonce + ciphertext).hex()}"


def decrypt_refresh_token(ciphertext: str, user_id: str, key_hex: str) -> str:
    """Decrypt AES-256-GCM refresh token verifying version prefix and AAD=user_id."""
    if not ciphertext or not isinstance(ciphertext, str):
        raise ValueError("Dữ liệu mã hóa không hợp lệ.")
    if not ciphertext.startswith(ENCRYPTED_TOKEN_PREFIX):
        raise ValueError("Định dạng dữ liệu mã hóa không được hỗ trợ.")
    if not user_id or not isinstance(user_id, str):
        raise ValueError("Mã định danh người dùng không hợp lệ.")

    key = _decode_aes256_key(key_hex)
    hex_body = ciphertext[len(ENCRYPTED_TOKEN_PREFIX) :]
    try:
        blob = bytes.fromhex(hex_body)
    except ValueError as err:
        raise ValueError("Dữ liệu mã hóa bị hỏng.") from err

    if len(blob) < _NONCE_BYTES + _GCM_TAG_BYTES:
        raise ValueError("Dữ liệu mã hóa không đủ độ dài tối thiểu.")

    nonce = blob[:_NONCE_BYTES]
    payload = blob[_NONCE_BYTES:]
    try:
        plain_bytes = AESGCM(key).decrypt(nonce, payload, user_id.encode("utf-8"))
        return plain_bytes.decode("utf-8")
    except (InvalidTag, UnicodeDecodeError) as err:
        raise ValueError("Không thể xác thực dữ liệu mã hóa Google Drive.") from err


def seal_oauth_transaction(payload: dict[str, Any], key_hex: str) -> str:
    """Seal short-lived OAuth PKCE/state transaction payload for HttpOnly cookie."""
    if not isinstance(payload, dict):
        raise ValueError("Dữ liệu phiên xác thực không hợp lệ.")
    key = _decode_aes256_key(key_hex)
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, encoded, _OAUTH_TX_AAD)
    return f"{ENCRYPTED_TOKEN_PREFIX}{(nonce + ciphertext).hex()}"


def unseal_oauth_transaction(token: str, key_hex: str) -> dict[str, Any]:
    """Unseal and validate OAuth PKCE/state cookie payload."""
    if not token or not isinstance(token, str) or not token.startswith(ENCRYPTED_TOKEN_PREFIX):
        raise ValueError("Phiên xác thực Google Drive không hợp lệ.")

    key = _decode_aes256_key(key_hex)
    hex_body = token[len(ENCRYPTED_TOKEN_PREFIX) :]
    try:
        blob = bytes.fromhex(hex_body)
    except ValueError as err:
        raise ValueError("Phiên xác thực Google Drive không hợp lệ.") from err

    if len(blob) < _NONCE_BYTES + _GCM_TAG_BYTES:
        raise ValueError("Phiên xác thực Google Drive không hợp lệ.")

    nonce = blob[:_NONCE_BYTES]
    payload = blob[_NONCE_BYTES:]
    try:
        raw = AESGCM(key).decrypt(nonce, payload, _OAUTH_TX_AAD)
        data = json.loads(raw.decode("utf-8"))
    except (InvalidTag, UnicodeDecodeError, json.JSONDecodeError) as err:
        raise ValueError("Phiên xác thực Google Drive không hợp lệ.") from err

    if not isinstance(data, dict):
        raise ValueError("Phiên xác thực Google Drive không hợp lệ.")

    exp = data.get("exp")
    if not isinstance(exp, (int, float)) or float(exp) <= time.time():
        raise ValueError("Phiên xác thực Google Drive đã hết hạn. Vui lòng thử kết nối lại.")

    return data


def encrypt_secret(plaintext: str, purpose: str, key_hex: str) -> str:
    """Encrypt an application secret (such as a third-party API key) with AES-256-GCM."""
    if not plaintext or not isinstance(plaintext, str):
        raise ValueError("Chuỗi bí mật cần mã hóa không hợp lệ.")
    if not purpose or not isinstance(purpose, str):
        raise ValueError("Ngữ cảnh mã hóa không hợp lệ.")
    key = _decode_aes256_key(key_hex)
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(
        nonce,
        plaintext.encode("utf-8"),
        purpose.encode("utf-8"),
    )
    return f"{ENCRYPTED_TOKEN_PREFIX}{(nonce + ciphertext).hex()}"


def decrypt_secret(ciphertext: str, purpose: str, key_hex: str) -> str:
    """Decrypt an AES-256-GCM encrypted application secret verifying version prefix and AAD."""
    if not ciphertext or not isinstance(ciphertext, str):
        raise ValueError("Dữ liệu mã hóa không hợp lệ.")
    if not ciphertext.startswith(ENCRYPTED_TOKEN_PREFIX):
        raise ValueError("Định dạng dữ liệu mã hóa không được hỗ trợ.")
    if not purpose or not isinstance(purpose, str):
        raise ValueError("Ngữ cảnh mã hóa không hợp lệ.")

    key = _decode_aes256_key(key_hex)
    hex_body = ciphertext[len(ENCRYPTED_TOKEN_PREFIX) :]
    try:
        blob = bytes.fromhex(hex_body)
    except ValueError as err:
        raise ValueError("Dữ liệu mã hóa bị hỏng.") from err

    if len(blob) < _NONCE_BYTES + _GCM_TAG_BYTES:
        raise ValueError("Dữ liệu mã hóa không đủ độ dài tối thiểu.")

    nonce = blob[:_NONCE_BYTES]
    payload = blob[_NONCE_BYTES:]
    try:
        plain_bytes = AESGCM(key).decrypt(nonce, payload, purpose.encode("utf-8"))
        return plain_bytes.decode("utf-8")
    except (InvalidTag, UnicodeDecodeError) as err:
        raise ValueError("Không thể giải mã khóa API đã lưu.") from err
