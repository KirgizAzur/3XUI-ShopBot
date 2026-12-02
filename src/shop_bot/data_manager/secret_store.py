"""Прозрачное шифрование паролей в SQLite.

Ключ выводится из переменной окружения SHOPBOT_SECRET_KEY (или файла-ключа),
поэтому в users.db пароли панели и SSH лежат в виде `enc:v1:...`.
"""
import base64
import hashlib
import logging
import os

try:
    from cryptography.fernet import Fernet, InvalidToken
    _CRYPTO_OK = True
except Exception:  # pragma: no cover
    _CRYPTO_OK = False

logger = logging.getLogger(__name__)

PREFIX = "enc:v1:"
SECRET_SETTING_KEYS = {"panel_password"}
SECRET_COLUMNS = ("host_pass", "ssh_password")

try:
    from shop_bot.runtime_config import PROJECT_ROOT
    _KEY_FILE = str(PROJECT_ROOT / ".shopbot_secret")
except Exception:  # pragma: no cover
    _KEY_FILE = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..", ".shopbot_secret")
    )

_fernet = None


def _load_key() -> bytes:
    raw = (os.getenv("SHOPBOT_SECRET_KEY") or os.getenv("SHOPBOT_ENCRYPTION_KEY") or "").strip()
    if not raw:
        try:
            if os.path.exists(_KEY_FILE):
                with open(_KEY_FILE, "r", encoding="utf-8") as fh:
                    raw = fh.read().strip()
            if not raw:
                raw = base64.urlsafe_b64encode(os.urandom(32)).decode()
                with open(_KEY_FILE, "w", encoding="utf-8") as fh:
                    fh.write(raw)
                try:
                    os.chmod(_KEY_FILE, 0o600)
                except OSError:
                    pass
        except OSError as e:
            logger.error(f"secret_store: не удалось прочитать/создать ключ шифрования: {e}")
            raw = "shopbot-local-fallback"
    return base64.urlsafe_b64encode(hashlib.sha256(raw.encode("utf-8")).digest())


def _cipher():
    global _fernet
    if _fernet is None:
        if not _CRYPTO_OK:
            return None
        _fernet = Fernet(_load_key())
    return _fernet


def is_encrypted(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt_secret(value):
    """Шифрует значение; пустые/уже зашифрованные значения возвращает как есть."""
    if not value or not isinstance(value, str) or is_encrypted(value):
        return value
    cipher = _cipher()
    if cipher is None:
        return value
    try:
        return PREFIX + cipher.encrypt(value.encode("utf-8")).decode("ascii")
    except Exception as e:
        logger.error(f"secret_store: ошибка шифрования: {e}")
        return value


def decrypt_secret(value):
    """Расшифровывает значение; обычный текст возвращает без изменений."""
    if not value or not isinstance(value, str) or not is_encrypted(value):
        return value
    cipher = _cipher()
    if cipher is None:
        return value
    try:
        return cipher.decrypt(value[len(PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken:
        logger.error("secret_store: не удалось расшифровать значение (изменился SHOPBOT_SECRET_KEY?)")
        return value
    except Exception as e:
        logger.error(f"secret_store: ошибка расшифровки: {e}")
        return value


def decrypt_row(row: dict) -> dict:
    """Расшифровывает секретные колонки в строке БД (host_pass, ssh_password)."""
    if not row:
        return row
    for col in SECRET_COLUMNS:
        if row.get(col):
            row[col] = decrypt_secret(row[col])
    return row
