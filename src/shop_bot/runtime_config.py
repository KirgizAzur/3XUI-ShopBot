"""Настройки окружения, общие для всех модулей приложения.

Все значения можно переопределить переменными окружения (или файлом ``.env``
в корне проекта). Значения по умолчанию рассчитаны на локальный/серверный
запуск из каталога проекта, поэтому приложение одинаково работает и в Docker,
и при установке через systemd.
"""

from __future__ import annotations

import os
from pathlib import Path


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _default_project_root() -> Path:
    # src/shop_bot/runtime_config.py -> корень проекта
    return Path(__file__).resolve().parents[2]


# Корень проекта: каталог, в котором лежат pyproject.toml, users.db и backups/.
PROJECT_ROOT = Path(os.getenv("SHOPBOT_ROOT") or _default_project_root()).expanduser()

# Путь к базе данных SQLite.
DB_FILE = Path(os.getenv("SHOPBOT_DB_PATH") or (PROJECT_ROOT / "users.db")).expanduser()

# Каталог для локальных бэкапов базы.
BACKUPS_DIR = Path(
    os.getenv("SHOPBOT_BACKUPS_DIR") or (PROJECT_ROOT / "backups")
).expanduser()

# Веб-панель.
BIND_HOST = os.getenv("SHOPBOT_BIND_HOST", "0.0.0.0").strip() or "0.0.0.0"
PANEL_PORT = _env_int("SHOPBOT_PANEL_PORT", 1488)

# Необязательный второй порт для вебхуков (нужен только при прямом доступе
# без reverse-proxy). 0 — второй слушатель не запускается.
WEBHOOK_PORT = _env_int("SHOPBOT_WEBHOOK_PORT", 0)

# Прямой TLS без Nginx. Если оба пути заданы и файлы существуют — Flask
# поднимается по HTTPS, иначе по HTTP (TLS обычно терминирует Nginx).
SSL_CERT = os.getenv("SHOPBOT_SSL_CERT", "").strip()
SSL_KEY = os.getenv("SHOPBOT_SSL_KEY", "").strip()

# Автоматически запускать Telegram-бота после старта приложения, если в
# настройках уже есть токен, username и ID администратора.
AUTOSTART_BOT = _env_bool("SHOPBOT_AUTOSTART_BOT", False)

# Приложение за reverse-proxy (Nginx). Используется для корректных ссылок.
BEHIND_PROXY = _env_bool("SHOPBOT_BEHIND_PROXY", True)

# Подпуть, на котором опубликована панель (например "/shop").
# Nginx должен срезать префикс и передавать X-Forwarded-Prefix,
# тогда ссылки и статика будут генерироваться с префиксом.
BASE_PATH = (os.getenv("SHOPBOT_BASE_PATH", "") or "").strip()
if BASE_PATH and not BASE_PATH.startswith("/"):
    BASE_PATH = "/" + BASE_PATH
BASE_PATH = BASE_PATH.rstrip("/")


def ssl_context() -> tuple[str, str] | None:
    """Вернуть кортеж (cert, key) для Flask или ``None`` для HTTP."""
    if not SSL_CERT or not SSL_KEY:
        return None
    cert = Path(SSL_CERT).expanduser()
    key = Path(SSL_KEY).expanduser()
    if not cert.is_file() or not key.is_file():
        return None
    return str(cert), str(key)
