<div align="center" markdown>
      <h1>ShopBot | Telegram-бот и веб-панель для продажи VPN-подписок</h1>
  <p>Автоматическая продажа подписок (ключей доступа) через Telegram и веб-панель</p>
</div>

**ShopBot** — комплексное решение для автоматизированной продажи **VPN-подписок** через Telegram
с глубокой интеграцией в панель **3x‑ui** и собственной веб‑панелью на базе Tabler.

Бот не привязан к одному протоколу: он продаёт **подписку** (ссылку, которую приложение
обновляет автоматически), а какие в ней серверы и протоколы — определяется вашими
inbound'ами в 3x‑ui: **VLESS (включая Reality), VMess, Trojan, Shadowsocks, Hysteria2**
и любые другие, которые умеет панель. Один ключ может объединять несколько inbound'ов
(например, VLESS + Hysteria) и несколько серверов/локаций.

> **Это переработанная версия открытого бота [3xui-shopbot](https://github.com/baphosa/3xui-shopbot).**
> Исходный код написал **[baphosa](https://github.com/baphosa)** — он взят за основу и
> существенно переделан: конфигурация через переменные окружения, установщик, шифрование
> паролей, устойчивый polling и переработанная веб-панель. Подробности — в разделе
> «Происхождение и благодарности» ниже.

---

## 🚀 Возможности

### 📦 Подписки и протоколы

- Продажа **подписок**, а не одиночных конфигов: пользователь получает ссылку вида
  `https://<домен>/sub/<token>`, приложение само подтягивает серверы и обновляет их.
- **Любой протокол из 3x‑ui**: VLESS (в т.ч. Reality), VMess, Trojan, Shadowsocks,
  Hysteria2 и другие — бот не ограничивает тип inbound'а.
- Несколько inbound'ов на один ключ (VLESS + Hysteria и т.п.) и несколько серверов.
- Поддержка приложений: **Happ** (включая шифрование `happ://crypt3/...`),
  **v2rayTun**, **Streisand**, обычная ссылка; QR-код для быстрого подключения.
- Смена сервера, продление ключа, подарочные ключи.
- Инструкции по платформам (Android, iOS, Windows, Linux) с настраиваемыми текстами и кнопками.

### 🤖 Telegram-бот

- Регистрация, согласие с правилами, бан/разбан пользователей.
- Тарифы по каждому хосту (месяцы/цена), покупка и продление.
- Пробный период (trial) с настраиваемой длительностью.
- Баланс: пополнение, оплата с баланса, реферальный баланс, вывод.
- Реферальная программа: процент с покупок или фиксированный бонус, скидка рефералу.
- Промокоды: процент/сумма, лимиты использований и сроки.
- Поддержка: встроенный саппорт-бот с тикетами (в т.ч. форум-топики Telegram)
  либо контакт поддержки.
- Обязательная подписка на канал, уведомления об окончании подписки (72/48/24/1 ч).
- Админ-меню в боте: статистика, рассылка, управление пользователями и ключами.

### 💳 Платежи

- **YooKassa** (включая СБП и чеки), **YooMoney**, **Telegram Stars**,
  **CryptoBot**, **Heleket**, **Platega**, **URLPay**, **TON Connect**, оплата с баланса.
- Webhook'и платёжных систем, проверка статуса платежа, pending-транзакции,
  история платежей.

### 🖥 Веб-панель

- **Дашборд**: ключевые метрики, графики, последние транзакции.
- **Пользователи**: поиск, баланс, статус, бан, ключи, история.
- **Ключи**: создание (личный, подарочный, standalone), удаление, продление,
  комментарии, массовое удаление истёкших.
- **Хосты**: URL панели 3x‑ui, API-токен, inbound'ы, ссылка подписки, SSH-доступ,
  тарифы, спидтест-профили.
- **Мониторинг**: CPU/память/диск/сеть локально и по хостам (SSH), графики за 1/6/24 ч.
- **Спидтесты**: SSH-профили, автоустановка `speedtest` на сервер, сетевой probe, история.
- **Конструктор кнопок**: тексты, callback/URL, позиции и ширина, превью Telegram, сброс.
- **Настройки**: бренд, тексты, платежи, рефералка, триал, мониторинг, бэкапы.
- **Бэкапы**: автоматические (раз в N дней), ручной zip, восстановление, отправка админам.
- **Темы**: тёмная и светлая, пиксельный дизайн; переключение сохраняется.

### 🔐 Безопасность и надёжность

- Пароли панели и SSH хранятся в БД **в зашифрованном виде** (Fernet,
  ключ из `SHOPBOT_SECRET_KEY`).
- CSRF-защита форм, сессии, ограничение доступа к панели.
- Устойчивый опрос Telegram: реконнект с backoff и watchdog — бот переживает
  сетевые сбои и не «умирает» до ручного перезапуска.
- Автоочистка старых метрик (90 дней), чтобы база не разрасталась.
- Миграции БД при обновлении версии.

### 🔗 Интеграция

- **3x‑ui**: API-токен, несколько inbound'ов на хост, мульти-хост,
  синхронизация трафика и сроков, создание/удаление клиентов, subId.
- Шифрование подписки для Happ, сокращение ссылок через Short.io (опционально).

---

## 🖼️ Скриншоты

<details>
  <summary><b>Показать скриншоты</b></summary>
  
  <br>
  
  <table>
    <tr>
      <td align="center" valign="top">
        <a href="docs/screenshots/dashboard.png"><img src="docs/screenshots/dashboard.png" width="480" alt="Dashboard"/></a><br>
        <sub>Панель — Дашборд</sub>
      </td>
      <td align="center" valign="top">
        <a href="docs/screenshots/settings.png"><img src="docs/screenshots/settings.png" width="480" alt="Settings"/></a><br>
        <sub>Панель — Настройки</sub>
      </td>
    </tr>
    <tr>
      <td align="center" valign="top">
        <a href="docs/screenshots/referrals.png"><img src="docs/screenshots/referrals.png" width="480" alt="Referrals"/></a><br>
        <sub>Рефералы</sub>
      </td>
      <td align="center" valign="top">
        <a href="docs/screenshots/speedtests.png"><img src="docs/screenshots/speedtests.png" width="480" alt="Speedtests"/></a><br>
        <sub>Спидтесты</sub>
      </td>
    </tr>
    <tr>
      <td align="center" valign="top">
        <a href="docs/screenshots/bot-main-menu.png"><img src="docs/screenshots/bot-main-menu.png" width="360" alt="Bot Main Menu"/></a><br>
        <sub>Бот — Главное меню</sub>
      </td>
      <td align="center" valign="top">
        <a href="docs/screenshots/bot-admin-menu.png"><img src="docs/screenshots/bot-admin-menu.png" width="360" alt="Bot Admin Menu"/></a><br>
        <sub>Бот — Админ‑меню</sub>
      </td>
    </tr>
    <tr>
      <td align="center" valign="top">
        <a href="docs/screenshots/bot-settings.png"><img src="docs/screenshots/bot-settings.png" width="360" alt="Bot Settings"/></a><br>
        <sub>Бот — Настройки/Помощь</sub>
      </td>
      <td align="center" valign="top">
        <a href="docs/screenshots/button_design.png"><img src="docs/screenshots/button_design.png" width="480" alt="Button Constructor"/></a><br>
        <sub>Панель — Конструктор кнопок</sub>
      </td>
    </tr>
    <tr>
      <td align="center" valign="top">
        <a href="docs/screenshots/monitor.png"><img src="docs/screenshots/monitor.png" width="480" alt="Monitor"/></a><br>
        <sub>Панель — Мониторинг</sub>
      </td>
      <td align="center" valign="top">
        <a href="docs/screenshots/preview.png"><img src="docs/screenshots/preview.png" width="360" alt="Preview"/></a><br>
        <sub>Панель — Предпросмотр меню</sub>
      </td>
    </tr>
  </table>
 
  <br>
  <i>Клик по миниатюре откроет оригинал в полном размере.</i>
</details>

---

## ⚠️ Требования

1) Сервер Ubuntu/Debian с доступом по SSH.
2) Домен, A‑запись которого уже указывает на IP сервера.
3) Установленная панель 3x‑ui на одном или нескольких серверах.

---


## 🛠️ Установка «под ключ»

Скрипт `install.sh` ставит всё сам: зависимости, Nginx, сертификат Let's Encrypt,
systemd-службу (или Docker-контейнер), создаёт базу и запускает панель.

### Требования

1. Ubuntu 22.04/24.04 или Debian 12 с доступом по SSH.
2. Домен, A-запись которого уже указывает на IP сервера.
3. Открытые порты 80 и 443.
4. Установленная панель 3x-ui (URL, API-токен, inbound id).

### Native: venv + systemd (рекомендуется)

Скопируйте проект на сервер и запустите установщик из его каталога:

```bash
git clone <URL-репозитория> ShopBot
cd ShopBot
sudo bash install.sh
```

Если репозиторий уже скачан — просто перейдите в его каталог и запустите
`sudo bash install.sh`.

Установщик спросит домен, email для Let's Encrypt, логин/пароль веб-панели и
(опционально) токен Telegram-бота с ID администратора. Пароль панели можно
оставить пустым — он сгенерируется.

### Docker (готовый продакшн-контейнер)

Для сервера с уже установленным Nginx есть отдельный файл
`docker-compose.prod.yml`: код собирается в образ, а `users.db`, `backups/`
и ваш брендинг (логотип, баннер бота) остаются на хосте.

```bash
cp .env.example .env    # заполните SHOPBOT_SECRET_KEY и переменные ниже
docker compose -f docker-compose.prod.yml -p shopbot up -d --build
```

Переменные для этого режима (в `.env`):

| Переменная | Назначение |
|---|---|
| `SHOPBOT_DATA_DIR` | каталог на хосте с `users.db` и `backups/` |
| `SHOPBOT_CONTAINER_NAME` | имя контейнера (по умолчанию `shopbot`) |
| `SHOPBOT_HOST_ALIAS` | `домен:IP` — чтобы контейнер ходил на хост по домену |
| `SHOPBOT_BRAND_IMG_DIR` | свой каталог `static/img` (логотип, иконки) |
| `SHOPBOT_BANNER` | свой `banner.png` для Telegram-бота |

### Docker

```bash
cd ShopBot
sudo bash install.sh --docker
```

(каталог `ShopBot` — тот же, что склонирован выше)

В обоих режимах наружу смотрит только Nginx (80/443), приложение слушает
`127.0.0.1:1488`.

### Установка без вопросов

```bash
sudo bash install.sh \
  --domain shop.example.com \
  --email admin@example.com \
  --panel-password 'StrongPassword123' \
  --bot-token '123456789:AA...' \
  --admin-id 123456789 \
  --yes
```

Полный список флагов и переменных окружения — в [docs/INSTALL.md](docs/INSTALL.md).

### После установки

1. Откройте `https://<домен>/login` и войдите с доступами из вывода установщика
   (они также сохраняются в `/root/shopbot-panel.txt`).
2. «Настройки → Telegram»: токен бота, username, ID администратора.
3. «Настройки → Управление хостами»: URL панели 3x-ui, API-токен, inbound id.
4. Создайте тарифы для хоста.
5. Нажмите «Запустить бота» в шапке панели (если автозапуск не сработал).
6. Настройте платёжные системы в «Настройки → Платёжные системы».

---

## 🎨 Баннер Telegram-бота

Бот отправляет картинку вместе с приветствием и главным меню:

```
src/shop_bot/images/banner.png   # 1280×640, PNG
```

- Замените файл своим (имя и путь должны остаться прежними) — перезапуск не
  требуется, картинка читается при каждой отправке.
- Если файла нет, бот пришлёт только текст (в логах будет предупреждение
  `Файл баннера не найден`).
- Рекомендуемый размер — 1280×640 (соотношение 2:1), вес до 5 МБ.

---

## 💳 Платёжные системы

Откройте «Настройки → Платёжные системы» и заполните нужные поля.

| Система | Что указать | Webhook |
|---|---|---|
| YooKassa | `yookassa_shop_id`, `yookassa_secret_key` | `https://<домен>/yookassa-webhook` |
| CryptoBot | `cryptobot_token` | `https://<домен>/cryptobot-webhook` |
| Heleket | `heleket_merchant_id`, `heleket_api_key` | `https://<домен>/heleket-webhook` |
| TON Connect | `ton_wallet_address`, `tonapi_key` | — |
| Telegram Stars | `stars_enabled` | — |
| YooMoney | `yoomoney_*` | `https://<домен>/yoomoney-webhook` |
| Platega | `platega_merchant_id`, `platega_api_key` | — |
| URLPay | `urlpay_shop_id`, `urlpay_api_key`, `urlpay_secret_key` | — |

Для YooKassa при использовании чека укажите `receipt_email`.

---

## 🔗 Принудительная подписка и ссылки

Управляются в панели (таблица `bot_settings`):

- `force_subscription` — включить обязательную подписку (`true`/`false`);
- `channel_url` — канал/чат для подписки (бот должен быть админом);
- `terms_url`, `privacy_url` — условия и политика конфиденциальности.

На чистой установке подписка выключена, пока вы не укажете `channel_url`.

---

## 🧪 Тест скорости

Доступен из админ-меню бота и панели. Поддерживаются SSH-speedtest (через
`paramiko`) и лёгкая сетевая проверка `Net-Probe`. SSH-параметры задаются в
«Настройки → Управление хостами → SSH-параметры»; результаты — в
`host_speedtests` и на дашборде.

---

## 🤝 Реферальная система

Параметры — в «Настройки → Общие»: `enable_referrals`,
`referral_percentage`, `referral_discount`, тип начисления
(`referral_reward_type`), фиксированные бонусы и минимальная сумма вывода.
Реферальная ссылка: `https://t.me/<bot_username>?start=ref_<telegram_id>`.

---

## 🆘 Поддержка

Два режима в «Настройки → Поддержка»:

1. Внешний саппорт-бот: `support_bot_token`, `support_bot_username`, `support_text`.
2. Внешний контакт: `support_user` (например, `@username`).

Дополнительно: `support_forum_chat_id` для форумов/топиков.

---

## 🔄 Обновление и удаление

Обновление (сохраняет `.env`, `users.db`, `backups/`):

```bash
cd /path/to/new/ShopBot
sudo bash install.sh --update
```

Удаление:

```bash
sudo bash install.sh --uninstall           # служба/контейнер, данные остаются
sudo bash install.sh --uninstall --purge   # удалить и users.db/backups/.env
```

Логи:

```bash
journalctl -u shopbot -f          # native
cd /opt/shopbot && docker compose logs -f   # docker
```

---

## ⚙️ Конфигурация

Все параметры приложения задаются в `.env` (см. `.env.example`) и в настройках
веб-панели. Основные переменные:

| Переменная | Назначение |
|---|---|
| `SHOPBOT_SECRET_KEY` | секрет Flask-сессий |
| `SHOPBOT_DB_PATH` | путь к SQLite-базе |
| `SHOPBOT_BACKUPS_DIR` | каталог бэкапов |
| `SHOPBOT_BIND_HOST` | адрес прослушивания |
| `SHOPBOT_PANEL_PORT` | порт панели |
| `SHOPBOT_AUTOSTART_BOT` | автозапуск Telegram-бота |
| `SHOPBOT_SSL_CERT` / `SHOPBOT_SSL_KEY` | прямой TLS без Nginx |
| `SHOPBOT_BASE_PATH` | подпуть панели, например `/shop` (по умолчанию корень) |

Полное описание — в [docs/INSTALL.md](docs/INSTALL.md).

### Панель на подпути (`/shop`)

По умолчанию панель публикуется в корне домена (`https://example.com/login`).
Если домен занят другими сервисами и панель нужна по адресу
`https://example.com/shop/`, задайте:

```bash
# .env
SHOPBOT_BASE_PATH=/shop
```

И настройте Nginx так, чтобы он **срезал** префикс и передавал его приложению:

```nginx
location /shop/ {
    proxy_pass http://127.0.0.1:1488/;          # слэш в конце обязателен
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Prefix /shop;  # приложение само добавит /shop к ссылкам
}
```

После изменения `.env` перезапустите сервис (`systemctl restart shopbot` или
`docker compose restart`). Ссылки, статика и cookie сессии будут формироваться
с префиксом `/shop`.

---

## 📁 Структура проекта

```
src/shop_bot/
  __main__.py            запуск приложения (Flask + asyncio)
  runtime_config.py      пути, порты, TLS, автозапуск
  bot/                   Telegram-бот: хэндлеры, клавиатуры, админка
  data_manager/          SQLite, планировщик, бэкапы, мониторинг
  modules/               интеграция с 3x-ui, Happ
  webhook_server/        веб-панель (Flask + Jinja2)
install.sh               установщик (--native / --docker)
uninstall.sh             удаление
docs/INSTALL.md          подробная документация
```

---

## 💻 Локальный запуск

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
cp .env.example .env             # заполните SHOPBOT_SECRET_KEY
python -m shop_bot
```

Панель будет доступна на `http://127.0.0.1:1488/login` (логин/пароль по
умолчанию `admin`/`admin` — смените их в настройках).

---

## 🙏 Происхождение и благодарности

Проект вырос из открытого Telegram-бота **3xui-shopbot**, который написал
**[baphosa](https://github.com/baphosa)** — <https://github.com/baphosa/3xui-shopbot>.

Исходный код был взят за основу и переработан:

- конфигурация вынесена в переменные окружения и `.env` (`runtime_config.py`);
- добавлены установщик `install.sh` (native/systemd и Docker) и `uninstall.sh`;
- переработана веб-панель и структура шаблонов;
- пароли панели и SSH теперь шифруются в SQLite (Fernet, ключ из `SHOPBOT_SECRET_KEY`);
- опрос Telegram устойчив к сетевым сбоям (reconnect с backoff + watchdog);
- добавлена автоочистка старых метрик и исправлены мелочи (webhook-коды, статика,
  прокрутка страницы настроек).

Оригинальный автор не участвовал в этих изменениях и не несёт ответственности
за текущую версию. Если нужен исходный бот без переделок — смотрите репозиторий
[baphosa/3xui-shopbot](https://github.com/baphosa/3xui-shopbot).

---

## 📄 Лицензия

GNU General Public License v3.0 — см. [LICENSE](LICENSE).

Проект является производной работой от [3xui-shopbot](https://github.com/baphosa/3xui-shopbot)
(baphosa) и распространяется на тех же условиях GPL-3.0.
