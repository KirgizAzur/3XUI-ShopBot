import logging
import threading
import asyncio
import signal
import re
try:
    # Helps show ANSI colors on Windows terminals and some TTY-less streams
    import colorama  # type: ignore
    colorama_available = True
except Exception:
    colorama_available = False

from shop_bot import runtime_config
from shop_bot.data_manager import database

def main():
    if colorama_available:
        try:
            colorama.just_fix_windows_console()
        except Exception:
            pass
    # Colored, concise logging formatter
    class ColoredFormatter(logging.Formatter):
        COLORS = {
            'DEBUG': '\x1b[36m',    # Cyan
            'INFO': '\x1b[32m',     # Green
            'WARNING': '\x1b[33m',  # Yellow
            'ERROR': '\x1b[31m',    # Red
            'CRITICAL': '\x1b[41m', # Red background
        }
        RESET = '\x1b[0m'

        def format(self, record: logging.LogRecord) -> str:
            level = record.levelname
            color = self.COLORS.get(level, '')
            reset = self.RESET if color else ''
            # Compact example: [12:34:56] [INFO] Message
            fmt = f"%(asctime)s [%(levelname)s] %(message)s"
            # Time only
            datefmt = "%H:%M:%S"
            base = logging.Formatter(fmt=fmt, datefmt=datefmt)
            msg = base.format(record)
            if color:
                # Color only the [LEVEL] part
                msg = msg.replace(f"[{level}]", f"{color}[{level}]{reset}")
            return msg

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    # Clean existing handlers to avoid duplicate logs
    for h in list(root.handlers):
        root.removeHandler(h)
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(ColoredFormatter())
    root.addHandler(ch)

    # Suppress noisy third-party loggers
    logging.getLogger('werkzeug').setLevel(logging.WARNING)
    # Вернём aiogram.event на INFO, но переведём сообщения фильтром ниже
    aio_event_logger = logging.getLogger('aiogram.event')
    aio_event_logger.setLevel(logging.INFO)
    logging.getLogger('aiogram.dispatcher').setLevel(logging.WARNING)
    logging.getLogger('aiohttp').setLevel(logging.WARNING)
    logging.getLogger('paramiko').setLevel(logging.WARNING)
    logging.getLogger('urllib3').setLevel(logging.WARNING)

    class RussianizeAiogramFilter(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            try:
                msg = record.getMessage()
                if 'Update id=' in msg:
                    # Пример исходной строки:
                    # "Update id=236398370 is handled. Duration 877 ms by bot id=8241346998"
                    m = re.search(r"Update id=(\d+)\s+is\s+(not handled|handled)\.\s+Duration\s+(\d+)\s+ms\s+by bot id=(\d+)", msg)
                    if m:
                        upd_id, state, dur_ms, bot_id = m.groups()
                        state_ru = 'не обработано' if state == 'not handled' else 'обработано'
                        msg = f"Обновление {upd_id} {state_ru} за {dur_ms} мс (бот {bot_id})"
                        record.msg = msg
                        record.args = ()
                    else:
                        # Фолбэк: минимальная русификация
                        msg = msg.replace('Update id=', 'Обновление ')
                        msg = msg.replace(' is handled.', ' обработано.')
                        msg = msg.replace(' is not handled.', ' не обработано.')
                        msg = msg.replace('Duration', 'за')
                        msg = msg.replace('by bot id=', '(бот ')
                        if msg.endswith(')') is False and 'бот ' in msg:
                            msg = msg + ')'
                        record.msg = msg
                        record.args = ()
            except Exception:
                pass
            return True

    # Навешиваем фильтр только на aiogram.event
    aio_event_logger.addFilter(RussianizeAiogramFilter())
    logger = logging.getLogger(__name__)

    # ВАЖНО: сначала инициализируем базу данных, чтобы таблицы (включая bot_settings) были созданы
    database.initialize_db()
    try:
        database.migrate_secrets_to_encrypted()
    except Exception as e:
        logger.error(f"Не удалось зашифровать секреты в БД: {e}")
    logger.info("Проверка инициализации базы данных завершена.")

    # Импортируем модули, которые косвенно тянут handlers.py, только после инициализации БД
    from shop_bot.bot_controller import BotController
    from shop_bot.webhook_server.app import create_webhook_app
    from shop_bot.data_manager.scheduler import periodic_subscription_check

    bot_controller = BotController()
    flask_app = create_webhook_app(bot_controller)

    if runtime_config.BEHIND_PROXY:
        try:
            from werkzeug.middleware.proxy_fix import ProxyFix

            # Nginx передаёт X-Forwarded-* — нужно для корректных редиректов и ссылок.
            flask_app.wsgi_app = ProxyFix(
                flask_app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=0
            )
        except Exception:
            logger.debug("ProxyFix недоступен", exc_info=True)
    
    async def shutdown(sig: signal.Signals, loop: asyncio.AbstractEventLoop):
        logger.info(f"Получен сигнал: {sig.name}. Запускаю завершение работы...")
        if bot_controller.get_status()["is_running"]:
            bot_controller.stop()
            await asyncio.sleep(2)
        tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        if tasks:
            [task.cancel() for task in tasks]
            await asyncio.gather(*tasks, return_exceptions=True)
        loop.stop()

    def _install_signal_handlers(loop: asyncio.AbstractEventLoop):
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, lambda sig=sig: asyncio.create_task(shutdown(sig, loop)))
                continue
            except (NotImplementedError, RuntimeError):
                # Windows и часть сторонних event loop'ов не поддерживают
                # add_signal_handler — используем обычный signal.signal.
                pass
            try:
                signal.signal(sig, lambda *_: asyncio.create_task(shutdown(sig, loop)))
            except Exception:
                logger.debug("Не удалось установить обработчик сигнала %s", sig.name)

    async def _autostart_bot():
        # Даём Flask-панели и планировщику немного времени на инициализацию.
        await asyncio.sleep(3)
        try:
            result = bot_controller.start()
            if result.get("status") == "success":
                logger.info("Автозапуск Telegram-бота: %s", result.get("message"))
            else:
                logger.warning("Автозапуск Telegram-бота не выполнен: %s", result.get("message"))
        except Exception as exc:
            logger.error("Ошибка автозапуска Telegram-бота: %s", exc, exc_info=True)

        # Support-бот (если настроен) — поднимаем вместе с основным,
        # чтобы после перезагрузки сервера работали оба.
        try:
            from shop_bot.webhook_server import app as webapp
            support = webapp._support_bot_controller
            support.set_loop(asyncio.get_running_loop())
            sresult = support.start()
            if sresult.get("status") == "success":
                logger.info("Автозапуск support-бота: %s", sresult.get("message"))
            else:
                logger.warning("Автозапуск support-бота не выполнен: %s", sresult.get("message"))
        except Exception as exc:
            logger.error("Ошибка автозапуска support-бота: %s", exc, exc_info=True)

    async def start_services():
        loop = asyncio.get_running_loop()
        bot_controller.set_loop(loop)
        flask_app.config['EVENT_LOOP'] = loop

        _install_signal_handlers(loop)

        ssl_ctx = runtime_config.ssl_context()
        if ssl_ctx is None and (runtime_config.SSL_CERT or runtime_config.SSL_KEY):
            logger.warning(
                "Заданы SHOPBOT_SSL_CERT/SHOPBOT_SSL_KEY, но файлы сертификатов не найдены. "
                "Панель запускается по HTTP."
            )
        scheme = "https" if ssl_ctx else "http"

        def run_flask(port: int, label: str):
            try:
                flask_app.run(
                    host=runtime_config.BIND_HOST,
                    port=port,
                    use_reloader=False,
                    debug=False,
                    ssl_context=ssl_ctx,
                )
            except Exception as exc:
                logger.error("Flask (%s) остановлен: %s", label, exc, exc_info=True)

        panel_thread = threading.Thread(
            target=run_flask,
            args=(runtime_config.PANEL_PORT, "panel"),
            daemon=True,
            name="flask-panel",
        )
        panel_thread.start()
        logger.info(
            "Веб-панель запущена: %s://%s:%s",
            scheme,
            runtime_config.BIND_HOST,
            runtime_config.PANEL_PORT,
        )

        if runtime_config.WEBHOOK_PORT and runtime_config.WEBHOOK_PORT != runtime_config.PANEL_PORT:
            webhook_thread = threading.Thread(
                target=run_flask,
                args=(runtime_config.WEBHOOK_PORT, "webhooks"),
                daemon=True,
                name="flask-webhooks",
            )
            webhook_thread.start()
            logger.info(
                "Вебхуки запущены: %s://%s:%s",
                scheme,
                runtime_config.BIND_HOST,
                runtime_config.WEBHOOK_PORT,
            )

        logger.info("Приложение запущено. Бота можно стартовать из веб-панели.")
        asyncio.create_task(periodic_subscription_check(bot_controller))

        if runtime_config.AUTOSTART_BOT:
            asyncio.create_task(_autostart_bot())

        # Бесконечное ожидание в мягком цикле сна, чтобы корректно ловить отмену без трейсбека
        try:
            while True:
                await asyncio.sleep(3600)
        except asyncio.CancelledError:
            # Нормальное завершение: заглушаем исключение отмены
            logger.info("Главная задача отменена, выполняю корректное завершение...")
            return

    try:
        asyncio.run(start_services())
    except asyncio.CancelledError:
        # Может всплыть при остановке цикла — игнорируем как штатное поведение
        logger.info("Получен сигнал остановки, сервисы остановлены.")
    finally:
        logger.info("Приложение завершается.")

if __name__ == "__main__":
    main()
