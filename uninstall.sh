#!/usr/bin/env bash
#
# Удаление установки ShopBot.
# Это тонкая обёртка над install.sh --uninstall.
#
#   sudo bash uninstall.sh            # удалить службу/контейнер, данные сохранить
#   sudo bash uninstall.sh --purge    # удалить всё, включая users.db и backups

set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd -P)"

if [[ ! -f "${SCRIPT_DIR}/install.sh" ]]; then
    echo "install.sh не найден рядом с uninstall.sh" >&2
    exit 1
fi

exec bash "${SCRIPT_DIR}/install.sh" --uninstall "$@"
