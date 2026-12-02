#!/usr/bin/env bash
#
# ShopBot — автоматический установщик.
#
# Режимы:
#   --native   Python venv + systemd + Nginx (по умолчанию)
#   --docker   Docker Compose + Nginx
#
# Примеры:
#   sudo bash install.sh
#   sudo bash install.sh --docker --domain shop.example.com --email admin@example.com --yes
#   sudo bash install.sh --update
#   sudo bash install.sh --uninstall [--purge]
#
# Скрипт рассчитан на Ubuntu/Debian и должен запускаться из каталога проекта
# (рядом с pyproject.toml и src/shop_bot).

set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd -P)"
SERVICE_NAME="shopbot"
STATE_FILE_NAME=".install-state"
NGINX_SITE_NAME="shopbot.conf"
DEFAULT_INSTALL_DIR="/opt/shopbot"

# ---------------------------------------------------------------------------
# Параметры (могут быть переопределены аргументами или переменными окружения)
# ---------------------------------------------------------------------------
MODE="${SHOPBOT_INSTALL_MODE:-}"
ACTION="install"
INSTALL_DIR="${SHOPBOT_INSTALL_DIR:-$DEFAULT_INSTALL_DIR}"
APP_PORT="${SHOPBOT_PORT:-1488}"
DOMAIN="${SHOPBOT_DOMAIN:-}"
EMAIL="${SHOPBOT_EMAIL:-}"
ADMIN_ID="${SHOPBOT_ADMIN_ID:-}"
BOT_TOKEN="${SHOPBOT_BOT_TOKEN:-}"
BOT_USERNAME="${SHOPBOT_BOT_USERNAME:-}"
PANEL_LOGIN="${SHOPBOT_PANEL_LOGIN:-admin}"
PANEL_LOGIN_CLI="false"
[[ -n "${SHOPBOT_PANEL_LOGIN:-}" ]] && PANEL_LOGIN_CLI="true"
BOT_CONFIGURED="false"
PANEL_PASSWORD="${SHOPBOT_PANEL_PASSWORD:-}"
AUTOSTART="true"
AUTOSTART_CLI="false"
ASSUME_YES="false"
SKIP_SSL="false"
FORCE_ENV="false"
PURGE="false"
DC=()

# ---------------------------------------------------------------------------
# Оформление вывода
# ---------------------------------------------------------------------------
if [[ -t 1 ]]; then
    GREEN=$'\033[0;32m'
    YELLOW=$'\033[1;33m'
    CYAN=$'\033[0;36m'
    RED=$'\033[0;31m'
    NC=$'\033[0m'
else
    GREEN=''
    YELLOW=''
    CYAN=''
    RED=''
    NC=''
fi

info() { printf '%b\n' "${GREEN}[+]${NC} $*"; }
warn() { printf '%b\n' "${YELLOW}[!]${NC} $*"; }
step() { printf '\n%b\n' "${CYAN}== $* ==${NC}"; }
die() { printf '%b\n' "${RED}[x] $*${NC}" >&2; exit 1; }

on_error() {
    local code=$?
    printf '\n%b\n' "${RED}Установка прервана (строка ${1}, код ${code}).${NC}" >&2
    printf '%b\n' "Проверьте сообщения выше. Для диагностики:" >&2
    printf '%b\n' "  systemctl status ${SERVICE_NAME}" >&2
    printf '%b\n' "  journalctl -u ${SERVICE_NAME} -n 100 --no-pager" >&2
    exit "$code"
}
trap 'on_error $LINENO' ERR

usage() {
    cat <<EOF
ShopBot installer

Использование:
  sudo bash install.sh [опции]

Режим установки:
  --native              Python venv + systemd + Nginx (по умолчанию)
  --docker              Docker Compose + Nginx

Основные опции:
  --dir PATH            Каталог установки (по умолчанию ${DEFAULT_INSTALL_DIR})
  --domain DOMAIN       Домен панели (A-запись должна указывать на сервер)
  --email EMAIL         Email для Let's Encrypt
  --port PORT           Внутренний порт приложения (по умолчанию 1488)
  --panel-login LOGIN   Логин в веб-панель (по умолчанию admin)
  --panel-password PASS Пароль в веб-панель (по умолчанию генерируется)
  --bot-token TOKEN     Токен Telegram-бота (можно задать позже в панели)
  --bot-username NAME   Username бота без @ (определяется автоматически по токену)
  --admin-id ID         Telegram ID администратора
  --no-autostart        Не запускать бота автоматически после старта
  --skip-ssl            Не получать сертификат Let's Encrypt (оставить HTTP)
  --yes, -y             Не задавать вопросов (нужны --domain и --email)
  --force-env           Перезаписать существующий .env

Обслуживание:
  --update              Обновить код и перезапустить сервис
  --uninstall           Удалить установку (данные сохраняются)
  --purge               Вместе с --uninstall удалить users.db, backups и .env
  -h, --help            Показать эту справку

Переменные окружения:
  SHOPBOT_DOMAIN, SHOPBOT_EMAIL, SHOPBOT_ADMIN_ID, SHOPBOT_BOT_TOKEN,
  SHOPBOT_BOT_USERNAME, SHOPBOT_PANEL_LOGIN, SHOPBOT_PANEL_PASSWORD,
  SHOPBOT_INSTALL_DIR, SHOPBOT_PORT, SHOPBOT_SECRET_KEY
EOF
}

# ---------------------------------------------------------------------------
# Аргументы
# ---------------------------------------------------------------------------
parse_args() {
    while (($#)); do
        case "$1" in
            --native) MODE="native" ;;
            --docker) MODE="docker" ;;
            --dir)
                [[ $# -ge 2 ]] || die "Для --dir нужно указать путь"
                INSTALL_DIR="$2"
                shift
                ;;
            --dir=*) INSTALL_DIR="${1#*=}" ;;
            --domain)
                [[ $# -ge 2 ]] || die "Для --domain нужно указать значение"
                DOMAIN="$2"
                shift
                ;;
            --domain=*) DOMAIN="${1#*=}" ;;
            --email)
                [[ $# -ge 2 ]] || die "Для --email нужно указать значение"
                EMAIL="$2"
                shift
                ;;
            --email=*) EMAIL="${1#*=}" ;;
            --port)
                [[ $# -ge 2 ]] || die "Для --port нужно указать значение"
                APP_PORT="$2"
                shift
                ;;
            --port=*) APP_PORT="${1#*=}" ;;
            --panel-login)
                [[ $# -ge 2 ]] || die "Для --panel-login нужно указать значение"
                PANEL_LOGIN="$2"
                PANEL_LOGIN_CLI="true"
                shift
                ;;
            --panel-password)
                [[ $# -ge 2 ]] || die "Для --panel-password нужно указать значение"
                PANEL_PASSWORD="$2"
                shift
                ;;
            --panel-password=*) PANEL_PASSWORD="${1#*=}" ;;
            --bot-token)
                [[ $# -ge 2 ]] || die "Для --bot-token нужно указать значение"
                BOT_TOKEN="$2"
                shift
                ;;
            --bot-token=*) BOT_TOKEN="${1#*=}" ;;
            --bot-username)
                [[ $# -ge 2 ]] || die "Для --bot-username нужно указать значение"
                BOT_USERNAME="$2"
                shift
                ;;
            --bot-username=*) BOT_USERNAME="${1#*=}" ;;
            --admin-id)
                [[ $# -ge 2 ]] || die "Для --admin-id нужно указать значение"
                ADMIN_ID="$2"
                shift
                ;;
            --admin-id=*) ADMIN_ID="${1#*=}" ;;
            --no-autostart) AUTOSTART="false"; AUTOSTART_CLI="true" ;;
            --skip-ssl) SKIP_SSL="true" ;;
            --yes|-y) ASSUME_YES="true" ;;
            --force-env) FORCE_ENV="true" ;;
            --update) ACTION="update" ;;
            --uninstall) ACTION="uninstall" ;;
            --purge) PURGE="true" ;;
            -h|--help) usage; exit 0 ;;
            *) die "Неизвестный аргумент: $1 (см. --help)" ;;
        esac
        shift
    done

    case "$MODE" in
        ''|native|docker) ;;
        *) die "Неизвестный режим установки: $MODE" ;;
    esac

    if [[ "$INSTALL_DIR" != /* ]]; then
        INSTALL_DIR="${PWD}/${INSTALL_DIR}"
    fi
    INSTALL_DIR="${INSTALL_DIR%/}"
}

# ---------------------------------------------------------------------------
# Базовые проверки
# ---------------------------------------------------------------------------
require_root() {
    if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
        die "Запустите скрипт с правами root: sudo bash $SCRIPT_NAME"
    fi
}

require_project() {
    [[ -f "$SCRIPT_DIR/pyproject.toml" && -d "$SCRIPT_DIR/src/shop_bot" ]] \
        || die "install.sh должен находиться в каталоге проекта (рядом с pyproject.toml и src/shop_bot)."
}

check_os() {
    [[ -r /etc/os-release ]] || die "Не удалось определить ОС (/etc/os-release отсутствует)."
    # shellcheck disable=SC1091
    . /etc/os-release
    case "${ID:-}" in
        ubuntu|debian) ;;
        *)
            case "${ID_LIKE:-}" in
                *debian*|*ubuntu*) ;;
                *) die "Поддерживаются Ubuntu и Debian (обнаружено: ${ID:-unknown})." ;;
            esac
            ;;
    esac
}

APT_UPDATED="false"

apt_update_once() {
    if [[ "$APT_UPDATED" != "true" ]]; then
        info "apt-get update..."
        DEBIAN_FRONTEND=noninteractive apt-get update -qq
        APT_UPDATED="true"
    fi
}

apt_install() {
    apt_update_once
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$@"
}

# ---------------------------------------------------------------------------
# Ввод
# ---------------------------------------------------------------------------
is_interactive() { [[ -t 0 ]]; }

ask() {
    local prompt_text="$1"
    local default_value="$2"
    local result_var="$3"
    local input_value=""

    if [[ "$ASSUME_YES" == "true" || ! -t 0 ]]; then
        printf -v "$result_var" '%s' "$default_value"
        return 0
    fi

    if [[ -n "$default_value" ]]; then
        read -r -p "${prompt_text} [${default_value}]: " input_value || true
        [[ -z "$input_value" ]] && input_value="$default_value"
    else
        read -r -p "${prompt_text}: " input_value || true
    fi
    printf -v "$result_var" '%s' "$input_value"
}

ask_yesno() {
    local prompt_text="$1"
    local default_value="${2:-n}"
    local answer=""

    if [[ "$ASSUME_YES" == "true" || ! -t 0 ]]; then
        [[ "$default_value" == "y" ]]
        return
    fi

    read -r -p "${prompt_text} [${default_value}]: " answer || true
    answer="${answer:-$default_value}"
    [[ "$answer" =~ ^[YyДд]$ ]]
}

generate_password() {
    python3 - <<'PY'
import secrets
import string

alphabet = string.ascii_letters + string.digits
print("".join(secrets.choice(alphabet) for _ in range(16)))
PY
}

generate_secret() {
    python3 - <<'PY'
import secrets
print(secrets.token_hex(32))
PY
}

normalize_domain() {
    local value="$1"
    value="${value,,}"
    value="${value#http://}"
    value="${value#https://}"
    value="${value%%/*}"
    value="$(printf '%s' "$value" | tr -d '[:space:]')"
    printf '%s' "$value"
}

read_settings() {
    local value=""
    local domain_re='^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$'

    while :; do
        ask "Домен панели (A-запись уже указывает на сервер)" "$DOMAIN" value
        value="$(normalize_domain "$value")"
        if [[ "$value" =~ $domain_re ]]; then
            DOMAIN="$value"
            break
        fi
        warn "Некорректный домен: '${value}'. Пример: shop.example.com"
        if [[ "$ASSUME_YES" == "true" || ! -t 0 ]]; then
            die "Укажите корректный домен через --domain"
        fi
    done

    if [[ "$SKIP_SSL" != "true" ]]; then
        while :; do
            ask "Email для Let's Encrypt" "$EMAIL" value
            if [[ "$value" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]]; then
                EMAIL="$value"
                break
            fi
            warn "Некорректный email: '${value}'"
            if [[ "$ASSUME_YES" == "true" || ! -t 0 ]]; then
                die "Укажите корректный email через --email"
            fi
        done
    fi

    ask "Логин в веб-панель" "$PANEL_LOGIN" value
    [[ -n "$value" ]] || value="admin"
    PANEL_LOGIN="$value"

    if [[ -z "$PANEL_PASSWORD" ]]; then
        if [[ "$ASSUME_YES" == "true" || ! -t 0 ]]; then
            PANEL_PASSWORD="$(generate_password)"
        else
            local password=""
            local confirm=""
            printf 'Пароль в веб-панель (Enter — сгенерировать): '
            IFS= read -r -s password || true
            printf '\n'
            if [[ -z "$password" ]]; then
                PANEL_PASSWORD="$(generate_password)"
                info "Пароль сгенерирован."
            else
                printf 'Повторите пароль: '
                IFS= read -r -s confirm || true
                printf '\n'
                [[ "$password" == "$confirm" ]] || die "Пароли не совпадают."
                PANEL_PASSWORD="$password"
            fi
        fi
    fi

    ask "Токен Telegram-бота (Enter — оставить текущий/настроить позже)" "" value
    value="$(printf '%s' "$value" | tr -d '[:space:]')"
    [[ -n "$value" ]] && BOT_TOKEN="$value"

    if [[ -n "$BOT_TOKEN" ]]; then
        if [[ -z "$BOT_USERNAME" ]]; then
            BOT_USERNAME="$(fetch_bot_username "$BOT_TOKEN" || true)"
        fi
        if [[ -z "$BOT_USERNAME" ]]; then
            ask "Username бота (без @)" "" value
            BOT_USERNAME="$value"
        fi
        BOT_USERNAME="${BOT_USERNAME#@}"
        BOT_USERNAME="$(printf '%s' "$BOT_USERNAME" | tr -d '[:space:]')"

        ask "Telegram ID администратора" "$ADMIN_ID" value
        ADMIN_ID="$(printf '%s' "$value" | tr -cd '0-9')"
        if [[ -n "$ADMIN_ID" && ${#ADMIN_ID} -lt 5 ]]; then
            warn "ID администратора выглядит подозрительно коротким: $ADMIN_ID"
        fi
    fi

    if [[ -n "$BOT_TOKEN" && -n "$BOT_USERNAME" && -n "$ADMIN_ID" && "$AUTOSTART" != "false" ]]; then
        AUTOSTART="true"
    else
        AUTOSTART="false"
    fi
}

fetch_bot_username() {
    local token="$1"
    local response=""
    response="$(curl -fsS --max-time 10 "https://api.telegram.org/bot${token}/getMe" 2>/dev/null || true)"
    [[ -n "$response" ]] || return 0
    printf '%s' "$response" | python3 -c 'import json,sys
try:
    data = json.load(sys.stdin)
    print((data.get("result") or {}).get("username", ""))
except Exception:
    pass' 2>/dev/null || true
}

choose_mode() {
    [[ -n "$MODE" ]] && return 0
    if [[ "$ASSUME_YES" == "true" || ! -t 0 ]]; then
        MODE="native"
        return 0
    fi
    printf 'Способ установки:\n'
    printf '  1) Native — Python venv + systemd + Nginx (рекомендуется)\n'
    printf '  2) Docker — Docker Compose + Nginx\n'
    local answer=""
    read -r -p "Выберите [1]: " answer || true
    case "${answer:-1}" in
        1) MODE="native" ;;
        2) MODE="docker" ;;
        *) die "Неверный выбор: $answer" ;;
    esac
}

validate_port() {
    [[ "$APP_PORT" =~ ^[0-9]+$ ]] || die "Порт должен быть числом: $APP_PORT"
    ((APP_PORT >= 1 && APP_PORT <= 65535)) || die "Порт вне диапазона: $APP_PORT"
}

print_plan() {
    local mode_label="native (venv + systemd)"
    [[ "$MODE" == "docker" ]] && mode_label="Docker Compose"

    printf '\n'
    printf '  Режим:        %s\n' "$mode_label"
    printf '  Каталог:      %s\n' "$INSTALL_DIR"
    printf '  Домен:        %s\n' "$DOMAIN"
    [[ "$SKIP_SSL" == "true" ]] && printf '  SSL:          отключён (HTTP)\n' || printf '  SSL:          Let'\''s Encrypt (%s)\n' "$EMAIL"
    printf '  Панель:       %s / %s\n' "$PANEL_LOGIN" "$PANEL_PASSWORD"
    printf '  Внутр. порт:  %s\n' "$APP_PORT"
    if [[ -n "$BOT_TOKEN" ]]; then
        printf '  Telegram:     @%s, admin %s\n' "${BOT_USERNAME:-?}" "${ADMIN_ID:-не задан}"
    else
        printf '  Telegram:     будет настроен в панели\n'
    fi
    printf '\n'
}

# ---------------------------------------------------------------------------
# Окружение / файлы
# ---------------------------------------------------------------------------
copy_code() {
    step "Копирование файлов проекта в ${INSTALL_DIR}"
    mkdir -p "$INSTALL_DIR"
    if [[ "$SCRIPT_DIR" != "$INSTALL_DIR" ]]; then
        tar -C "$SCRIPT_DIR" \
            --exclude='.git' --exclude='./.git' \
            --exclude='.github' --exclude='./.github' \
            --exclude='.venv' --exclude='./.venv' \
            --exclude='venv' --exclude='./venv' \
            --exclude='__pycache__' --exclude='*/__pycache__' \
            --exclude='*.egg-info' \
            --exclude='.pytest_cache' --exclude='./.pytest_cache' \
            --exclude='.mypy_cache' --exclude='./.mypy_cache' \
            --exclude='.ruff_cache' --exclude='./.ruff_cache' \
            --exclude='users.db' --exclude='./users.db' \
            --exclude='users.db-wal' --exclude='./users.db-wal' \
            --exclude='users.db-shm' --exclude='./users.db-shm' \
            --exclude='users.db.backup' --exclude='./users.db.backup' \
            --exclude='backups' --exclude='./backups' \
            --exclude='.env' --exclude='./.env' \
            --exclude='.install-state' --exclude='./.install-state' \
            --exclude='*.bak' --exclude='*.broken' \
            -cf - . | tar -C "$INSTALL_DIR" -xf -
    else
        info "Проект уже находится в ${INSTALL_DIR} — копирование не требуется."
    fi
}

ensure_user() {
    if ! id -u shopbot >/dev/null 2>&1; then
        info "Создаю системного пользователя shopbot..."
        useradd --system --home-dir "$INSTALL_DIR" --shell /usr/sbin/nologin shopbot
    fi
}

run_as_shopbot() {
    if command -v runuser >/dev/null 2>&1; then
        runuser -u shopbot -- env HOME="$INSTALL_DIR" "$@"
    else
        su -s /bin/sh shopbot -c "exec env HOME=$(printf '%q' "$INSTALL_DIR") $(printf '%q ' "$@")"
    fi
}

set_env_value() {
    local key="$1"
    local value="$2"
    local file="$3"
    if grep -q "^${key}=" "$file" 2>/dev/null; then
        sed -i "s|^${key}=.*|${key}=${value}|" "$file"
    else
        printf '%s=%s\n' "$key" "$value" >>"$file"
    fi
}

write_env() {
    local mode="$1"
    local env_file="${INSTALL_DIR}/.env"
    local secret=""

    if [[ -f "$env_file" && "$FORCE_ENV" != "true" ]]; then
        info "Файл .env уже существует — сохраняю настройки."
        if ! grep -Eq '^SHOPBOT_SECRET_KEY=.+$' "$env_file"; then
            set_env_value "SHOPBOT_SECRET_KEY" "$(generate_secret)" "$env_file"
        fi
        if [[ "$AUTOSTART_CLI" == "true" ]]; then
            set_env_value "SHOPBOT_AUTOSTART_BOT" "$AUTOSTART" "$env_file"
        fi
        if [[ "$mode" == "native" ]]; then
            set_env_value "SHOPBOT_ROOT" "$INSTALL_DIR" "$env_file"
            set_env_value "SHOPBOT_DB_PATH" "$INSTALL_DIR/users.db" "$env_file"
            set_env_value "SHOPBOT_BACKUPS_DIR" "$INSTALL_DIR/backups" "$env_file"
            set_env_value "SHOPBOT_BIND_HOST" "127.0.0.1" "$env_file"
            set_env_value "SHOPBOT_PANEL_PORT" "$APP_PORT" "$env_file"
            set_env_value "SHOPBOT_BEHIND_PROXY" "true" "$env_file"
        else
            set_env_value "SHOPBOT_PUBLISH_HOST" "127.0.0.1" "$env_file"
            set_env_value "SHOPBOT_PUBLISH_PORT" "$APP_PORT" "$env_file"
        fi
        chmod 600 "$env_file"
        if id -u shopbot >/dev/null 2>&1; then
            chown shopbot:shopbot "$env_file"
        fi
        return 0
    fi

    secret="${SHOPBOT_SECRET_KEY:-$(generate_secret)}"
    if [[ "$mode" == "native" ]]; then
        cat >"$env_file" <<EOF
# Сгенерировано install.sh $(date -u +%Y-%m-%dT%H:%M:%SZ)
SHOPBOT_SECRET_KEY=${secret}
SHOPBOT_ROOT=${INSTALL_DIR}
SHOPBOT_DB_PATH=${INSTALL_DIR}/users.db
SHOPBOT_BACKUPS_DIR=${INSTALL_DIR}/backups
SHOPBOT_BIND_HOST=127.0.0.1
SHOPBOT_PANEL_PORT=${APP_PORT}
SHOPBOT_BEHIND_PROXY=true
SHOPBOT_AUTOSTART_BOT=${AUTOSTART}
EOF
    else
        cat >"$env_file" <<EOF
# Сгенерировано install.sh $(date -u +%Y-%m-%dT%H:%M:%SZ)
SHOPBOT_SECRET_KEY=${secret}
SHOPBOT_PUBLISH_HOST=127.0.0.1
SHOPBOT_PUBLISH_PORT=${APP_PORT}
SHOPBOT_AUTOSTART_BOT=${AUTOSTART}
EOF
    fi
    chmod 600 "$env_file"
    if id -u shopbot >/dev/null 2>&1; then
        chown shopbot:shopbot "$env_file"
    fi
}

write_state() {
    local state_file="${INSTALL_DIR}/${STATE_FILE_NAME}"
    {
        printf 'MODE=%s\n' "$MODE"
        printf 'DOMAIN=%s\n' "$DOMAIN"
        printf 'APP_PORT=%s\n' "$APP_PORT"
    } >"$state_file"
    chmod 600 "$state_file"
}

load_state() {
    local state_file="${INSTALL_DIR}/${STATE_FILE_NAME}"
    local key=""
    local value=""
    [[ -f "$state_file" ]] || return 1

    # Файл принадлежит пользователю shopbot, поэтому не выполняем его как
    # shell-код, а разбираем только известные ключи.
    while IFS='=' read -r key value; do
        case "$key" in
            MODE) MODE="$value" ;;
            DOMAIN) DOMAIN="$value" ;;
            APP_PORT) APP_PORT="$value" ;;
        esac
    done <"$state_file"
    return 0
}

# ---------------------------------------------------------------------------
# Настройка приложения
# ---------------------------------------------------------------------------
read_db_setting() {
    local db_file="$1"
    local key="$2"
    python3 - "$db_file" "$key" <<'PY'
import sqlite3
import sys

db_file, key = sys.argv[1], sys.argv[2]
try:
    with sqlite3.connect(f"file:{db_file}?mode=ro", uri=True) as conn:
        row = conn.execute(
            "SELECT value FROM bot_settings WHERE key = ?", (key,)
        ).fetchone()
    if row and row[0] is not None:
        print(row[0])
except Exception:
    pass
PY
}

SETTINGS_PY=$(cat <<'PY'
import os

from shop_bot.data_manager import database

fresh = os.getenv("FRESH_DB", "0").strip().lower() in {"1", "true", "yes"}
database.initialize_db()

values = {
    "panel_login": os.getenv("PANEL_LOGIN", ""),
    "panel_password": os.getenv("PANEL_PASSWORD", ""),
    "domain": os.getenv("DOMAIN_URL", ""),
    "admin_telegram_id": os.getenv("ADMIN_ID", ""),
    "telegram_bot_token": os.getenv("BOT_TOKEN", ""),
    "telegram_bot_username": os.getenv("BOT_USERNAME", ""),
}
for key, value in values.items():
    if value:
        database.update_setting(key, value)

# На чистой установке не требуем подписку на канал, пока администратор
# не укажет channel_url в панели.
if fresh:
    database.update_setting("force_subscription", "false")

print(f"База данных: {database.DB_FILE}")
PY
)

init_settings_native() {
    step "Инициализация базы данных и настроек"
    run_as_shopbot env \
        SHOPBOT_ROOT="$INSTALL_DIR" \
        SHOPBOT_DB_PATH="$INSTALL_DIR/users.db" \
        SHOPBOT_BACKUPS_DIR="$INSTALL_DIR/backups" \
        PANEL_LOGIN="$PANEL_LOGIN" \
        PANEL_PASSWORD="$PANEL_PASSWORD" \
        DOMAIN_URL="https://${DOMAIN}" \
        ADMIN_ID="$ADMIN_ID" \
        BOT_TOKEN="$BOT_TOKEN" \
        BOT_USERNAME="$BOT_USERNAME" \
        FRESH_DB="$FRESH_DB" \
        "$INSTALL_DIR/.venv/bin/python" - <<<"$SETTINGS_PY"
}

init_settings_docker() {
    step "Инициализация базы данных и настроек"
    "${DC[@]}" exec -T \
        -e PANEL_LOGIN="$PANEL_LOGIN" \
        -e PANEL_PASSWORD="$PANEL_PASSWORD" \
        -e DOMAIN_URL="https://${DOMAIN}" \
        -e ADMIN_ID="$ADMIN_ID" \
        -e BOT_TOKEN="$BOT_TOKEN" \
        -e BOT_USERNAME="$BOT_USERNAME" \
        -e FRESH_DB="$FRESH_DB" \
        "$SERVICE_NAME" python3 - <<<"$SETTINGS_PY"
}

# ---------------------------------------------------------------------------
# Nginx / SSL
# ---------------------------------------------------------------------------
configure_ufw() {
    if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
        info "Обнаружен активный ufw — открываю 80/tcp и 443/tcp."
        ufw allow 80/tcp >/dev/null 2>&1 || true
        ufw allow 443/tcp >/dev/null 2>&1 || true
    fi
}

get_public_ip() {
    local ip=""
    for url in "https://api.ipify.org" "https://ipv4.icanhazip.com" "https://ifconfig.co/ip"; do
        ip="$(curl -4 -fsS --max-time 8 "$url" 2>/dev/null | tr -d '[:space:]' || true)"
        if [[ "$ip" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
            printf '%s' "$ip"
            return 0
        fi
    done
    return 1
}

get_domain_ip() {
    local domain="$1"
    local ip=""
    ip="$(getent ahostsv4 "$domain" 2>/dev/null | awk 'NR==1{print $1}')"
    if [[ -z "$ip" ]] && command -v dig >/dev/null 2>&1; then
        ip="$(dig +short A "$domain" 2>/dev/null | grep -E '^([0-9]{1,3}\.){3}[0-9]{1,3}$' | head -n1)"
    fi
    printf '%s' "$ip"
}

check_dns() {
    [[ "$SKIP_SSL" == "true" ]] && return 0

    local server_ip=""
    local domain_ip=""
    server_ip="$(get_public_ip || true)"
    domain_ip="$(get_domain_ip "$DOMAIN")"

    if [[ -n "$server_ip" ]]; then
        info "IP сервера: ${server_ip}"
    else
        warn "Не удалось определить публичный IP сервера."
    fi

    if [[ -n "$domain_ip" ]]; then
        info "IP домена ${DOMAIN}: ${domain_ip}"
    else
        warn "Не удалось разрешить ${DOMAIN} в IP. Проверьте A-запись."
    fi

    if [[ -n "$server_ip" && -n "$domain_ip" && "$server_ip" != "$domain_ip" ]]; then
        warn "A-запись ${DOMAIN} не указывает на этот сервер."
        if ! ask_yesno "Продолжить? Certbot, скорее всего, не сможет выпустить сертификат." "n"; then
            die "Установка отменена. Исправьте DNS и запустите установку снова."
        fi
    fi
}

write_nginx_config() {
    local site_file="/etc/nginx/sites-available/${NGINX_SITE_NAME}"
    local enabled_file="/etc/nginx/sites-enabled/${NGINX_SITE_NAME}"

    info "Создаю конфигурацию Nginx..."
    cat >"$site_file" <<EOF
server {
    listen 80;
    server_name ${DOMAIN};

    client_max_body_size 512m;

    location /.well-known/acme-challenge/ {
        root /var/www/html;
    }

    location / {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
    }
}
EOF
    ln -sf "$site_file" "$enabled_file"
    nginx -t
    systemctl enable nginx >/dev/null 2>&1 || true
    systemctl reload nginx 2>/dev/null || systemctl restart nginx
}

write_https_nginx_config() {
    local site_file="/etc/nginx/sites-available/${NGINX_SITE_NAME}"
    local cert_file="/etc/letsencrypt/live/${DOMAIN}/fullchain.pem"
    local key_file="/etc/letsencrypt/live/${DOMAIN}/privkey.pem"

    [[ -f "$cert_file" && -f "$key_file" ]] || return 1

    info "Настраиваю HTTPS для ${DOMAIN}..."
    cat >"$site_file" <<EOF
server {
    listen 80;
    server_name ${DOMAIN};

    location /.well-known/acme-challenge/ {
        root /var/www/html;
    }

    location / {
        return 301 https://\$host\$request_uri;
    }
}

server {
    listen 443 ssl http2;
    server_name ${DOMAIN};

    ssl_certificate     ${cert_file};
    ssl_certificate_key ${key_file};
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 1d;

    client_max_body_size 512m;

    location / {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
    }
}
EOF
    return 0
}

obtain_certificate() {
    [[ "$SKIP_SSL" == "true" ]] && { warn "SSL пропущен по флагу --skip-ssl."; return 0; }

    info "Запрашиваю сертификат Let's Encrypt для ${DOMAIN}..."
    if ! certbot certonly --nginx \
        -d "$DOMAIN" \
        --email "$EMAIL" \
        --agree-tos \
        --keep-until-expiring \
        --deploy-hook "systemctl reload nginx" \
        --non-interactive; then
        warn "Не удалось получить сертификат Let's Encrypt."
        if ask_yesno "Продолжить установку без HTTPS? (панель будет доступна по HTTP)" "n"; then
            SKIP_SSL="true"
            return 0
        fi
        die "Установка отменена. Проверьте DNS и доступность портов 80/443, затем повторите."
    fi

    if write_https_nginx_config; then
        info "HTTPS настроен: ${DOMAIN}"
        return 0
    fi

    warn "Сертификат получен, но файлы сертификата не найдены. Оставляю HTTP."
    SKIP_SSL="true"
}

setup_nginx() {
    step "Настройка Nginx"
    command -v nginx >/dev/null 2>&1 || die "Nginx не установлен."
    check_dns
    write_nginx_config
    configure_ufw
    obtain_certificate
    nginx -t
    systemctl reload nginx
}

# ---------------------------------------------------------------------------
# Native: systemd
# ---------------------------------------------------------------------------
check_python() {
    command -v python3 >/dev/null 2>&1 || die "python3 не найден."
    local version major minor
    version="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
    major="${version%%.*}"
    minor="${version#*.}"
    if ((major < 3 || (major == 3 && minor < 10))); then
        die "Нужен Python 3.10 или новее (найден ${version})."
    fi
    if ((major == 3 && minor >= 13)); then
        warn "Python ${version}: возможны сложности со сборкой aiohttp/psutil."
    fi
}

setup_systemd() {
    step "Настройка systemd"
    cat >"/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=ShopBot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=shopbot
Group=shopbot
WorkingDirectory=${INSTALL_DIR}
EnvironmentFile=${INSTALL_DIR}/.env
ExecStart=${INSTALL_DIR}/.venv/bin/python -m shop_bot
Restart=always
RestartSec=5
TimeoutStopSec=20
KillSignal=SIGTERM
NoNewPrivileges=true
PrivateTmp=true
UMask=0077

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
    systemctl enable "$SERVICE_NAME" >/dev/null
}

wait_http() {
    local attempts="${1:-60}"
    local i
    step "Проверка запуска приложения"
    for ((i = 1; i <= attempts; i++)); do
        if curl -fsS --max-time 3 "http://127.0.0.1:${APP_PORT}/login" >/dev/null 2>&1; then
            info "Панель отвечает на 127.0.0.1:${APP_PORT}."
            return 0
        fi
        sleep 2
    done
    return 1
}

show_failure_logs() {
    if [[ "$MODE" == "native" ]]; then
        systemctl status "$SERVICE_NAME" --no-pager -l 2>/dev/null || true
        journalctl -u "$SERVICE_NAME" -n 100 --no-pager 2>/dev/null || true
    else
        if ((${#DC[@]})); then
            "${DC[@]}" logs --tail 100 2>/dev/null || true
        fi
    fi
}

start_native() {
    step "Запуск сервиса"
    systemctl restart "$SERVICE_NAME" || true
    if ! wait_http 60; then
        show_failure_logs
        die "Приложение не запустилось. Смотрите логи выше."
    fi
}

install_native() {
    check_python
    ensure_user
    copy_code
    install -d -o shopbot -g shopbot -m 750 "${INSTALL_DIR}/backups"
    chown -R shopbot:shopbot "$INSTALL_DIR"

    step "Установка Python-зависимостей"
    if [[ ! -x "${INSTALL_DIR}/.venv/bin/python" ]]; then
        run_as_shopbot python3 -m venv "${INSTALL_DIR}/.venv"
    fi
    run_as_shopbot "${INSTALL_DIR}/.venv/bin/python" -m pip install --upgrade pip setuptools wheel
    run_as_shopbot "${INSTALL_DIR}/.venv/bin/python" -m pip install --no-input -e "$INSTALL_DIR"

    write_env native
    init_settings_native
    setup_nginx
    setup_systemd
    start_native
    write_state

    info "Установка завершена."
}

# ---------------------------------------------------------------------------
# Docker
# ---------------------------------------------------------------------------
install_docker_engine() {
    step "Установка Docker"
    if ! command -v docker >/dev/null 2>&1; then
        apt_install docker.io
    fi
    systemctl enable docker >/dev/null 2>&1 || true
    systemctl start docker

    if docker compose version >/dev/null 2>&1; then
        DC=(docker compose)
        return 0
    fi
    if ! command -v docker-compose >/dev/null 2>&1; then
        apt_install docker-compose-v2 2>/dev/null || apt_install docker-compose
    fi
    if docker compose version >/dev/null 2>&1; then
        DC=(docker compose)
    elif command -v docker-compose >/dev/null 2>&1; then
        DC=(docker-compose)
    else
        die "Не удалось установить Docker Compose."
    fi
}

install_docker() {
    install_docker_engine
    copy_code
    write_env docker

    step "Сборка и запуск контейнера"
    cd "$INSTALL_DIR"
    "${DC[@]}" up -d --build

    if ! wait_http 90; then
        show_failure_logs
        die "Контейнер не поднялся. Смотрите логи выше."
    fi

    # Сначала задаём пароль панели, пока контейнер опубликован только на
    # localhost, и только потом открываем панель через Nginx.
    init_settings_docker
    setup_nginx
    write_state
    info "Установка завершена."
}

# ---------------------------------------------------------------------------
# Обновление
# ---------------------------------------------------------------------------
update_native() {
    [[ -x "${INSTALL_DIR}/.venv/bin/python" ]] || die "Не найдено виртуальное окружение в ${INSTALL_DIR}. Запустите установку."
    copy_code
    chown -R shopbot:shopbot "$INSTALL_DIR"
    step "Обновление Python-зависимостей"
    run_as_shopbot "${INSTALL_DIR}/.venv/bin/python" -m pip install --upgrade pip setuptools wheel
    run_as_shopbot "${INSTALL_DIR}/.venv/bin/python" -m pip install --no-input -e "$INSTALL_DIR"
    systemctl restart "$SERVICE_NAME" || true
    if ! wait_http 60; then
        show_failure_logs
        die "Приложение не запустилось после обновления."
    fi
    write_state
    info "Обновление завершено."
}

update_docker() {
    install_docker_engine
    copy_code
    write_env docker
    cd "$INSTALL_DIR"
    step "Пересборка контейнера"
    "${DC[@]}" up -d --build
    if ! wait_http 90; then
        show_failure_logs
        die "Контейнер не поднялся после обновления."
    fi
    write_state
    info "Обновление завершено."
}

# ---------------------------------------------------------------------------
# Удаление
# ---------------------------------------------------------------------------
remove_nginx_site() {
    local site_file="/etc/nginx/sites-available/${NGINX_SITE_NAME}"
    local enabled_file="/etc/nginx/sites-enabled/${NGINX_SITE_NAME}"
    if [[ -e "$site_file" || -e "$enabled_file" ]]; then
        rm -f "$enabled_file" "$site_file"
        if nginx -t >/dev/null 2>&1; then
            systemctl reload nginx 2>/dev/null || true
        fi
        info "Конфигурация Nginx удалена."
    fi
}

uninstall_native() {
    systemctl disable --now "$SERVICE_NAME" >/dev/null 2>&1 || true
    rm -f "/etc/systemd/system/${SERVICE_NAME}.service"
    systemctl daemon-reload
    info "Служба systemd удалена."
}

uninstall_docker() {
    if [[ -f "${INSTALL_DIR}/docker-compose.yml" ]] && command -v docker >/dev/null 2>&1; then
        cd "$INSTALL_DIR"
        if docker compose version >/dev/null 2>&1; then
            docker compose down --remove-orphans >/dev/null 2>&1 || true
        elif command -v docker-compose >/dev/null 2>&1; then
            docker-compose down --remove-orphans >/dev/null 2>&1 || true
        fi
        info "Контейнеры остановлены и удалены."
    fi
}

uninstall() {
    if ! load_state; then
        if [[ -f "/etc/systemd/system/${SERVICE_NAME}.service" ]]; then
            MODE="native"
        elif [[ -f "${INSTALL_DIR}/docker-compose.yml" ]] && command -v docker >/dev/null 2>&1; then
            MODE="docker"
        else
            die "Установка не найдена в ${INSTALL_DIR}."
        fi
    fi

    printf 'Будет удалена установка в %s (режим: %s).\n' "$INSTALL_DIR" "$MODE"
    if [[ "$PURGE" == "true" ]]; then
        printf '%b\n' "${RED}ВНИМАНИЕ: --purge удалит users.db, backups/ и .env без возможности восстановления.${NC}"
    else
        printf 'Данные (users.db, backups, .env) будут сохранены.\n'
    fi
    ask_yesno "Продолжить удаление?" "n" || die "Отменено."

    if [[ "$MODE" == "native" ]]; then
        uninstall_native
    else
        uninstall_docker
    fi
    remove_nginx_site

    if [[ "$PURGE" == "true" ]]; then
        case "$INSTALL_DIR" in
            "/"|"/opt"|"/usr"|"/etc"|"/root"|"/home"|"")
                die "Отказ: небезопасный путь для --purge: '$INSTALL_DIR'"
                ;;
        esac
        rm -rf -- "$INSTALL_DIR"
        rm -f /root/shopbot-panel.txt
        info "Каталог установки и данные удалены."
    else
        info "Каталог сохранён: ${INSTALL_DIR}"
    fi
}

# ---------------------------------------------------------------------------
# Итог
# ---------------------------------------------------------------------------
print_finish() {
    local show_credentials="${1:-true}"
    local scheme="http"
    if grep -q "listen 443" "/etc/nginx/sites-available/${NGINX_SITE_NAME}" 2>/dev/null; then
        scheme="https"
    fi
    local url="${scheme}://${DOMAIN}"
    local cred_file="/root/shopbot-panel.txt"

    if [[ "$show_credentials" == "true" ]]; then
        umask 077
        cat >"$cred_file" <<EOF
ShopBot
URL: ${url}/login
Логин: ${PANEL_LOGIN}
Пароль: ${PANEL_PASSWORD}
EOF
        chmod 600 "$cred_file"
    fi

    printf '\n\n%b\n' "${GREEN}==================================================${NC}"
    printf '%b\n' "${GREEN}   Готово${NC}"
    printf '%b\n' "${GREEN}==================================================${NC}"
    printf '\nВеб-панель: %b\n' "${CYAN}${url}/login${NC}"
    if [[ "$show_credentials" == "true" ]]; then
        printf 'Логин:      %b\n' "${CYAN}${PANEL_LOGIN}${NC}"
        printf 'Пароль:     %b\n' "${CYAN}${PANEL_PASSWORD}${NC}"
        printf 'Доступы также сохранены в %s (chmod 600).\n' "$cred_file"
    else
        printf 'Логин/пароль не менялись (см. %s).\n' "$cred_file"
    fi

    if [[ "$MODE" == "native" ]]; then
        printf '\nУправление:\n'
        printf '  systemctl status %s\n' "$SERVICE_NAME"
        printf '  journalctl -u %s -f\n' "$SERVICE_NAME"
        printf '  systemctl restart %s\n' "$SERVICE_NAME"
    else
        printf '\nУправление:\n'
        printf '  cd %s && docker compose logs -f\n' "$INSTALL_DIR"
        printf '  cd %s && docker compose restart\n' "$INSTALL_DIR"
    fi

    printf '\nФайлы:\n'
    printf '  База:    %s/users.db\n' "$INSTALL_DIR"
    printf '  Бэкапы:  %s/backups\n' "$INSTALL_DIR"
    printf '  Конфиг:  %s/.env\n' "$INSTALL_DIR"

    printf '\nДальнейшие шаги:\n'
    if [[ -z "$BOT_TOKEN" && "$BOT_CONFIGURED" != "true" ]]; then
        printf '  1. Войдите в панель и заполните: токен бота, username бота, ID администратора.\n'
        printf '  2. Нажмите «Запустить бота» в панели.\n'
    else
        printf '  1. Бот настроен и запустится автоматически (если задан ID администратора).\n'
        printf '  2. Проверьте раздел «Настройки» и нажмите «Запустить бота», если он ещё не запущен.\n'
    fi
    printf '  3. Добавьте хост 3x-ui и тарифы в разделе «Настройки».\n'
    printf '  4. Смените пароль панели, если он был сгенерирован.\n'

    printf '\nВебхук YooKassa: %s/yookassa-webhook\n' "$url"
    printf 'Обновление:      sudo bash install.sh --update\n'
    printf 'Удаление:        sudo bash install.sh --uninstall\n\n'
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
main() {
    SCRIPT_NAME="$(basename -- "${BASH_SOURCE[0]}")"
    parse_args "$@"
    require_root

    if [[ "$ACTION" == "uninstall" ]]; then
        check_os
        uninstall
        exit 0
    fi

    require_project
    check_os
    validate_port

    if [[ "$ACTION" == "update" ]]; then
        local cli_mode="$MODE" cli_domain="$DOMAIN" cli_port="$APP_PORT"
        if ! load_state; then
            if [[ -f "/etc/systemd/system/${SERVICE_NAME}.service" ]]; then
                MODE="native"
            elif [[ -f "${INSTALL_DIR}/docker-compose.yml" ]] && command -v docker >/dev/null 2>&1; then
                MODE="docker"
            else
                die "Обновлять нечего: установка в ${INSTALL_DIR} не найдена."
            fi
        fi
        [[ -n "$cli_mode" ]] && MODE="$cli_mode"
        [[ -n "$cli_domain" ]] && DOMAIN="$cli_domain"
        [[ -n "$cli_port" ]] && APP_PORT="$cli_port"
        [[ -n "$MODE" ]] || die "Не удалось определить режим установки."
        if [[ -z "$DOMAIN" && -f "/etc/nginx/sites-available/${NGINX_SITE_NAME}" ]]; then
            DOMAIN="$(awk '/server_name/{print $2; exit}' "/etc/nginx/sites-available/${NGINX_SITE_NAME}" | tr -d ';')"
        fi
        info "Обновление (${MODE}) в ${INSTALL_DIR}"
        if [[ "$MODE" == "native" ]]; then
            update_native
        else
            update_docker
        fi
        print_finish false
        exit 0
    fi

    # Первичная установка / переустановка
    local cli_mode="$MODE" cli_domain="$DOMAIN" cli_port="$APP_PORT" cli_email="$EMAIL"
    local existing_install="false"

    if load_state; then
        existing_install="true"
        info "Найдена существующая установка (${MODE}) — параметры можно изменить."
        [[ -n "$cli_mode" ]] && MODE="$cli_mode"
        [[ -n "$cli_domain" ]] && DOMAIN="$cli_domain"
        [[ -n "$cli_port" ]] && APP_PORT="$cli_port"
        [[ -n "$cli_email" ]] && EMAIL="$cli_email"
    fi

    if ! command -v python3 >/dev/null 2>&1; then
        step "Установка Python 3"
        apt_install python3
    fi

    if [[ "$existing_install" == "true" && -f "${INSTALL_DIR}/users.db" ]]; then
        if [[ -z "$PANEL_PASSWORD" ]]; then
            PANEL_PASSWORD="$(read_db_setting "${INSTALL_DIR}/users.db" panel_password || true)"
        fi
        if [[ "$PANEL_LOGIN_CLI" != "true" ]]; then
            local stored_login=""
            stored_login="$(read_db_setting "${INSTALL_DIR}/users.db" panel_login || true)"
            [[ -n "$stored_login" ]] && PANEL_LOGIN="$stored_login"
        fi
        if [[ -n "$(read_db_setting "${INSTALL_DIR}/users.db" telegram_bot_token || true)" ]]; then
            BOT_CONFIGURED="true"
        fi
        if [[ -n "$PANEL_PASSWORD" ]]; then
            info "Использую текущие доступы панели (пароль можно сменить через --panel-password)."
        fi
    fi

    choose_mode
    validate_port
    read_settings
    print_plan
    ask_yesno "Начать установку?" "y" || die "Установка отменена."

    step "Установка системных пакетов"
    apt_install python3 python3-venv python3-pip nginx certbot python3-certbot-nginx curl ca-certificates tar
    systemctl enable nginx >/dev/null 2>&1 || true
    systemctl start nginx

    if [[ -f "${INSTALL_DIR}/users.db" ]]; then
        FRESH_DB="0"
    else
        FRESH_DB="1"
    fi

    if [[ "$MODE" == "native" ]]; then
        install_native
    else
        install_docker
    fi

    print_finish
}

main "$@"
