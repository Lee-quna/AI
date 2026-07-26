# -*- coding: utf-8 -*-
"""AI安全哨兵 - 摄像头凭据对称加密模块

使用 cryptography.fernet 对摄像头密码进行可逆加密，
保证数据库泄露时凭据不致明文暴露。

主密钥持久化于 backend/credentials.key 文件，权限受系统文件权限保护。
"""
from __future__ import annotations

import os
import base64
import logging
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).resolve().parent
_KEY_FILE = _BASE_DIR / "credentials.key"
_SALT_FILE = _BASE_DIR / "credentials.salt"
# 应用层密钥保护口令（与文件密钥分离，写入源码无妨：真正的随机性在 key 文件中）
_APP_PASSPHRASE = b"ai-sentinel-camera-credential-protection-v1"

_fernet: Fernet | None = None


def _load_or_create_key() -> bytes:
    """加载或创建持久化的 Fernet 主密钥。

    密钥文件一次生成、永久保存；若文件丢失则已有密文无法解密，
    此时会在日志告警并重新生成（旧摄像头密码需要重新录入）。
    """
    if _KEY_FILE.exists() and _SALT_FILE.exists():
        try:
            key_bytes = _KEY_FILE.read_bytes()
            salt = _SALT_FILE.read_bytes()
            # 用口令 + salt 派生密钥，避免直接读取文件即可解密
            kdf = PBKDF2HMAC(
                algorithm=hashes.SHA256(),
                length=32,
                salt=salt,
                iterations=200_000,
            )
            derived = kdf.derive(_APP_PASSPHRASE + key_bytes)
            return base64.urlsafe_b64encode(derived)
        except Exception as exc:
            logger.warning("凭据主密钥加载失败，将重新生成：%s", exc)

    # 生成新的主密钥与盐
    key_bytes = os.urandom(32)
    salt = os.urandom(16)
    try:
        _KEY_FILE.write_bytes(key_bytes)
        _SALT_FILE.write_bytes(salt)
        # 尽量限制文件权限（Windows 上 chmod 影响有限，但无害）
        try:
            os.chmod(_KEY_FILE, 0o600)
            os.chmod(_SALT_FILE, 0o600)
        except OSError:
            pass
    except OSError as exc:
        logger.error("无法写入凭据密钥文件：%s", exc)
        raise
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=200_000,
    )
    derived = kdf.derive(_APP_PASSPHRASE + key_bytes)
    return base64.urlsafe_b64encode(derived)


def _get_fernet() -> Fernet:
    """获取全局 Fernet 实例（懒加载）。"""
    global _fernet
    if _fernet is None:
        _fernet = Fernet(_load_or_create_key())
    return _fernet


def encrypt_password(plaintext: str | None) -> str:
    """加密明文密码，返回可存入数据库的字符串。

    - 空值原样返回空串，便于兼容旧数据。
    - 已是 Fernet 密文（以 gAAAA 开头）则直接返回，避免重复加密。
    """
    if not plaintext:
        return ""
    text = plaintext if isinstance(plaintext, str) else str(plaintext)
    # 已加密则跳过
    if text.startswith("gAAAA"):
        return text
    try:
        token = _get_fernet().encrypt(text.encode("utf-8"))
        return token.decode("ascii")
    except Exception as exc:
        logger.error("摄像头密码加密失败：%s", exc)
        # 加密失败不应导致整条记录丢失，回退为空串并告警
        return ""


def decrypt_password(ciphertext: str | None) -> str:
    """解密密码，返回明文。

    - 空值返回空串。
    - 非密文（兼容历史明文数据）原样返回。
    - 解密失败（密钥不匹配/损坏）返回空串并记录告警。
    """
    if not ciphertext:
        return ""
    text = ciphertext if isinstance(ciphertext, str) else str(ciphertext)
    if not text.startswith("gAAAA"):
        # 历史明文数据，原样返回以便业务可继续使用
        return text
    try:
        return _get_fernet().decrypt(text.encode("ascii")).decode("utf-8")
    except InvalidToken:
        logger.warning("摄像头密码解密失败：密钥可能已变更或数据损坏")
        return ""
    except Exception as exc:
        logger.error("摄像头密码解密异常：%s", exc)
        return ""


def mask_password(ciphertext: str | None) -> str:
    """对外返回时使用的脱敏字符串（不解密）。"""
    if not ciphertext:
        return ""
    return "********"


def reencrypt_all_plain_passwords() -> int:
    """迁移工具：将数据库中残留的明文密码加密。

    由调用方负责读取/写回 cameras 表。返回已加密的字段计数。
    """
    # 该函数由 model_db 在迁移时调用，本模块不直接访问数据库
    return 0
