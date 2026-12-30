"""本机 KeyVault：Provider Key 加密落库（决策 3）。

设计约束：
- 不新增 pip 依赖（用户环境只有 vision_models / cw-awq 两套已固化环境）；
- 主密钥来自 CW_KEYVAULT_PASSPHRASE，或 data_dir()/keyvault.key（0600）；
- 标准库实现 CTR（HMAC-SHA256 keystream）+ Encrypt-then-MAC，
  加密与完整性标签分开存放，篡改即拒绝解密；
- Key 不进日志 / 事件 / SSE / 异常信息，API 只回显 ****。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from pathlib import Path

_PBKDF2_ITERATIONS = 200_000
_SALT = b"caption-workbench/keyvault/v1"
_ENC_LABEL = b"enc"
_MAC_LABEL = b"mac"
_KEY_FILE = "keyvault.key"


class KeyVaultError(Exception):
    """不携带明文、不携带密钥路径以外的敏感信息的结构化错误。"""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text.encode("ascii"))


def _derive(master: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", master, _SALT, _PBKDF2_ITERATIONS, dklen=32)


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(key, _ENC_LABEL + nonce + counter.to_bytes(4, "big"),
                         hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


class KeyVault:
    def __init__(self, data_root: Path, passphrase: str | None = None) -> None:
        self.data_root = Path(data_root)
        self._passphrase = passphrase if passphrase is not None else os.environ.get(
            "CW_KEYVAULT_PASSPHRASE")
        self._key: bytes | None = None
        self.degraded_reason: str | None = None

    @property
    def available(self) -> bool:
        return self._ensure_key() is not None

    def _ensure_key(self) -> bytes | None:
        if self._key is not None:
            return self._key
        try:
            if self._passphrase:
                master = self._passphrase.encode("utf-8")
            else:
                self.data_root.mkdir(parents=True, exist_ok=True)
                kf = self.data_root / _KEY_FILE
                if kf.exists():
                    master = kf.read_bytes()
                else:
                    master = os.urandom(32)
                    kf.write_bytes(master)
                    try:
                        kf.chmod(0o600)
                    except OSError:
                        pass
            self._key = _derive(master)
            self.degraded_reason = None
        except OSError as e:
            # 主密钥不可用 → 降级为「未配置」，不阻塞服务启动
            self.degraded_reason = f"keyvault 主密钥不可用：{type(e).__name__}"
            return None
        return self._key

    def encrypt(self, plaintext: str) -> tuple[str, str, str]:
        key = self._ensure_key()
        if key is None:
            raise KeyVaultError("KeyVault 未就绪，无法加密保存")
        nonce = os.urandom(16)
        raw = plaintext.encode("utf-8")
        cipher = _xor(raw, _keystream(key, nonce, len(raw)))
        tag = hmac.new(key, _MAC_LABEL + nonce + cipher, hashlib.sha256).digest()
        return _b64(cipher), _b64(nonce), _b64(tag)

    def decrypt(self, enc_value: str, nonce: str, tag: str) -> str:
        key = self._ensure_key()
        if key is None:
            raise KeyVaultError("KeyVault 未就绪，无法解密")
        try:
            cipher, n, t = _unb64(enc_value), _unb64(nonce), _unb64(tag)
        except Exception as e:
            raise KeyVaultError("凭据格式损坏") from e
        expect = hmac.new(key, _MAC_LABEL + n + cipher, hashlib.sha256).digest()
        if not hmac.compare_digest(expect, t):
            raise KeyVaultError("凭据完整性校验失败（可能被篡改或主密钥已更换）")
        return _xor(cipher, _keystream(key, n, len(cipher))).decode("utf-8")

    @staticmethod
    def save_secret(db, provider_id: str, vault: "KeyVault", plaintext: str) -> None:
        enc, nonce, tag = vault.encrypt(plaintext)
        db.execute(
            "INSERT INTO provider_secrets(provider_id, enc_value, nonce, tag, hint, updated_at) "
            "VALUES(?,?,?,?,'****',?) "
            "ON CONFLICT(provider_id) DO UPDATE SET enc_value=excluded.enc_value, "
            "nonce=excluded.nonce, tag=excluded.tag, hint='****', updated_at=excluded.updated_at",
            (provider_id, enc, nonce, tag, time.time()),
        )

    @staticmethod
    def read_secret(db, provider_id: str, vault: "KeyVault") -> str | None:
        rows = db.query(
            "SELECT enc_value, nonce, tag FROM provider_secrets WHERE provider_id=?",
            (provider_id,))
        if not rows:
            return None
        r = rows[0]
        return vault.decrypt(r["enc_value"], r["nonce"], r["tag"])
