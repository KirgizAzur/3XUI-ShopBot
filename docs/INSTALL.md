# Установка и обслуживание ShopBot

Документ описывает автоматическую установку бота на Ubuntu/Debian, режимы
`native` и `docker`, обновление, удаление и решение типовых проблем.

---

## 1. Что устанавливается

| Компонент | Native | Docker |
|---|---|---|
| Python-приложение | venv в каталоге проекта | контейнер `shopbot` |
| Автозапуск | systemd-служба `shopbot` | `restart: unless-stopped` + Docker |
| Веб-панель | `127.0.0.1:1488` | `127.0.0.1:1488` (порт опубликован) |
| Nginx | reverse-proxy + TLS | reverse-proxy + TLS |
| Сертификат | Let's Encrypt (certbot) | Let's Encrypt (certbot) |
| Данные | `<каталог>/users.db`, `<каталог>/backups` | те же файлы через bind-mount |

Наружу открываются только 80 и 443. Сам бот слушает localhost — напрямую
из интернета его порт недоступен.

---

## 2. Требования

1. Ubuntu 22.04/24.04 или Debian 12 (нужен `apt`).
2. Доступ по SSH с правами root (`sudo`).
3. Домен, A-запись которого уже указывает на IP сервера.
4. Открытые порты 80 и 443 (провайдер/файрвол).
5. Установленная панель 3x-ui и реквизиты её API (URL, токен, inbound id).

Python 3.10+ и Docker (для docker-режима) установщик поставит сам.

---

## 3. Быстрая установка (native, рекомендуется)

Скопируйте каталог с ботом на сервер (git clone, scp, распаковка архива) и
запустите установщик из этого каталога:

```bash
cd ShopBot
sudo bash install.sh
```

Установщик спросит:

1. Домен панели (например `shop.example.com`).
2. Email для Let's Encrypt.
3. Логин и пароль веб-панели (пароль можно оставить пустым — сгенерируется).
4. Токен Telegram-бота, username и Telegram ID администратора — можно
   пропустить и заполнить позже в панели.

Затем скрипт:

- поставит `python3`, `python3-venv`, `nginx`, `certbot`;
- скопирует проект в `/opt/shopbot`;
- создаст venv и установит зависимости;
- сгенерирует `.env` и инициализирует `users.db` со стандартными настройками;
- выпустит сертификат Let's Encrypt и настроит Nginx;
- создаст и запустит службу `shopbot`;
- проверит, что панель отвечает, и выведет доступы.

Доступы также сохраняются в `/root/shopbot-panel.txt` (chmod 600).

---

## 4. Установка в Docker

```bash
cd ShopBot
sudo bash install.sh --docker
```

Отличия:

- ставится `docker.io` и Docker Compose;
- контейнер собирается из локального `Dockerfile`;
- данные и код лежат в `/opt/shopbot` (bind-mount), база и бэкапы не
  теряются при пересборке;
- Nginx и сертификат настраиваются так же, как в native-режиме;
- контейнер публикуется только на `127.0.0.1:1488`.

Управление:

```bash
cd /opt/shopbot
docker compose logs -f
docker compose restart
docker compose ps
```

---

## 5. Неинтерактивная установка

Для автоматизации (Ansible, cloud-init) используйте флаги:

```bash
sudo bash install.sh \
  --native \
  --domain shop.example.com \
  --email admin@example.com \
  --panel-login admin \
  --panel-password 'StrongPassword123' \
  --bot-token '123456789:AA...' \
  --admin-id 123456789 \
  --yes
```

Тот же пример для Docker — замените `--native` на `--docker`.

Без `--panel-password` пароль будет сгенерирован и записан в
`/root/shopbot-panel.txt`.

---

## 6. Опции установщика

| Опция | Описание |
|---|---|
| `--native` | venv + systemd (по умолчанию) |
| `--docker` | Docker Compose |
| `--dir PATH` | каталог установки (по умолчанию `/opt/shopbot`) |
| `--domain DOMAIN` | домен панели |
| `--email EMAIL` | email для Let's Encrypt |
| `--port PORT` | внутренний порт приложения (по умолчанию 1488) |
| `--panel-login LOGIN` | логин панели (по умолчанию `admin`) |
| `--panel-password PASS` | пароль панели |
| `--bot-token TOKEN` | токен Telegram-бота |
| `--bot-username NAME` | username бота без `@`; определяется по токену автоматически |
| `--admin-id ID` | Telegram ID администратора |
| `--no-autostart` | не запускать бота автоматически после старта |
| `--skip-ssl` | не получать сертификат (панель по HTTP; только для тестов) |
| `--yes`, `-y` | без вопросов (нужны `--domain` и `--email`) |
| `--force-env` | перезаписать существующий `.env` |
| `--update` | обновить код и перезапустить сервис |
| `--uninstall` | удалить установку, сохранив данные |
| `--purge` | вместе с `--uninstall` удалить `users.db`, `backups/`, `.env` |

---

## 6a. Панель на подпути (`/shop`)

Если панель должна открываться по `https://<домен>/shop/`, а не в корне:

1. В `.env` добавьте `SHOPBOT_BASE_PATH=/shop`.
2. В конфиге Nginx используйте location со срезанием префикса:

```nginx
location /shop/ {
    proxy_pass http://127.0.0.1:1488/;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /shop;
}
```

3. Перезапустите приложение.

Приложение читает `X-Forwarded-Prefix` (через `ProxyFix`) и генерирует ссылки,
статику и редиректы уже с префиксом `/shop`.

---

## 7. Переменные окружения

Файл `.env` лежит в каталоге установки. Приложение читает его само, systemd
дополнительно передаёт те же переменные через `EnvironmentFile`.

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `SHOPBOT_SECRET_KEY` | генерируется | секрет Flask для сессий панели |
| `SHOPBOT_ROOT` | каталог проекта | корень проекта |
| `SHOPBOT_DB_PATH` | `<root>/users.db` | путь к базе SQLite |
| `SHOPBOT_BACKUPS_DIR` | `<root>/backups` | каталог локальных бэкапов |
| `SHOPBOT_BIND_HOST` | `0.0.0.0` | адрес, на котором слушает Flask |
| `SHOPBOT_PANEL_PORT` | `1488` | порт веб-панели |
| `SHOPBOT_WEBHOOK_PORT` | `0` | необязательный второй порт вебхуков |
| `SHOPBOT_SSL_CERT` | — | путь к сертификату для прямого TLS |
| `SHOPBOT_SSL_KEY` | — | путь к ключу для прямого TLS |
| `SHOPBOT_AUTOSTART_BOT` | `false` | запускать Telegram-бота при старте |
| `SHOPBOT_BEHIND_PROXY` | `true` | приложение за Nginx (ProxyFix) |

Для Docker дополнительно используются `SHOPBOT_PUBLISH_HOST` и
`SHOPBOT_PUBLISH_PORT` (публикация контейнера).

---

## 8. Что настроить после установки

1. Откройте `https://<домен>/login` и войдите с доступами из вывода
   установщика или `/root/shopbot-panel.txt`.
2. «Настройки → Telegram»: токен бота, username бота, ID администратора.
3. «Настройки → Управление хостами»: URL панели 3x-ui, API-токен, inbound id
   (при необходимости — несколько inbound id через запятую).
4. Создайте тарифы для хоста (месяцы/цена).
5. Нажмите «Запустить бота» в шапке панели (если автозапуск не сработал).
6. Платёжные системы: «Настройки → Платёжные системы».
7. Для YooKassa укажите webhook `https://<домен>/yookassa-webhook`.
8. Смените пароль панели, если он был сгенерирован.

---

## 9. Обновление

```bash
cd /path/to/new/ShopBot
sudo bash install.sh --update
```

Скрипт сохраняет `.env`, `users.db`, `backups/`, обновляет код и зависимости,
перезапускает сервис и проверяет, что панель отвечает.

Режим (native/docker) и каталог берутся из `.install-state`; при необходи-
мости укажите `--native`/`--docker` и `--dir`.

---

## 10. Удаление

```bash
sudo bash install.sh --uninstall          # данные сохраняются
sudo bash install.sh --uninstall --purge  # удалить всё, включая базу
```

Удаляются systemd-служба или контейнер и конфигурация Nginx. Каталог
установки без `--purge` остаётся на месте.

---

## 11. Переход со старой версии

Если раньше бот запускался в Docker с базой в каталоге проекта:

1. Остановите старый контейнер.
2. Скопируйте данные в новый каталог:
   ```bash
   sudo mkdir -p /opt/shopbot
   sudo cp -a /path/to/old/ShopBot/users.db* /opt/shopbot/
   sudo cp -a /path/to/old/ShopBot/backups /opt/shopbot/
   ```
3. Запустите установку с `--dir /opt/shopbot`.
4. Пароль панели и настройки Telegram сохранятся: установщик читает их из
   существующей базы.
5. Старые настройки `SHOPBOT_SECRET_KEY` можно перенести в новый `.env`,
   но это не обязательно — сессии панели просто потребуют повторного входа.

Если в старой версии Flask работал по HTTPS напрямую (без Nginx), новые
`.env`-переменные `SHOPBOT_SSL_CERT`/`SHOPBOT_SSL_KEY` позволяют сохранить
такой режим; для стандартной установки они не нужны.

---

## 12. Диагностика

Логи:

```bash
# native
journalctl -u shopbot -f

# docker
cd /opt/shopbot && docker compose logs -f
```

Проверка Nginx и сертификата:

```bash
sudo nginx -t
sudo systemctl status nginx
sudo certbot certificates
```

Панель отвечает 502:

```bash
curl -v http://127.0.0.1:1488/login
systemctl status shopbot
```

Сброс пароля панели (native):

```bash
sudo -u shopbot /opt/shopbot/.venv/bin/python - <<'PY'
from shop_bot.data_manager.database import update_setting
update_setting("panel_password", "NEW_PASSWORD")
PY
sudo systemctl restart shopbot
```

Сброс пароля панели (docker):

```bash
cd /opt/shopbot
docker compose exec -T shopbot python3 - <<'PY'
from shop_bot.data_manager.database import update_setting
update_setting("panel_password", "NEW_PASSWORD")
PY
docker compose restart
```

Certbot не получает сертификат:

- A-запись домена должна указывать на IP сервера (`dig +short A домен`);
- порты 80/443 должны быть открыты;
- Cloudflare-прокси (`оранжевая тучка`) мешает HTTP-01 — отключите её на
  время выпуска или используйте DNS-01;
- проверьте `sudo certbot certonly --nginx -d домен --dry-run`.

Занят порт 1488:

```bash
ss -ltnp | grep 1488
```

Укажите другой внутренний порт через `--port` (Nginx будет проксировать на
него) или освободите порт.

---

## 13. Безопасность

- Панель слушает только `127.0.0.1`; наружу — Nginx с TLS.
- `.env` и `users.db` создаются с правами `600`.
- Пароль панели по умолчанию генерируется случайным.
- Не публикуйте `users.db` и `backups/` в git — они в `.gitignore`.
- Регулярно проверяйте `backups/` и выгружайте копии базы за пределы сервера.
