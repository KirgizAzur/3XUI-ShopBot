"""Пакет ShopBot.

При импорте пакета подхватываем переменные из ``.env`` в корне проекта,
чтобы они были доступны всем модулям (в том числе при обычном запуске
``python -m shop_bot`` без systemd/Docker).
"""

from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover - зависимость обязательна
        return

    root = os.getenv("SHOPBOT_ROOT")
    if root:
        project_root = Path(root).expanduser()
    else:
        # src/shop_bot/__init__.py -> корень проекта
        project_root = Path(__file__).resolve().parents[2]

    env_file = project_root / ".env"
    if env_file.is_file():
        load_dotenv(env_file, override=False)


_load_dotenv()
