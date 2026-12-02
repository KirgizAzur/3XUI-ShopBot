import logging
import os
import uuid
import qrcode
import aiohttp
import re
import aiohttp
import json
import base64
import asyncio
import hashlib

from urllib.parse import urlencode
from hmac import compare_digest
from functools import wraps
from yookassa import Payment
from io import BytesIO
from datetime import datetime, timedelta
from aiosend import CryptoPay, TESTNET
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Optional

from pytonconnect import TonConnect
from pytonconnect.exceptions import UserRejectsError
from aiogram import Bot, Router, F, types, html
from aiogram.types import BufferedInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.enums import ChatMemberStatus
from aiogram.utils.keyboard import InlineKeyboardBuilder

from shop_bot.bot import keyboards
from shop_bot.modules import xui_api
from shop_bot.data_manager.database import (
    get_user, add_new_key, get_user_keys, update_user_stats,
    register_user_if_not_exists, get_next_key_number, get_key_by_id,
    update_key_info, set_trial_used, set_terms_agreed, get_setting, get_all_hosts,
    get_plans_for_host, get_plan_by_id, log_transaction, get_referral_count,
    create_pending_transaction, get_all_users,
    create_support_ticket, add_support_message, get_user_tickets,
    get_ticket, get_ticket_messages, set_ticket_status, update_ticket_thread_info,
    get_ticket_by_thread,
    update_key_host_and_info,
    get_balance, deduct_from_balance,
    get_key_by_email, add_to_balance,
    add_to_referral_balance_all, get_referral_balance_all,
    get_referral_balance,
    is_admin,
    set_referral_start_bonus_received,
    find_and_complete_pending_transaction,
    check_promo_code_available,
    redeem_promo_code,
    update_promo_code_status,
    get_admin_ids,
    get_host,
)
from shop_bot.config import (
    CHOOSE_PLAN_MESSAGE,
    CHOOSE_PAYMENT_METHOD_MESSAGE,
    VPN_INACTIVE_TEXT,
    VPN_NO_DATA_TEXT,
    get_profile_text,
    get_vpn_active_text,
    get_key_info_text,
    get_purchase_success_text,
)

TELEGRAM_BOT_USERNAME = get_setting("telegram_bot_username")
PAYMENT_METHODS: dict = {}
ADMIN_ID = int(get_setting("admin_id")) if get_setting("admin_id") else None
CRYPTO_BOT_TOKEN = get_setting("cryptobot_token")

logger = logging.getLogger(__name__)

class KeyPurchase(StatesGroup):
    waiting_for_host_selection = State()
    waiting_for_plan_selection = State()

class Onboarding(StatesGroup):
    waiting_for_subscription_and_agreement = State()

class PaymentProcess(StatesGroup):
    waiting_for_payment_method = State()
    waiting_for_promo_code = State()

 
class TopUpProcess(StatesGroup):
    waiting_for_amount = State()
    waiting_for_topup_method = State()


class SupportDialog(StatesGroup):
    waiting_for_subject = State()
    waiting_for_message = State()
    waiting_for_reply = State()

def is_valid_email(email: str) -> bool:
    pattern = r'^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$'
    return re.match(pattern, email) is not None

async def safe_edit_or_send(message: types.Message, text: str = None, reply_markup=None, photo_path: str = None, disable_web_page_preview: bool = False, **kwargs):
    """
    Универсальная функция для безопасного редактирования или отправки сообщения.
    Если сообщение содержит фото, удаляет его и отправляет новое.
    Поддерживает все параметры edit_text/send_message.
    """
    try:
        # Пытаемся отредактировать сообщение
        if photo_path:
            # Если нужно отправить фото
            await message.edit_caption(caption=text, reply_markup=reply_markup)
        else:
            # Если нужно отправить текст
            await message.edit_text(text, reply_markup=reply_markup, disable_web_page_preview=disable_web_page_preview, **kwargs)
    except TelegramBadRequest as e:
        # Если не получилось отредактировать (например, сообщение с фото, а мы пытаемся edit_text)
        # Удаляем старое сообщение и отправляем новое
        try:
            await message.delete()
        except Exception:
            pass

        # Отправляем новое сообщение
        bot = message.bot
        if photo_path:
            await bot.send_photo(
                chat_id=message.chat.id,
                photo=types.FSInputFile(photo_path),
                caption=text,
                reply_markup=reply_markup
            )
        else:
            await bot.send_message(
                chat_id=message.chat.id,
                text=text,
                reply_markup=reply_markup,
                disable_web_page_preview=disable_web_page_preview,
                **kwargs
            )
    except Exception as e:
        logger.error(f"Ошибка при редактировании/отправке сообщения: {e}")

async def show_main_menu(message: types.Message, edit_message: bool = False):
    user_id = message.chat.id
    user_db_data = get_user(user_id)
    user_keys = get_user_keys(user_id)

    trial_available = not (user_db_data and user_db_data.get('trial_used'))
    is_admin_flag = is_admin(user_id)

    custom_main_text = get_setting("main_menu_text")
    text = (custom_main_text or "<b>🏠 Главное меню</b>")
    keyboard = keyboards.create_main_menu_keyboard(user_keys, trial_available, is_admin_flag)
    

    # Путь к изображению баннера
    import os
    banner_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "images", "banner.png")

    # Проверяем, существует ли файл
    if os.path.exists(banner_path):
        # Отправляем фото с caption и кнопками
        if edit_message:
            try:
                # При редактировании удаляем старое сообщение
                await message.delete()
            except Exception as e:
                logger.warning(f"Не удалось удалить старое сообщение: {e}")

        # Отправляем новое сообщение с фото
        try:
            # Используем chat.id для отправки нового сообщения
            from aiogram import Bot
            bot = message.bot
            await bot.send_photo(
                chat_id=message.chat.id,
                photo=types.FSInputFile(banner_path),
                caption=text,
                reply_markup=keyboard
            )
        except Exception as e:
            logger.warning(f"Не удалось отправить фото: {e}")
            # Fallback: отправляем без фото
            try:
                await bot.send_message(
                    chat_id=message.chat.id,
                    text=text,
                    reply_markup=keyboard
                )
            except Exception as e2:
                logger.error(f"Не удалось отправить сообщение: {e2}")
    else:
        # Если файл не существует, отправляем только текст (старое поведение)
        logger.warning(f"Файл баннера не найден: {banner_path}")
        if edit_message:
            try:
                await safe_edit_or_send(message, text, reply_markup=keyboard)
            except TelegramBadRequest:
                pass
        else:
            await message.answer(text, reply_markup=keyboard)

async def process_successful_onboarding(callback: types.CallbackQuery, state: FSMContext):
    """Завершает онбординг: ставит флаг согласия и открывает главное меню."""
    user_id = callback.from_user.id
    try:
        set_terms_agreed(user_id)
    except Exception as e:
        logger.error(f"Не удалось установить согласие с условиями для пользователя {user_id}: {e}")
    try:
        await callback.answer()
    except Exception:
        pass
    try:
        await show_main_menu(callback.message, edit_message=True)
    except Exception:
        try:
            await callback.message.answer("✅ Требования выполнены. Открываю меню...")
        except Exception:
            pass
    try:
        await state.clear()
    except Exception:
        pass

def registration_required(f):
    @wraps(f)
    async def decorated_function(event: types.Update, *args, **kwargs):
        user_id = event.from_user.id
        user_data = get_user(user_id)
        if user_data:
            return await f(event, *args, **kwargs)
        else:
            message_text = "Пожалуйста, для начала работы со мной, отправьте команду /start"
            if isinstance(event, types.CallbackQuery):
                await event.answer(message_text, show_alert=True)
            else:
                await event.answer(message_text)
    return decorated_function

def get_user_router() -> Router:
    user_router = Router()

    # Helpers for Telegram Stars
    def _get_stars_rate() -> Decimal:
        try:
            rate_raw = get_setting("stars_per_rub") or "1"
            rate = Decimal(str(rate_raw))
            if rate <= 0:
                rate = Decimal("1")
            return rate
        except Exception:
            return Decimal("1")

    def _calc_stars_amount(amount_rub: Decimal) -> int:
        rate = _get_stars_rate()
        try:
            stars = (amount_rub * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        except Exception:
            stars = (amount_rub * rate)
        try:
            return int(stars)
        except Exception:
            return int(float(stars))

    @user_router.message(CommandStart())
    async def start_handler(message: types.Message, state: FSMContext, bot: Bot, command: CommandObject):
        user_id = message.from_user.id
        username = message.from_user.username or message.from_user.full_name
        referrer_id = None

        if command.args and command.args.startswith('ref_'):
            try:
                potential_referrer_id = int(command.args.split('_')[1])
                if potential_referrer_id != user_id:
                    referrer_id = potential_referrer_id
                    logger.info(f"Новый пользователь {user_id} был приглашен пользователем {referrer_id}")
            except (IndexError, ValueError):
                logger.warning(f"Получен некорректный реферальный код: {command.args}")
                
        register_user_if_not_exists(user_id, username, referrer_id)
        user_id = message.from_user.id
        username = message.from_user.username or message.from_user.full_name
        user_data = get_user(user_id)

        # Бонус при старте для пригласившего (fixed_start_referrer): единоразово, когда новый пользователь запускает бота по реферальной ссылке
        try:
            reward_type = (get_setting("referral_reward_type") or "percent_purchase").strip()
        except Exception:
            reward_type = "percent_purchase"
        if reward_type == "fixed_start_referrer" and referrer_id and user_data and not user_data.get('referral_start_bonus_received'):
            try:
                amount_raw = get_setting("referral_on_start_referrer_amount") or "20"
                start_bonus = Decimal(str(amount_raw)).quantize(Decimal("0.01"))
            except Exception:
                start_bonus = Decimal("20.00")
            if start_bonus > 0:
                try:
                    ok = add_to_balance(int(referrer_id), float(start_bonus))
                except Exception as e:
                    logger.warning(f"Реферальный стартовый бонус: не удалось добавить к балансу для реферера {referrer_id}: {e}")
                    ok = False
                # Увеличиваем суммарный заработок по рефералке
                try:
                    add_to_referral_balance_all(int(referrer_id), float(start_bonus))
                except Exception as e:
                    logger.warning(f"Реферальный стартовый бонус: не удалось увеличить общий реферальный баланс для {referrer_id}: {e}")
                # Помечаем, что для этого нового пользователя старт уже обработан, чтобы не дублировать при повторном /start
                try:
                    set_referral_start_bonus_received(user_id)
                except Exception:
                    pass
                # Уведомим пригласившего
                try:
                    await bot.send_message(
                        chat_id=int(referrer_id),
                        text=(
                            "🎁 Начисление за приглашение!\n"
                            f"Новый пользователь: {message.from_user.full_name} (ID: {user_id})\n"
                            f"Бонус: {float(start_bonus):.2f} RUB"
                        )
                    )
                except Exception:
                    pass

        if user_data and user_data.get('agreed_to_terms'):
            # Отправляем приветствие с reply клавиатурой
            await message.answer(
                f"👋 Снова здравствуйте, {html.bold(message.from_user.full_name)}!",
                reply_markup=keyboards.main_reply_keyboard
            )
            # Показываем главное меню с фото
            await show_main_menu(message)
            return

        terms_url = get_setting("terms_url")
        privacy_url = get_setting("privacy_url")
        channel_url = get_setting("channel_url")

        if not channel_url and (not terms_url or not privacy_url):
            set_terms_agreed(user_id)
            await show_main_menu(message)
            return

        is_subscription_forced = get_setting("force_subscription") == "true"
        
        show_welcome_screen = (is_subscription_forced and channel_url) or (terms_url and privacy_url)

        if not show_welcome_screen:
            set_terms_agreed(user_id)
            await show_main_menu(message)
            return

        welcome_parts = ["<b>Добро пожаловать!</b>\n"]
        
        if is_subscription_forced and channel_url:
            welcome_parts.append("Для доступа ко всем функциям, пожалуйста, подпишитесь на наш канал.")
        
        if terms_url and privacy_url:
            welcome_parts.append(
                "Также необходимо ознакомиться и принять наши "
                f"<a href='{terms_url}'>Условия использования</a> и "
                f"<a href='{privacy_url}'>Политику конфиденциальности</a>."
            )
        
        welcome_parts.append("\nПосле этого нажмите кнопку ниже.")
        final_text = "\n".join(welcome_parts)

        # Путь к изображению баннера
        import os
        banner_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "images", "banner.png")

        # Проверяем, существует ли файл
        if os.path.exists(banner_path):
            try:
                await message.answer_photo(
                    photo=types.FSInputFile(banner_path),
                    caption=final_text,
                    reply_markup=keyboards.create_welcome_keyboard(
                        channel_url=channel_url,
                        is_subscription_forced=is_subscription_forced
                    )
                )
            except Exception as e:
                logger.warning(f"Не удалось отправить приветственное фото: {e}")
                # Fallback: отправляем без фото
                await message.answer(
                    final_text,
                    reply_markup=keyboards.create_welcome_keyboard(
                        channel_url=channel_url,
                        is_subscription_forced=is_subscription_forced
                    ),
                    disable_web_page_preview=True
                )
        else:
            # Если файл не существует, отправляем только текст
            await message.answer(
                final_text,
                reply_markup=keyboards.create_welcome_keyboard(
                    channel_url=channel_url,
                    is_subscription_forced=is_subscription_forced
                ),
                disable_web_page_preview=True
            )
        await state.set_state(Onboarding.waiting_for_subscription_and_agreement)

    @user_router.callback_query(Onboarding.waiting_for_subscription_and_agreement, F.data == "check_subscription_and_agree")
    async def check_subscription_handler(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
        user_id = callback.from_user.id
        channel_url = get_setting("channel_url")
        is_subscription_forced = get_setting("force_subscription") == "true"

        if not is_subscription_forced or not channel_url:
            await process_successful_onboarding(callback, state)
            return
            
        try:
            if '@' not in channel_url and 't.me/' not in channel_url:
                logger.error(f"Неверный формат URL канала: {channel_url}. Пропускаем проверку подписки.")
                await process_successful_onboarding(callback, state)
                return

            channel_id = '@' + channel_url.split('/')[-1] if 't.me/' in channel_url else channel_url
            member = await bot.get_chat_member(chat_id=channel_id, user_id=user_id)
            
            if member.status in [ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR]:
                await process_successful_onboarding(callback, state)
            else:
                await callback.answer("Вы еще не подписались на канал. Пожалуйста, подпишитесь и попробуйте снова.", show_alert=True)

        except Exception as e:
            logger.error(f"Ошибка при проверке подписки для user_id {user_id} на канал {channel_url}: {e}")
            await callback.answer("Не удалось проверить подписку. Убедитесь, что бот является администратором канала. Попробуйте позже.", show_alert=True)

    @user_router.message(Onboarding.waiting_for_subscription_and_agreement)
    async def onboarding_fallback_handler(message: types.Message):
        await message.answer("Пожалуйста, выполните требуемые действия и нажмите на кнопку в сообщении выше.")

    @user_router.message(F.text == "🏠 Главное меню")
    @registration_required
    async def main_menu_handler(message: types.Message):
        await show_main_menu(message)

    @user_router.callback_query(F.data == "back_to_main_menu")
    @registration_required
    async def back_to_main_menu_handler(callback: types.CallbackQuery):
        await callback.answer()
        await show_main_menu(callback.message, edit_message=True)

    @user_router.callback_query(F.data == "show_main_menu")
    @registration_required
    async def show_main_menu_cb(callback: types.CallbackQuery):
        await callback.answer()
        await show_main_menu(callback.message, edit_message=True)

    @user_router.callback_query(F.data == "show_profile")
    @registration_required
    async def profile_handler_callback(callback: types.CallbackQuery):
        await callback.answer()
        user_id = callback.from_user.id
        user_db_data = get_user(user_id)
        user_keys = get_user_keys(user_id)
        if not user_db_data:
            await callback.answer("Не удалось получить данные профиля.", show_alert=True)
            return
        username = html.bold(user_db_data.get('username', 'Пользователь'))
        total_spent, total_months = user_db_data.get('total_spent', 0), user_db_data.get('total_months', 0)
        now = datetime.now()
        active_keys = [key for key in user_keys if datetime.fromisoformat(key['expiry_date']) > now]
        if active_keys:
            latest_key = max(active_keys, key=lambda k: datetime.fromisoformat(k['expiry_date']))
            latest_expiry_date = datetime.fromisoformat(latest_key['expiry_date'])
            time_left = latest_expiry_date - now
            vpn_status_text = get_vpn_active_text(time_left.days, time_left.seconds // 3600)
        elif user_keys: vpn_status_text = VPN_INACTIVE_TEXT
        else: vpn_status_text = VPN_NO_DATA_TEXT
        final_text = get_profile_text(username, total_spent, total_months, vpn_status_text, user_id=user_id)
        # Баланс: основной + реферальные метрики
        try:
            main_balance = get_balance(user_id)
        except Exception:
            main_balance = 0.0
        final_text += f"\n\n💼 <b>Основной баланс:</b> {main_balance:.0f} RUB"
        # Реферальная информация
        try:
            referral_count = get_referral_count(user_id)
        except Exception:
            referral_count = 0
        try:
            total_ref_earned = float(get_referral_balance_all(user_id))
        except Exception:
            total_ref_earned = 0.0
        final_text += (
            f"\n🤝 <b>Рефералы:</b> {referral_count}"
            f"\n💰 <b>Заработано по рефералке (всего):</b> {total_ref_earned:.2f} RUB"
        )
        await safe_edit_or_send(callback.message, final_text, reply_markup=keyboards.create_profile_keyboard())

    @user_router.callback_query(F.data == "profile_info")
    @registration_required
    async def profile_info_handler(callback: types.CallbackQuery):
        await callback.answer()
        user_id = callback.from_user.id
        user_db_data = get_user(user_id)
        user_keys = get_user_keys(user_id)
        
        if not user_db_data:
            await callback.answer("Не удалось получить данные профиля.", show_alert=True)
            return
            
        username = html.bold(user_db_data.get('username', 'Пользователь'))
        total_spent = user_db_data.get('total_spent', 0)
        total_months = user_db_data.get('total_months', 0)
        
        now = datetime.now()
        active_keys = [key for key in user_keys if datetime.fromisoformat(key['expiry_date']) > now]
        
        if active_keys:
            latest_key = max(active_keys, key=lambda k: datetime.fromisoformat(k['expiry_date']))
            latest_expiry_date = datetime.fromisoformat(latest_key['expiry_date'])
            time_left = latest_expiry_date - now
            vpn_status_text = get_vpn_active_text(time_left.days, time_left.seconds // 3600)
        elif user_keys:
            vpn_status_text = VPN_INACTIVE_TEXT
        else:
            vpn_status_text = VPN_NO_DATA_TEXT
            
        final_text = get_profile_text(username, total_spent, total_months, vpn_status_text, user_id=user_id)
        
        # Добавляем дополнительную информацию
        final_text += f"\n\n📊 <b>Статистика:</b>"
        final_text += f"\n🔑 <b>Всего ключей:</b> {len(user_keys)}"
        final_text += f"\n✅ <b>Активных ключей:</b> {len(active_keys)}"
        final_text += f"\n💸 <b>Потрачено всего:</b> {total_spent:.2f} RUB"
        final_text += f"\n📅 <b>Месяцев подписки:</b> {total_months}"
        
        builder = InlineKeyboardBuilder()
        builder.button(text="⬅️ Назад", callback_data="show_profile")
        await safe_edit_or_send(callback.message, final_text, reply_markup=builder.as_markup())

    @user_router.callback_query(F.data == "profile_balance")
    @registration_required
    async def profile_balance_handler(callback: types.CallbackQuery):
        await callback.answer()
        user_id = callback.from_user.id
        
        try:
            main_balance = get_balance(user_id)
        except Exception:
            main_balance = 0.0
            
        try:
            referral_count = get_referral_count(user_id)
        except Exception:
            referral_count = 0
            
        try:
            total_ref_earned = float(get_referral_balance_all(user_id))
        except Exception:
            total_ref_earned = 0.0
            
        try:
            ref_balance = float(get_referral_balance(user_id))
        except Exception:
            ref_balance = 0.0
        
        text = f"💰 <b>Информация о балансе</b>\n\n"
        text += f"💼 <b>Основной баланс:</b> {main_balance:.2f} RUB\n"
        text += f"🤝 <b>Реферальный баланс:</b> {ref_balance:.2f} RUB\n"
        text += f"📊 <b>Всего заработано по рефералке:</b> {total_ref_earned:.2f} RUB\n"
        text += f"👥 <b>Приглашено пользователей:</b> {referral_count}\n\n"
        text += f"💡 <b>Совет:</b> Используйте реферальный баланс для покупки ключей!"
        
        builder = InlineKeyboardBuilder()
        builder.button(text="💳 Пополнить", callback_data="top_up_start")
        builder.button(text="⬅️ Назад", callback_data="show_profile")
        builder.adjust(1)
        await safe_edit_or_send(callback.message, text, reply_markup=builder.as_markup())

    @user_router.callback_query(F.data == "main_menu")
    @registration_required
    async def profile_main_menu_handler(callback: types.CallbackQuery):
        await callback.answer()
        await show_main_menu(callback.message, edit_message=True)

    @user_router.callback_query(F.data == "top_up_start")
    @registration_required
    async def topup_start_handler(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer()
        await safe_edit_or_send(callback.message, 
            "Введите сумму пополнения в рублях (например, 300):\nМинимум: 1 RUB, максимум: 100000 RUB",
        )
        await state.set_state(TopUpProcess.waiting_for_amount)

    @user_router.message(TopUpProcess.waiting_for_amount)
    async def topup_amount_input(message: types.Message, state: FSMContext):
        text = (message.text or "").replace(",", ".").strip()
        try:
            amount = Decimal(text)
        except Exception:
            await message.answer("❌ Введите корректную сумму, например: 300")
            return
        if amount <= 0:
            await message.answer("❌ Сумма должна быть положительной")
            return
        if amount < Decimal("1"):
            await message.answer("❌ Минимальная сумма пополнения: 1 RUB")
            return
        if amount > Decimal("100000"):
            await message.answer("❌ Максимальная сумма пополнения: 100000 RUB")
            return
        final_amount = amount.quantize(Decimal("0.01"))
        await state.update_data(topup_amount=float(final_amount))
        await message.answer(
            f"К пополнению: {final_amount:.2f} RUB\nВыберите способ оплаты:",
            reply_markup=keyboards.create_topup_payment_method_keyboard(PAYMENT_METHODS)
        )
        await state.set_state(TopUpProcess.waiting_for_topup_method)

    @user_router.callback_query(TopUpProcess.waiting_for_topup_method, F.data == "topup_pay_yookassa")
    async def topup_pay_yookassa(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer("Создаю ссылку на оплату...")
        data = await state.get_data()
        amount = Decimal(str(data.get('topup_amount', 0)))
        if amount <= 0:
            await safe_edit_or_send(callback.message, "❌ Некорректная сумма пополнения. Повторите ввод.")
            await state.clear()
            return
        user_id = callback.from_user.id
        price_str_for_api = f"{amount:.2f}"
        price_float_for_metadata = float(amount)

        try:
            # Сформируем чек, если указан email для чеков
            customer_email = get_setting("receipt_email")
            receipt = None
            if customer_email and is_valid_email(customer_email):
                receipt = {
                    "customer": {"email": customer_email},
                    "items": [{
                        "description": f"Пополнение баланса",
                        "quantity": "1.00",
                        "amount": {"value": price_str_for_api, "currency": "RUB"},
                        "vat_code": 1,
                        "payment_subject": "service",
                        "payment_mode": "full_payment"
                    }]
                }

            payment_payload = {
                "amount": {"value": price_str_for_api, "currency": "RUB"},
                "confirmation": {"type": "redirect", "return_url": f"https://t.me/{TELEGRAM_BOT_USERNAME}"},
                "capture": True,
                "description": f"Пополнение баланса на {price_str_for_api} RUB",
                "metadata": {
                    "user_id": str(user_id),
                    "price": f"{price_float_for_metadata:.2f}",
                    "action": "top_up",
                    "payment_method": "YooKassa"
                }
            }
            if receipt:
                payment_payload['receipt'] = receipt
            payment = Payment.create(payment_payload, uuid.uuid4())
            await state.clear()
            await safe_edit_or_send(callback.message, 
                "Нажмите на кнопку ниже для оплаты:",
                reply_markup=keyboards.create_payment_keyboard(payment.confirmation.confirmation_url)
            )
        except Exception as e:
            logger.error(f"Не удалось создать платеж YooKassa для пополнения: {e}", exc_info=True)
            await callback.message.answer("Не удалось создать ссылку на оплату.")
            await state.clear()

    @user_router.callback_query(TopUpProcess.waiting_for_topup_method, F.data == "topup_pay_yoomoney")
    async def topup_pay_yoomoney(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer("Готовлю ЮMoney…")
        data = await state.get_data()
        amount = Decimal(str(data.get('topup_amount', 0)))
        if amount <= 0:
            await safe_edit_or_send(callback.message, "❌ Некорректная сумма пополнения. Повторите ввод.")
            await state.clear()
            return
        ym_wallet = (get_setting("yoomoney_wallet") or "").strip()
        if not ym_wallet:
            await safe_edit_or_send(callback.message, "❌ Оплата через ЮMoney временно недоступна.")
            await state.clear()
            return
        user_id = callback.from_user.id
        payment_id = str(uuid.uuid4())
        metadata = {
            "payment_id": payment_id,
            "user_id": user_id,
            "price": float(amount),
            "action": "top_up",
            "payment_method": "YooMoney",
        }
        try:
            create_pending_transaction(payment_id, user_id, float(amount), metadata)
        except Exception as e:
            logger.warning(f"YooMoney пополнение: не удалось создать ожидающую транзакцию: {e}")
        try:
            success_url = f"https://t.me/{TELEGRAM_BOT_USERNAME}" if TELEGRAM_BOT_USERNAME else None
        except Exception:
            success_url = None
        pay_url = _build_yoomoney_quickpay_url(
            wallet=ym_wallet,
            amount=float(amount),
            label=payment_id,
            success_url=success_url,
            targets=f"Пополнение на {amount:.2f} RUB",
        )
        await state.clear()
        await safe_edit_or_send(callback.message,
            "Нажмите на кнопку ниже для оплаты:",
            reply_markup=keyboards.create_payment_keyboard(pay_url)
        )

    @user_router.callback_query(TopUpProcess.waiting_for_topup_method, F.data == "topup_pay_stars")
    async def topup_pay_stars(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
        await callback.answer("Готовлю счёт в Stars…")
        data = await state.get_data()
        amount_rub = Decimal(str(data.get('topup_amount', 0)))
        if amount_rub <= 0:
            await safe_edit_or_send(callback.message, "❌ Некорректная сумма пополнения. Повторите ввод.")
            await state.clear()
            return
        stars_count = _calc_stars_amount(amount_rub.quantize(Decimal("0.01")))
        # Для Telegram Stars payload должен быть коротким (до 128 байт). Используем UUID
        # и сохраняем полные метаданные во временную pending‑транзакцию.
        payment_id = str(uuid.uuid4())
        metadata = {
            "user_id": callback.from_user.id,
            "price": float(amount_rub),
            "action": "top_up",
            "payment_method": "Stars",
        }
        try:
            create_pending_transaction(payment_id, callback.from_user.id, float(amount_rub), metadata)
        except Exception as e:
            logger.warning(f"Stars пополнение: не удалось создать ожидающую транзакцию: {e}")
        payload = payment_id
        title = (get_setting("stars_title") or "Пополнение баланса")
        description = (get_setting("stars_description") or f"Пополнение на {amount_rub} RUB")
        try:
            await bot.send_invoice(
                chat_id=callback.message.chat.id,
                title=title,
                description=description,
                payload=payload,
                currency="XTR",
                prices=[types.LabeledPrice(label="Пополнение", amount=stars_count)],
            )
            await state.clear()
        except Exception as e:
            logger.error(f"Не удалось отправить счет Stars для пополнения: {e}")
            await safe_edit_or_send(callback.message, "❌ Не удалось создать счёт Stars. Попробуйте другой способ оплаты.")
            await state.clear()
            return

    @user_router.callback_query(TopUpProcess.waiting_for_topup_method, (F.data == "topup_pay_cryptobot") | (F.data == "topup_pay_heleket") | (F.data == "topup_pay_platega") | (F.data == "topup_pay_urlpay"))
    async def topup_pay_heleket_like(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer("Создаю счёт...")
        data = await state.get_data()
        user_id = callback.from_user.id
        amount = float(data.get('topup_amount', 0))
        if amount <= 0:
            await safe_edit_or_send(callback.message, "❌ Некорректная сумма пополнения. Повторите ввод.")
            await state.clear()
            return
        # Сформируем state_data минимально необходимым
        state_data = {
            "action": "top_up",
            "customer_email": None,
            "plan_id": None,
            "host_name": None,
            "key_id": None,
        }
        try:
            if callback.data == "topup_pay_cryptobot":
                pay_url = await _create_cryptobot_invoice(
                    user_id=user_id,
                    price_rub=float(amount),
                    months=0,
                    host_name="",
                    state_data=state_data,
                )
            elif callback.data == "topup_pay_platega":
                pay_url = await _create_platega_payment_request(
                    user_id=user_id,
                    price=float(amount),
                    months=0,
                    host_name="",
                    state_data=state_data,
                )
            elif callback.data == "topup_pay_urlpay":
                pay_url = await _create_urlpay_payment_request(
                    user_id=user_id,
                    price=float(amount),
                    months=0,
                    host_name="",
                    state_data=state_data,
                )
            else:
                pay_url = await _create_heleket_payment_request(
                    user_id=user_id,
                    price=float(amount),
                    months=0,
                    host_name="",
                    state_data=state_data,
                )
            if pay_url:
                await safe_edit_or_send(callback.message, 
                    "Нажмите на кнопку ниже для оплаты:",
                    reply_markup=keyboards.create_payment_keyboard(pay_url)
                )
                await state.clear()
            else:
                await safe_edit_or_send(callback.message, "❌ Не удалось создать счёт. Попробуйте другой способ оплаты.")
                await state.clear()
        except Exception as e:
            logger.error(f"Не удалось создать счет для пополнения: {e}", exc_info=True)
            await safe_edit_or_send(callback.message, "❌ Не удалось создать счёт. Попробуйте другой способ оплаты.")
            await state.clear()

    @user_router.callback_query(TopUpProcess.waiting_for_topup_method, F.data == "topup_pay_tonconnect")
    async def topup_pay_tonconnect(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer("Готовлю TON Connect...")
        data = await state.get_data()
        user_id = callback.from_user.id
        amount_rub = Decimal(str(data.get('topup_amount', 0)))
        if amount_rub <= 0:
            await safe_edit_or_send(callback.message, "❌ Некорректная сумма пополнения. Повторите ввод.")
            await state.clear()
            return

        wallet_address = get_setting("ton_wallet_address")
        if not wallet_address:
            await safe_edit_or_send(callback.message, "❌ Оплата через TON временно недоступна.")
            await state.clear()
            return

        usdt_rub_rate = await get_usdt_rub_rate()
        ton_usdt_rate = await get_ton_usdt_rate()
        if not usdt_rub_rate or not ton_usdt_rate:
            await safe_edit_or_send(callback.message, "❌ Не удалось получить курс TON. Попробуйте позже.")
            await state.clear()
            return

        price_ton = (amount_rub / usdt_rub_rate / ton_usdt_rate).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        amount_nanoton = int(price_ton * 1_000_000_000)

        payment_id = str(uuid.uuid4())
        metadata = {
            "user_id": user_id,
            "price": float(amount_rub),
            "action": "top_up",
            "payment_method": "TON Connect"
        }
        create_pending_transaction(payment_id, user_id, float(amount_rub), metadata)

        transaction_payload = {
            'messages': [{'address': wallet_address, 'amount': str(amount_nanoton), 'payload': payment_id}],
            'valid_until': int(datetime.now().timestamp()) + 600
        }

        try:
            connect_url = await _start_ton_connect_process(user_id, transaction_payload)
            qr_img = qrcode.make(connect_url)
            bio = BytesIO(); qr_img.save(bio, "PNG"); qr_file = BufferedInputFile(bio.getvalue(), "ton_qr.png")
            try:
                await callback.message.delete()
            except Exception:
                pass
            await callback.message.answer_photo(
                photo=qr_file,
                caption=(
                    f"💎 Оплата через TON Connect\n\n"
                    f"Сумма к оплате: `{price_ton}` TON\n\n"
                    f"Нажмите кнопку ниже, чтобы открыть кошелёк и подтвердить перевод."
                ),
                reply_markup=keyboards.create_ton_connect_keyboard(connect_url)
            )
            await state.clear()
        except Exception as e:
            logger.error(f"Не удалось запустить TON Connect для пополнения: {e}", exc_info=True)
            await safe_edit_or_send(callback.message, "❌ Не удалось подготовить оплату TON Connect.")
            await state.clear()

    @user_router.callback_query(F.data == "show_referral_program")
    @registration_required
    async def referral_program_handler(callback: types.CallbackQuery):
        await callback.answer()
        user_id = callback.from_user.id
        user_data = get_user(user_id)
        bot_username = (await callback.bot.get_me()).username
        
        referral_link = f"https://t.me/{bot_username}?start=ref_{user_id}"
        referral_count = get_referral_count(user_id)
        try:
            total_ref_earned = float(get_referral_balance_all(user_id))
        except Exception:
            total_ref_earned = 0.0
        text = (
            "🤝 <b>Реферальная программа</b>\n\n"
            "🔰 <b>Вашему другу:</b> скидка 10% на первый заказ\n"
            "🔰 <b>Вам:</b> 20% с каждой покупки друга\n\n"
            f"<b>Ваша реферальная ссылка:</b>\n<code>{referral_link}</code>\n\n"
            f"<b>Приглашено пользователей:</b> {referral_count}\n"
            f"<b>Заработано по рефералке:</b> {total_ref_earned:.2f} RUB"
        )

        builder = InlineKeyboardBuilder()
        builder.button(text="⬅️ Назад", callback_data="back_to_main_menu")
        await safe_edit_or_send(
            callback.message, text, reply_markup=builder.as_markup()
        )


    @user_router.callback_query(F.data == "show_about")
    @registration_required
    async def about_handler(callback: types.CallbackQuery):
        await callback.answer()
        
        about_text = get_setting("about_text")
        terms_url = get_setting("terms_url")
        privacy_url = get_setting("privacy_url")
        channel_url = get_setting("channel_url")

        final_text = about_text if about_text else "Информация о проекте не добавлена."

        keyboard = keyboards.create_about_keyboard(channel_url, terms_url, privacy_url)

        await safe_edit_or_send(
            callback.message,
            final_text,
            reply_markup=keyboard
        )

    @user_router.callback_query(F.data == "show_help")
    @registration_required
    async def about_handler(callback: types.CallbackQuery):
        await callback.answer()
        support_bot_username = get_setting("support_bot_username")
        support_text = get_setting("support_text") or "Раздел поддержки. Нажмите кнопку ниже, чтобы открыть чат с поддержкой."
        if support_bot_username:
            await safe_edit_or_send(callback.message, 
                support_text,
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
        else:
            support_user = get_setting("support_user")
            if support_user:
                await safe_edit_or_send(callback.message, 
                    "Для связи с поддержкой используйте кнопку ниже.",
                    reply_markup=keyboards.create_support_keyboard(support_user)
                )
            else:
                await safe_edit_or_send(callback.message, "Контакты поддержки не настроены.", reply_markup=keyboards.create_back_to_menu_keyboard())

    @user_router.callback_query(F.data == "support_menu")
    @registration_required
    async def support_menu_handler(callback: types.CallbackQuery):
        await callback.answer()
        support_bot_username = get_setting("support_bot_username")
        support_text = get_setting("support_text") or "Раздел поддержки. Нажмите кнопку ниже, чтобы открыть чат с поддержкой."
        if support_bot_username:
            await safe_edit_or_send(callback.message, 
                support_text,
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
        else:
            support_user = get_setting("support_user")
            if support_user:
                await safe_edit_or_send(callback.message, 
                    "Для связи с поддержкой используйте кнопку ниже.",
                    reply_markup=keyboards.create_support_keyboard(support_user)
                )
            else:
                await safe_edit_or_send(callback.message, "Контакты поддержки не настроены.", reply_markup=keyboards.create_back_to_menu_keyboard())

    @user_router.callback_query(F.data == "support_external")
    @registration_required
    async def support_external_handler(callback: types.CallbackQuery):
        await callback.answer()
        support_bot_username = get_setting("support_bot_username")
        if support_bot_username:
            await safe_edit_or_send(callback.message, 
                get_setting("support_text") or "Раздел поддержки.",
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
            return
        support_user = get_setting("support_user")
        if not support_user:
            await safe_edit_or_send(callback.message, "Внешний контакт поддержки не настроен.", reply_markup=keyboards.create_back_to_menu_keyboard())
            return
        await safe_edit_or_send(callback.message, 
            "Для связи с поддержкой используйте кнопку ниже.",
            reply_markup=keyboards.create_support_keyboard(support_user)
        )

    @user_router.callback_query(F.data == "support_new_ticket")
    @registration_required
    async def support_new_ticket_handler(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer()
        support_bot_username = get_setting("support_bot_username")
        if support_bot_username:
            await safe_edit_or_send(callback.message, 
                "Раздел поддержки вынесен в отдельного бота.",
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
        else:
            await safe_edit_or_send(callback.message, "Контакты поддержки не настроены.", reply_markup=keyboards.create_back_to_menu_keyboard())

    @user_router.message(SupportDialog.waiting_for_subject)
    @registration_required
    async def support_subject_received(message: types.Message, state: FSMContext):
        await state.clear()
        support_bot_username = get_setting("support_bot_username")
        if support_bot_username:
            await message.answer(
                "Создание тикетов доступно в отдельном боте поддержки.",
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
        else:
            await message.answer("Контакты поддержки не настроены.")

    @user_router.message(SupportDialog.waiting_for_message)
    @registration_required
    async def support_message_received(message: types.Message, state: FSMContext, bot: Bot):
        await state.clear()
        support_bot_username = get_setting("support_bot_username")
        if support_bot_username:
            await message.answer(
                "Создание тикетов доступно в отдельном боте поддержки.",
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
        else:
            await message.answer("Контакты поддержки не настроены.")

    @user_router.callback_query(F.data == "support_my_tickets")
    @registration_required
    async def support_my_tickets_handler(callback: types.CallbackQuery):
        await callback.answer()
        support_bot_username = get_setting("support_bot_username")
        if support_bot_username:
            await safe_edit_or_send(callback.message, 
                "Список обращений доступен в отдельном боте поддержки.",
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
        else:
            await safe_edit_or_send(callback.message, "Контакты поддержки не настроены.", reply_markup=keyboards.create_back_to_menu_keyboard())

    @user_router.callback_query(F.data.startswith("support_view_"))
    @registration_required
    async def support_view_ticket_handler(callback: types.CallbackQuery):
        await callback.answer()
        support_bot_username = get_setting("support_bot_username")
        if support_bot_username:
            await safe_edit_or_send(callback.message, 
                "Просмотр тикетов доступен в отдельном боте поддержки.",
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
        else:
            await safe_edit_or_send(callback.message, "Контакты поддержки не настроены.", reply_markup=keyboards.create_back_to_menu_keyboard())

    @user_router.callback_query(F.data.startswith("support_reply_"))
    @registration_required
    async def support_reply_prompt_handler(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer()
        await state.clear()
        support_bot_username = get_setting("support_bot_username")
        if support_bot_username:
            await safe_edit_or_send(callback.message, 
                "Отправка ответов доступна в отдельном боте поддержки.",
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
        else:
            await safe_edit_or_send(callback.message, "Контакты поддержки не настроены.", reply_markup=keyboards.create_back_to_menu_keyboard())

    @user_router.message(SupportDialog.waiting_for_reply)
    @registration_required
    async def support_reply_received(message: types.Message, state: FSMContext, bot: Bot):
        await state.clear()
        support_bot_username = get_setting("support_bot_username")
        if support_bot_username:
            await message.answer(
                "Отправка ответов доступна в отдельном боте поддержки.",
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
        else:
            await message.answer("Контакты поддержки не настроены.")

    @user_router.message(F.is_topic_message == True)
    async def forum_thread_message_handler(message: types.Message, bot: Bot):
        try:
            support_bot_username = get_setting("support_bot_username")
            me = await bot.get_me()
            if support_bot_username and (me.username or "").lower() != support_bot_username.lower():
                return
            if not message.message_thread_id:
                return
            forum_chat_id = message.chat.id
            thread_id = message.message_thread_id
            ticket = get_ticket_by_thread(str(forum_chat_id), int(thread_id))
            if not ticket:
                return
            user_id = int(ticket.get('user_id'))
            if message.from_user and message.from_user.id == me.id:
                return
            # Проверка многоадминная
            is_admin_by_setting = is_admin(message.from_user.id)
            is_admin_in_chat = False
            try:
                member = await bot.get_chat_member(chat_id=forum_chat_id, user_id=message.from_user.id)
                is_admin_in_chat = member.status in [ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR]
            except Exception:
                pass
            if not (is_admin_by_setting or is_admin_in_chat):
                return
            content = (message.text or message.caption or "").strip()
            if content:
                add_support_message(ticket_id=int(ticket['ticket_id']), sender='admin', content=content)
            header = await bot.send_message(
                chat_id=user_id,
                text=f"💬 Ответ поддержки по тикету #{ticket['ticket_id']}"
            )
            try:
                await bot.copy_message(
                    chat_id=user_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    reply_to_message_id=header.message_id
                )
            except Exception:
                if content:
                    await bot.send_message(chat_id=user_id, text=content)
        except Exception as e:
            logger.warning(f"Не удалось переслать сообщение из форумной темы: {e}")

    @user_router.callback_query(F.data.startswith("support_close_"))
    @registration_required
    async def support_close_ticket_handler(callback: types.CallbackQuery):
        await callback.answer()
        support_bot_username = get_setting("support_bot_username")
        if support_bot_username:
            await safe_edit_or_send(callback.message, 
                "Управление тикетами доступно в отдельном боте поддержки.",
                reply_markup=keyboards.create_support_bot_link_keyboard(support_bot_username)
            )
            return
        await safe_edit_or_send(callback.message, "Контакты поддержки не настроены.", reply_markup=keyboards.create_back_to_menu_keyboard())

    @user_router.callback_query(F.data == "manage_keys")
    @registration_required
    async def manage_keys_handler(callback: types.CallbackQuery):
        await callback.answer()
        user_id = callback.from_user.id
        user_keys = get_user_keys(user_id)
        await safe_edit_or_send(
            callback.message,
            "Ваши ключи:" if user_keys else "У вас пока нет ключей.",
            reply_markup=keyboards.create_keys_management_keyboard(user_keys)
        )

    @user_router.callback_query(F.data == "get_trial")
    @registration_required
    async def trial_period_handler(callback: types.CallbackQuery, state: FSMContext):
        user_id = callback.from_user.id
        user_db_data = get_user(user_id)
        if user_db_data and user_db_data.get('trial_used'):
            await callback.answer("Вы уже использовали бесплатный пробный период.", show_alert=True)
            return

        hosts = get_all_hosts()
        if not hosts:
            await safe_edit_or_send(callback.message, "❌ В данный момент нет доступных серверов для создания пробного ключа.")
            return
            
        if len(hosts) == 1:
            await callback.answer()
            await process_trial_key_creation(callback.message, hosts[0]['host_name'])
        else:
            await callback.answer()
            await safe_edit_or_send(callback.message, 
                "Выберите сервер, на котором хотите получить пробный ключ:",
                reply_markup=keyboards.create_host_selection_keyboard(hosts, action="trial")
            )

    @user_router.callback_query(F.data.startswith("select_host:"))
    @registration_required
    async def select_host_callback_handler(callback: types.CallbackQuery):
        parsed = keyboards.parse_host_callback_data(callback.data)
        if not parsed:
            await callback.answer("Некорректные данные выбора сервера.", show_alert=True)
            return

        action, extra, token = parsed
        hosts = get_all_hosts()
        host_entry = keyboards.find_host_by_callback_token(hosts, token)
        if not host_entry:
            await callback.answer("Сервер не найден.", show_alert=True)
            return

        host_name = host_entry.get('host_name')

        if action == "trial":
            await callback.answer()
            await process_trial_key_creation(callback.message, host_name)
            return

        if action == "new":
            await callback.answer()
            plans = get_plans_for_host(host_name)
            if not plans:
                await safe_edit_or_send(callback.message, f"❌ Для сервера \"{host_name}\" не настроены тарифы.")
                return
            await safe_edit_or_send(callback.message, 
                CHOOSE_PLAN_MESSAGE or "Выберите тариф:",
                reply_markup=keyboards.create_plans_keyboard(plans, action="new", host_name=host_name)
            )
            return

        if action == "switch":
            try:
                key_id = int(extra)
            except Exception:
                await callback.answer("Некорректные данные выбора сервера.", show_alert=True)
                return
            await handle_switch_host(callback, key_id, host_name)
            return

        await callback.answer("Неизвестное действие.", show_alert=True)

    async def process_trial_key_creation(message: types.Message, host_name: str):
        user_id = message.chat.id
        await safe_edit_or_send(message, f"Отлично! Создаю для вас бесплатный ключ на {get_setting('trial_duration_days')} дня на сервере \"{host_name}\"...")

        try:
            # email: trial_{username}@bot.local с авто-суффиксом при коллизиях
            user_data = get_user(user_id) or {}
            raw_username = (user_data.get('username') or f'user{user_id}').lower()
            username_slug = re.sub(r"[^a-z0-9._-]", "_", raw_username).strip("_")[:16] or f"user{user_id}"
            base_local = f"trial_{username_slug}"
            candidate_local = base_local
            attempt = 1
            while True:
                candidate_email = f"{candidate_local}@bot.local"
                if not get_key_by_email(candidate_email):
                    break
                attempt += 1
                candidate_local = f"{base_local}-{attempt}"
                if attempt > 100:
                    candidate_local = f"{base_local}-{int(datetime.now().timestamp())}"
                    candidate_email = f"{candidate_local}@bot.local"
                    break

            from datetime import timedelta
            trial_days = int(get_setting("trial_duration_days"))
            new_expiry = datetime.now() + timedelta(days=trial_days)
            expiry_timestamp_ms = int(new_expiry.timestamp() * 1000)

            result = await xui_api.create_or_update_key_on_host(
                host_name=host_name,
                email=candidate_email,
                expiry_timestamp_ms=expiry_timestamp_ms
            )
            if not result:
                await safe_edit_or_send(message, "❌ Не удалось создать пробный ключ. Ошибка на сервере.")
                return

            set_trial_used(user_id)
            
            new_key_id = add_new_key(
                user_id=user_id,
                host_name=host_name,
                xui_client_uuid=result['client_uuid'],
                key_email=result['email'],
                expiry_timestamp_ms=result['expiry_timestamp_ms']
            )
            
            new_expiry_date = datetime.fromtimestamp(result['expiry_timestamp_ms'] / 1000)
            final_text = get_purchase_success_text("готов", get_next_key_number(user_id) -1, new_expiry_date, result['connection_string'])
            # Вместо удаления сообщения (что может быть запрещено Telegram), сначала пытаемся отредактировать его
            try:
                await safe_edit_or_send(message, text=final_text, reply_markup=await keyboards.create_key_info_keyboard(new_key_id), disable_web_page_preview=True)
            except TelegramBadRequest:
                # Фолбэк: если редактирование невозможно (например, старое сообщение), попробуем удалить и отправить новое
                try:
                    await message.delete()
                except Exception:
                    pass
                await message.answer(text=final_text, reply_markup=await keyboards.create_key_info_keyboard(new_key_id))

        except Exception as e:
            logger.error(f"Ошибка создания пробного ключа для пользователя {user_id} на хосте {host_name}: {e}", exc_info=True)
            await safe_edit_or_send(message, "❌ Произошла ошибка при создании пробного ключа.")

    @user_router.callback_query(F.data.startswith("show_key_"))
    @registration_required  # <-- Добавьте этот декоратор
    async def show_key_handler(callback: types.CallbackQuery):
        key_id_to_show = int(callback.data.split("_")[2])
        await callback.answer()

        user_id = callback.from_user.id
        key_data = get_key_by_id(key_id_to_show)

        if not key_data or key_data['user_id'] != user_id:
            await safe_edit_or_send(callback.message, "❌ Ошибка: ключ не найден.")
            return

        try:
            # Получаем детали ключа из панели
            details = await xui_api.get_key_details_from_host(key_data)
            
            if not details or not details.get('connection_string'):
                await safe_edit_or_send(callback.message, "❌ Не удалось получить данные ключа. Попробуйте позже.")
                return

            # Получаем все ключи пользователя для определения номера ключа
            all_user_keys = get_user_keys(user_id)
            key_number = next((i + 1 for i, k in enumerate(all_user_keys) if k['key_id'] == key_id_to_show), 0)
            
            # Получаем даты из базы данных
            expiry_date = datetime.fromisoformat(key_data['expiry_date'])
            created_date = datetime.fromisoformat(key_data['created_date'])
            connection_string = details['connection_string']
            
            # Используем функцию get_key_info_text из config.py
            message_text = get_key_info_text(
                key_number=key_number,
                expiry_date=expiry_date,
                created_date=created_date,
                connection_string=connection_string
            )
            
            # Показываем информацию о ключе с кнопками управления
            await safe_edit_or_send(
                callback.message,
                text=message_text,
                reply_markup=await keyboards.create_key_info_keyboard(key_id_to_show),
                disable_web_page_preview=True  # Чтобы ссылка не разворачивалась
            )
            
        except Exception as e:
            logger.error(f"Ошибка показа ключа {key_id_to_show}: {e}", exc_info=True)
            await safe_edit_or_send(callback.message, "❌ Произошла ошибка при получении данных ключа.")

    @user_router.callback_query(F.data.startswith("switch_server_"))
    @registration_required
    async def switch_server_start(callback: types.CallbackQuery):
        await callback.answer()
        try:
            key_id = int(callback.data[len("switch_server_"):])
        except ValueError:
            await callback.answer("Некорректный идентификатор ключа.", show_alert=True)
            return

        key_data = get_key_by_id(key_id)
        if not key_data or key_data.get('user_id') != callback.from_user.id:
            await callback.answer("Ключ не найден.", show_alert=True)
            return

        hosts = get_all_hosts()
        if not hosts:
            await callback.answer("Нет доступных серверов.", show_alert=True)
            return

        current_host = key_data.get('host_name')
        hosts = [h for h in hosts if h.get('host_name') != current_host]
        if not hosts:
            await callback.answer("Другие серверы отсутствуют.", show_alert=True)
            return

        await safe_edit_or_send(callback.message, 
            "Выберите новый сервер (локацию) для этого ключа:",
            reply_markup=keyboards.create_host_selection_keyboard(hosts, action=f"switch_{key_id}")
        )

    async def _switch_key_to_host(callback: types.CallbackQuery, key_id: int, new_host_name: str):
        key_data = get_key_by_id(key_id)

        if not key_data or key_data.get('user_id') != callback.from_user.id:
            await callback.answer("Ключ не найден.", show_alert=True)
            return

        old_host = key_data.get('host_name')
        if not old_host:
            await callback.answer("Для ключа не указан текущий сервер.", show_alert=True)
            return

        if new_host_name == old_host:
            await callback.answer("Это уже текущий сервер.", show_alert=True)
            return

        try:
            expiry_dt = datetime.fromisoformat(key_data['expiry_date'])
            expiry_timestamp_ms_exact = int(expiry_dt.timestamp() * 1000)
        except Exception:
            now_dt = datetime.now()
            expiry_timestamp_ms_exact = int((now_dt + timedelta(days=1)).timestamp() * 1000)

        email = key_data.get('key_email')
        if not email:
            await callback.answer("Не удалось определить email ключа. Обратитесь в поддержку.", show_alert=True)
            return

        await callback.answer()
        await safe_edit_or_send(callback.message, 
            f"⏳ Переношу ключ на сервер \"{new_host_name}\"..."
        )

        try:
            result = await xui_api.create_or_update_key_on_host(
                new_host_name,
                email,
                expiry_timestamp_ms=expiry_timestamp_ms_exact
            )
            if not result:
                await safe_edit_or_send(callback.message, 
                    f"❌ Не удалось перенести ключ на сервер \"{new_host_name}\". Попробуйте позже."
                )
                return

            try:
                await xui_api.delete_client_on_host(old_host, email)
            except Exception:
                pass

            update_key_host_and_info(
                key_id=key_id,
                new_host_name=new_host_name,
                new_xui_uuid=result['client_uuid'],
                new_expiry_ms=result['expiry_timestamp_ms']
            )

            try:
                updated_key = get_key_by_id(key_id)
                details = await xui_api.get_key_details_from_host(updated_key)
                if details and details.get('connection_string'):
                    connection_string = details['connection_string']
                    expiry_date = datetime.fromisoformat(updated_key['expiry_date'])
                    created_date = datetime.fromisoformat(updated_key['created_date'])
                    all_user_keys = get_user_keys(callback.from_user.id)
                    key_number = next((i + 1 for i, k in enumerate(all_user_keys) if k['key_id'] == key_id), 0)
                    final_text = get_key_info_text(key_number, expiry_date, created_date, connection_string)
                    await safe_edit_or_send(callback.message,
                        text=final_text,
                        reply_markup=await keyboards.create_key_info_keyboard(key_id)
                    )
                else:
                    await safe_edit_or_send(callback.message, 
                        f"✅ Готово! Ключ перенесён на сервер \"{new_host_name}\".\n"
                        "Обновите подписку/конфиг в клиенте, если требуется.",
                        reply_markup=keyboards.create_back_to_menu_keyboard()
                    )
            except Exception:
                await safe_edit_or_send(callback.message, 
                    f"✅ Готово! Ключ перенесён на сервер \"{new_host_name}\".\n"
                    "Обновите подписку/конфиг в клиенте, если требуется.",
                    reply_markup=keyboards.create_back_to_menu_keyboard()
                )
        except Exception as e:
            logger.error(f"Ошибка переключения ключа {key_id} на хост {new_host_name}: {e}", exc_info=True)
            await safe_edit_or_send(callback.message, 
                "❌ Произошла ошибка при переносе ключа. Попробуйте позже."
            )

    @user_router.callback_query(F.data.startswith("select_host_switch_"))
    @registration_required
    async def select_host_for_switch(callback: types.CallbackQuery):
        payload = callback.data[len("select_host_switch_"):]
        parts = payload.split("_", 1)
        if len(parts) != 2:
            await callback.answer("Некорректные данные выбора сервера.", show_alert=True)
            return
        try:
            key_id = int(parts[0])
        except ValueError:
            await callback.answer("Некорректный идентификатор ключа.", show_alert=True)
            return
        new_host_name = parts[1]
        await _switch_key_to_host(callback, key_id, new_host_name)

    async def handle_switch_host(callback: types.CallbackQuery, key_id: int, new_host_name: str):
        await _switch_key_to_host(callback, key_id, new_host_name)

    @user_router.callback_query(F.data.startswith("show_qr_"))
    @registration_required
    async def show_qr_handler(callback: types.CallbackQuery):
        await callback.answer("Генерирую QR-код...")
        key_id = int(callback.data.split("_")[2])
        key_data = get_key_by_id(key_id)
        if not key_data or key_data['user_id'] != callback.from_user.id:
            await callback.answer("Ключ не найден", show_alert=True)
            return

        try:
            # Получаем данные хоста
            host_name = key_data.get('host_name')
            host_db_data = get_host(host_name)
            if not host_db_data:
                await callback.answer("Хост не найден", show_alert=True)
                return

            # Получаем subId клиента через API
            import requests, json
            api_token = host_db_data.get('api_token')
            base_url = host_db_data['host_url'].rstrip('/')
            headers = {"Authorization": f"Bearer {api_token}"}

            client_sub_token = None
            email = key_data.get('key_email')
            get_url = f"{base_url}/panel/api/clients/get/{email}"
            resp = requests.get(get_url, headers=headers, verify=False, timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                if data.get('success') and data.get('obj'):
                    client = data['obj'].get('client')
                    if client:
                        client_sub_token = client.get('subId')

            # Формируем ссылку: subscription_url + /{subId}
            sub_url = (host_db_data.get('subscription_url') or '').strip()
            if sub_url and client_sub_token:
                qr_link = f"{sub_url.rstrip('/')}/{client_sub_token}"
            else:
                # Fallback: ищем по всем inbound'ам
                resp = requests.get(f"{base_url}/panel/api/inbounds/list", headers=headers, verify=False, timeout=10)
                if resp.status_code == 200:
                    for inbound in resp.json().get('obj', []):
                        settings = inbound.get('settings', '{}')
                        if isinstance(settings, str):
                            settings = json.loads(settings)
                        for client in settings.get('clients', []):
                            if client.get('email') == email:
                                client_sub_token = client.get('subId')
                                break
                        if client_sub_token:
                            break
                qr_link = f"{sub_url.rstrip('/')}/{client_sub_token}" if (sub_url and client_sub_token) else (sub_url or '')

            if not qr_link:
                await callback.answer("Не удалось сформировать ссылку для QR", show_alert=True)
                return

            qr_img = qrcode.make(qr_link)
            bio = BytesIO()
            qr_img.save(bio, "PNG")
            bio.seek(0)
            qr_code_file = BufferedInputFile(bio.read(), filename="vpn_qr.png")

            await callback.message.answer_photo(photo=qr_code_file)

        except Exception as e:
            logger.error(f"Ошибка показа QR-кода для ключа {key_id}: {e}", exc_info=True)
            await callback.answer("Ошибка при генерации QR-кода", show_alert=True)

    @user_router.callback_query(F.data.startswith("happ_link_"))
    @registration_required
    async def happ_link_handler(callback: types.CallbackQuery):
        """Handler for Happ app button - shows encrypted link if enabled, otherwise plain."""
        await callback.answer()
        try:
            key_id = int(callback.data.split("_")[2])
            user_id = callback.from_user.id
            
            # Получаем данные ключа
            key_data = get_key_by_id(key_id)
            if not key_data or key_data['user_id'] != user_id:
                await callback.answer("❌ Ключ не найден.", show_alert=True)
                return
                
            # Получаем детали ключа
            details = await xui_api.get_key_details_from_host(key_data)
            if not details or not details.get('connection_string'):
                await callback.answer("❌ Не удалось получить данные ключа.", show_alert=True)
                return
                
            # Формируем сообщение с помощью get_key_info_text
            all_user_keys = get_user_keys(user_id)
            key_number = next((i + 1 for i, k in enumerate(all_user_keys) if k['key_id'] == key_id), 0)
            expiry_date = datetime.fromisoformat(key_data['expiry_date'])
            created_date = datetime.fromisoformat(key_data['created_date'])
            connection_string = details['connection_string']
            
            message_text = get_key_info_text(
                key_number=key_number,
                expiry_date=expiry_date,
                created_date=created_date,
                connection_string=connection_string
            )
            
            await safe_edit_or_send(
                callback.message,
                text=message_text,
                reply_markup=await keyboards.create_key_info_keyboard(key_id),
                disable_web_page_preview=True
            )

        except Exception as e:
            logger.error(f"Ошибка получения ссылки Happ для ключа: {e}", exc_info=True)
            await callback.answer("❌ Произошла ошибка.", show_alert=True)

    @user_router.callback_query(F.data.startswith("v2raytun_link_"))
    @registration_required
    async def v2raytun_link_handler(callback: types.CallbackQuery):
        """Handler for v2RayTun app button - always shows plain link."""
        await callback.answer()
        try:
            key_id = int(callback.data.split("_")[2])

            import os
            banner_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "images", "banner.png")

            await safe_edit_or_send(
                callback.message,
                text="Выбери приложение ниже и активируй подписку",
                reply_markup=await keyboards.create_key_info_keyboard(key_id),
                photo_path=banner_path
            )

        except Exception as e:
            logger.error(f"Ошибка получения ссылки v2RayTun для ключа: {e}", exc_info=True)
            await callback.answer("❌ Произошла ошибка.", show_alert=True)

    @user_router.callback_query(F.data.startswith("streisand_link_"))
    @registration_required
    async def streisand_link_handler(callback: types.CallbackQuery):
        """Handler for Streisand app button - always shows plain link."""
        await callback.answer()
        try:
            key_id = int(callback.data.split("_")[2])

            import os
            banner_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "images", "banner.png")

            await safe_edit_or_send(
                callback.message,
                text="Выбери приложение ниже и активируй подписку",
                reply_markup=await keyboards.create_key_info_keyboard(key_id),
                photo_path=banner_path
            )

        except Exception as e:
            logger.error(f"Ошибка получения ссылки Streisand для ключа: {e}", exc_info=True)
            await callback.answer("❌ Произошла ошибка.", show_alert=True)

    @user_router.callback_query(F.data.startswith("show_app_install_links_"))
    @registration_required
    async def show_app_install_links_handler(callback: types.CallbackQuery):
        """Handler for showing app installation links."""
        await callback.answer()
        try:
            key_id = int(callback.data.split("_")[4])

            text = (
                "<b>📲 Где установить приложения?</b>\n\n"
                #"<b>Приложения:</b>\n"
                #"• Happ │ Hiddify - Самое простое\n"
                #"• Happ - Рекомендую\n\n"
                "<i>Нажмите на кнопку ниже, чтобы перейти к установке нужного приложения</i>"
            )

            await safe_edit_or_send(
                callback.message,
                text,
                reply_markup=keyboards.create_app_install_links_keyboard(key_id)
            )

        except Exception as e:
            logger.error(f"Ошибка показа ссылок на приложения: {e}", exc_info=True)
            await callback.answer("❌ Произошла ошибка.", show_alert=True)

    @user_router.callback_query(F.data.startswith("howto_vless_"))
    @registration_required
    async def show_instruction_handler(callback: types.CallbackQuery):
        await callback.answer()
        key_id = int(callback.data.split("_")[2])
        try:
            await safe_edit_or_send(callback.message, 
                "Выберите вашу платформу для инструкции по подключению VLESS:",
                reply_markup=keyboards.create_howto_vless_keyboard_key(key_id),
                disable_web_page_preview=True
            )
        except TelegramBadRequest:
            pass
    
    @user_router.callback_query(F.data.startswith("howto_vless"))
    @registration_required
    async def show_instruction_handler(callback: types.CallbackQuery):
        await callback.answer()

        try:
            await safe_edit_or_send(callback.message, 
                "Выберите вашу платформу для инструкции по подключению VLESS:",
                reply_markup=keyboards.create_howto_vless_keyboard(),
                disable_web_page_preview=True
            )
        except TelegramBadRequest:
            pass

    @user_router.callback_query(F.data == "user_speedtest")
    @registration_required
    async def user_speedtest_handler(callback: types.CallbackQuery):
        await callback.answer()
        
        try:
            # Получаем список хостов
            hosts = get_all_hosts() or []
            if not hosts:
                await safe_edit_or_send(callback.message, 
                    "⚠️ Хосты не найдены в настройках. Обратитесь к администратору.",
                    reply_markup=keyboards.create_back_to_main_menu_keyboard()
                )
                return
            
            # Показываем последние результаты тестов скорости для всех хостов
            text = "⚡️ <b>Последние результаты Speedtest</b>\n\n"
            
            from shop_bot.data_manager.database import get_latest_speedtest, get_speedtest_profiles
            
            for host in hosts:
                host_name = host.get('host_name', 'Неизвестный хост')
                
                # Получаем профили для хоста
                profiles = get_speedtest_profiles(host_name)
                
                if profiles:
                    # Если есть профили, выводим результаты для каждого
                    for p in profiles:
                        p_name = p.get('profile_name') or f"profile-{p.get('id')}"
                        latest_test = get_latest_speedtest(p_name)
                        
                        if latest_test:
                            ping = latest_test.get('ping_ms')
                            download = latest_test.get('download_mbps')
                            upload = latest_test.get('upload_mbps')
                            created_at = latest_test.get('created_at', '—')
                            
                            # Пропускаем пустые результаты
                            if ping is None and download is None and upload is None:
                                continue
                            
                            try:
                                from datetime import datetime
                                if created_at and created_at != '—':
                                    dt = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
                                    time_str = dt.strftime('%d.%m %H:%M')
                                else:
                                    time_str = '—'
                            except:
                                time_str = created_at
                            
                            ping_str = f"{ping:.2f}" if ping is not None else "—"
                            download_str = f"{download:.0f}" if download is not None else "—"
                            upload_str = f"{upload:.0f}" if upload is not None else "—"
                            
                            text += f"• 🌏 {p_name}\n• ✅ {ping_str} ms · ↓ {download_str} Mbps · ↑ {upload_str} Mbps · 🕒 {time_str}\n\n"
                else:
                    # Если профилей нет, показываем результат для самого хоста
                    latest_test = get_latest_speedtest(host_name)
                    
                    if latest_test:
                        ping = latest_test.get('ping_ms')
                        download = latest_test.get('download_mbps')
                        upload = latest_test.get('upload_mbps')
                        created_at = latest_test.get('created_at', '—')
                        
                        if ping is None and download is None and upload is None:
                            continue
                        
                        try:
                            from datetime import datetime
                            if created_at and created_at != '—':
                                dt = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
                                time_str = dt.strftime('%d.%m %H:%M')
                            else:
                                time_str = '—'
                        except:
                            time_str = created_at
                        
                        ping_str = f"{ping:.2f}" if ping is not None else "—"
                        download_str = f"{download:.0f}" if download is not None else "—"
                        upload_str = f"{upload:.0f}" if upload is not None else "—"
                        
                        text += f"• 🌏 {host_name}\n• ✅ {ping_str} ms · ↓ {download_str} Mbps · ↑ {upload_str} Mbps · 🕒 {time_str}\n\n"
            
            if text.strip() == "⚡️ <b>Последние результаты Speedtest</b>":
                await safe_edit_or_send(callback.message,
                    "⚡️ <b>Последние результаты Speedtest</b>\n\nПока нет результатов тестов.",
                    reply_markup=keyboards.create_back_to_main_menu_keyboard(),
                    disable_web_page_preview=True
                )
                return
            
            await safe_edit_or_send(callback.message, 
                text,
                reply_markup=keyboards.create_back_to_main_menu_keyboard(),
                disable_web_page_preview=True
            )
        except TelegramBadRequest:
            pass


    # Обработчики для инструкций удалены, так как теперь используются прямые ссылки на Telegraph
    @user_router.callback_query(F.data == "buy_new_key")
    @registration_required
    async def buy_new_key_handler(callback: types.CallbackQuery):
        await callback.answer()
        hosts = get_all_hosts()
        if not hosts:
            await safe_edit_or_send(callback.message, "❌ В данный момент нет доступных серверов для покупки.")
            return

        await safe_edit_or_send(
            callback.message,
            "Выберите сервер, на котором хотите приобрести ключ:",
            reply_markup=keyboards.create_host_selection_keyboard(hosts, action="new")
        )

    @user_router.callback_query(F.data.startswith("extend_key_"))
    @registration_required
    async def extend_key_handler(callback: types.CallbackQuery):
        await callback.answer()

        try:
            key_id = int(callback.data.split("_")[2])
        except (IndexError, ValueError):
            await safe_edit_or_send(callback.message, "❌ Произошла ошибка. Неверный формат ключа.")
            return

        key_data = get_key_by_id(key_id)

        if not key_data or key_data['user_id'] != callback.from_user.id:
            await safe_edit_or_send(callback.message, "❌ Ошибка: Ключ не найден или не принадлежит вам.")
            return
        
        host_name = key_data.get('host_name')
        if not host_name:
            await safe_edit_or_send(callback.message, "❌ Ошибка: У этого ключа не указан сервер. Обратитесь в поддержку.")
            return

        plans = get_plans_for_host(host_name)

        if not plans:
            await safe_edit_or_send(callback.message, 
                f"❌ Извините, для сервера \"{host_name}\" в данный момент не настроены тарифы для продления."
            )
            return

        await safe_edit_or_send(callback.message, 
            f"Выберите тариф для продления ключа на сервере \"{host_name}\":",
            reply_markup=keyboards.create_plans_keyboard(
                plans=plans,
                action="extend",
                host_name=host_name,
                key_id=key_id
            )
        )

    @user_router.callback_query(F.data.startswith("buy_"))
    @registration_required
    async def plan_selection_handler(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer()

        parts = callback.data.split("_")[1:]
        action = parts[-2]
        key_id = int(parts[-1])
        plan_id = int(parts[-3])
        host_name = "_".join(parts[:-3])

        await state.update_data(
            action=action, key_id=key_id, plan_id=plan_id, host_name=host_name, customer_email=None
        )

        # Skip email verification and go directly to payment options
        await show_payment_options(callback.message, state)
        logger.info(f"Пользователь {callback.from_user.id}: Переход к выбору способа оплаты")

    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "back_to_plans")
    async def back_to_plans_handler(callback: types.CallbackQuery, state: FSMContext):
        data = await state.get_data()
        action = data.get('action')
        host_name = data.get('host_name')
        key_id = data.get('key_id')
    
        try:
            await callback.answer()
        except Exception:
            pass
    
        try:
            if action == 'extend' and host_name and (key_id is not None):
                plans = get_plans_for_host(host_name)
                if plans:
                    await safe_edit_or_send(callback.message, 
                        f"Выберите тариф для продления ключа на сервере \"{host_name}\":",
                        reply_markup=keyboards.create_plans_keyboard(
                            plans=plans,
                            action="extend",
                            host_name=host_name,
                            key_id=int(key_id)
                        )
                    )
                else:
                    await safe_edit_or_send(callback.message, 
                        f"❌ Для сервера \"{host_name}\" не настроены тарифы."
                    )
            elif action == 'new' and host_name:
                plans = get_plans_for_host(host_name)
                if plans:
                    await safe_edit_or_send(callback.message, 
                        "Выберите тариф для нового ключа:",
                        reply_markup=keyboards.create_plans_keyboard(
                            plans=plans,
                            action="new",
                            host_name=host_name
                        )
                    )
                else:
                    await safe_edit_or_send(callback.message, 
                        f"❌ Для сервера \"{host_name}\" не настроены тарифы."
                    )
            elif action == 'new':
                hosts = get_all_hosts()
                if not hosts:
                    await safe_edit_or_send(callback.message, "❌ В данный момент нет доступных серверов для покупки.")
                else:
                    await safe_edit_or_send(callback.message, 
                        "Выберите сервер, на котором хотите приобрести ключ:",
                        reply_markup=keyboards.create_host_selection_keyboard(hosts, action="new")
                    )
            else:
                await show_main_menu(callback.message, edit_message=True)
        finally:
            try:
                await state.clear()
            except Exception:
                pass
    


    async def show_payment_options(message: types.Message, state: FSMContext):
        data = await state.get_data()
        user_data = get_user(message.chat.id)
        plan = get_plan_by_id(data.get('plan_id'))
        
        if not plan:
            try:
                await safe_edit_or_send(message, "❌ Ошибка: Тариф не найден.")
            except TelegramBadRequest:
                await message.answer("❌ Ошибка: Тариф не найден.")
            await state.clear()
            return
        
        price = Decimal(str(plan['price']))
        final_price = price
        message_text = CHOOSE_PAYMENT_METHOD_MESSAGE

        if user_data.get('referred_by') and user_data.get('total_spent', 0) == 0:
            discount_percentage_str = get_setting("referral_discount") or "0"
            discount_percentage = Decimal(discount_percentage_str)
            
            if discount_percentage > 0:
                discount_amount = (price * discount_percentage / 100).quantize(Decimal("0.01"))
                final_price = price - discount_amount

                message_text = (
                    f"🎉 Как приглашенному пользователю, на вашу первую покупку предоставляется скидка {discount_percentage_str}%!\n"
                    f"Старая цена: <s>{price:.2f} RUB</s>\n"
                    f"<b>Новая цена: {final_price:.2f} RUB</b>\n\n"
                ) + CHOOSE_PAYMENT_METHOD_MESSAGE

        # Промокод (если уже применён)
        promo_percent = data.get('promo_discount_percent')
        promo_amount = data.get('promo_discount_amount')
        promo_code = (data.get('promo_code') or '').strip()
        if promo_code:
            try:
                if promo_percent:
                    perc = Decimal(str(promo_percent))
                    if perc > 0:
                        discount_amount = (final_price * perc / 100).quantize(Decimal("0.01"))
                        final_price = (final_price - discount_amount).quantize(Decimal("0.01"))
                elif promo_amount:
                    amt = Decimal(str(promo_amount))
                    if amt > 0:
                        final_price = (final_price - amt).quantize(Decimal("0.01"))
                if final_price < Decimal('0'):
                    final_price = Decimal('0.00')
                # Добавим описание скидки промокода
                promo_line = f"Промокод {promo_code}: "
                if promo_percent:
                    promo_line += f"скидка {Decimal(str(promo_percent)):.0f}%\n"
                elif promo_amount:
                    promo_line += f"скидка {Decimal(str(promo_amount)):.2f} RUB\n"
                else:
                    promo_line += "применён\n"
                message_text = (
                    (f"{promo_line}"
                     f"Старая цена: <s>{price:.2f} RUB</s>\n"
                     f"<b>Новая цена: {final_price:.2f} RUB</b>\n\n")
                    + message_text
                )
            except Exception:
                pass

        await state.update_data(final_price=float(final_price))

        # Получаем основной баланс для показа кнопки оплаты с баланса
        try:
            main_balance = get_balance(message.chat.id)
        except Exception:
            main_balance = 0.0

        show_balance_btn = main_balance >= float(final_price)

        try:
            await safe_edit_or_send(message, 
                message_text,
                reply_markup=keyboards.create_payment_method_keyboard(
                    payment_methods=PAYMENT_METHODS,
                    action=data.get('action'),
                    key_id=data.get('key_id'),
                    show_balance=show_balance_btn,
                    main_balance=main_balance,
                    price=float(final_price),
                    has_promo_applied=bool(promo_code)
                )
            )
        except TelegramBadRequest:
            await message.answer(
                message_text,
                reply_markup=keyboards.create_payment_method_keyboard(
                    payment_methods=PAYMENT_METHODS,
                    action=data.get('action'),
                    key_id=data.get('key_id'),
                    show_balance=show_balance_btn,
                    main_balance=main_balance,
                    price=float(final_price),
                    has_promo_applied=bool(promo_code)
                )
            )
        await state.set_state(PaymentProcess.waiting_for_payment_method)
        
    # --- Промокод: запрос ввода ---
    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "enter_promo_code")
    async def prompt_enter_promo(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer()
        await state.set_state(PaymentProcess.waiting_for_promo_code)
        await safe_edit_or_send(callback.message, 
            "🎟️ Введите промокод текстом:"
        )

    # --- Промокод: обработка ввода ---
    @user_router.message(PaymentProcess.waiting_for_promo_code)
    async def handle_promo_input(message: types.Message, state: FSMContext):
        code = (message.text or "").strip()
        if not code:
            await message.answer("❌ Пустой промокод. Введите код ещё раз.")
            return
        promo, reason = check_promo_code_available(code, message.from_user.id)
        if not promo:
            reasons = {
                "not_found": "❌ Промокод не найден.",
                "inactive": "❌ Промокод деактивирован.",
                "not_started": "❌ Промокод ещё не начал действовать.",
                "expired": "❌ Срок действия промокода истёк.",
                "total_limit_reached": "❌ Достигнут общий лимит использования промокода.",
                "user_limit_reached": "❌ Вы исчерпали лимит использования промокода.",
                "db_error": "❌ Ошибка базы данных. Попробуйте позже.",
                "empty_code": "❌ Пустой промокод.",
            }
            await message.answer(reasons.get(reason or "not_found", "❌ Промокод недоступен."))
            # Вернёмся к выбору оплаты
            await show_payment_options(message, state)
            return
        # Сохраняем в состоянии применённый промокод
        await state.update_data(
            promo_code=promo.get("code"),
            promo_discount_percent=promo.get("discount_percent"),
            promo_discount_amount=promo.get("discount_amount"),
        )
        await message.answer("✅ Промокод применён.")
        await show_payment_options(message, state)
        await state.set_state(PaymentProcess.waiting_for_payment_method)

    # --- Промокод: удалить
    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "remove_promo_code")
    async def remove_promo(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer()
        data = await state.get_data()
        # Очистим поля промокода
        data.pop('promo_code', None)
        data.pop('promo_discount_percent', None)
        data.pop('promo_discount_amount', None)
        await state.set_data(data)
        await callback.message.answer("Промокод удалён.")
        await show_payment_options(callback.message, state)

    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "pay_yookassa")
    async def create_yookassa_payment_handler(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer("Создаю ссылку на оплату...")
        
        data = await state.get_data()
        user_data = get_user(callback.from_user.id)
        
        plan_id = data.get('plan_id')
        plan = get_plan_by_id(plan_id)

        if not plan:
            await callback.message.answer("Произошла ошибка при выборе тарифа.")
            await state.clear()
            return

        base_price = Decimal(str(plan['price']))
        price_rub = base_price

        if user_data.get('referred_by') and user_data.get('total_spent', 0) == 0:
            discount_percentage_str = get_setting("referral_discount") or "0"
            discount_percentage = Decimal(discount_percentage_str)
            if discount_percentage > 0:
                discount_amount = (base_price * discount_percentage / 100).quantize(Decimal("0.01"))
                price_rub = base_price - discount_amount

        final_price_decimal = price_rub
        try:
            final_price_from_state = data.get('final_price')
            if final_price_from_state is not None:
                final_price_decimal = Decimal(str(final_price_from_state)).quantize(Decimal("0.01"))
        except Exception:
            pass

        if final_price_decimal < Decimal('0'):
            final_price_decimal = Decimal('0.00')

        plan_id = data.get('plan_id')
        customer_email = data.get('customer_email')
        host_name = data.get('host_name')
        action = data.get('action')
        key_id = data.get('key_id')
        
        if not customer_email:
            customer_email = get_setting("receipt_email")

        plan = get_plan_by_id(plan_id)
        if not plan:
            await callback.message.answer("Произошла ошибка при выборе тарифа.")
            await state.clear()
            return

        months = plan['months']
        user_id = callback.from_user.id

        try:
            price_str_for_api = f"{final_price_decimal:.2f}"
            price_float_for_metadata = float(final_price_decimal)

            receipt = None
            if customer_email and is_valid_email(customer_email):
                receipt = {
                    "customer": {"email": customer_email},
                    "items": [{
                        "description": f"Подписка на {months} мес.",
                        "quantity": "1.00",
                        "amount": {"value": price_str_for_api, "currency": "RUB"},
                        "vat_code": 1,
                        "payment_subject": "service",
                        "payment_mode": "full_payment"
                    }]
                }
            payment_payload = {
                "amount": {"value": price_str_for_api, "currency": "RUB"},
                "confirmation": {"type": "redirect", "return_url": f"https://t.me/{TELEGRAM_BOT_USERNAME}"},
                "capture": True,
                "description": f"Подписка на {months} мес.",
                "metadata": {
                    "user_id": str(user_id), "months": str(months), "price": f"{price_float_for_metadata:.2f}", 
                    "action": str(action) if action is not None else "",
                    "key_id": (str(key_id) if key_id is not None else ""), "host_name": str(host_name) if host_name is not None else "",
                    "plan_id": (str(plan_id) if plan_id is not None else ""), "customer_email": customer_email or "",
                    "payment_method": "YooKassa",
                    "promo_code": (data.get('promo_code') or ""),
                    "promo_discount_percent": (str(data.get('promo_discount_percent')) if data.get('promo_discount_percent') is not None else ""),
                    "promo_discount_amount": (str(data.get('promo_discount_amount')) if data.get('promo_discount_amount') is not None else ""),
                }
            }
            if receipt:
                payment_payload['receipt'] = receipt

            payment = Payment.create(payment_payload, uuid.uuid4())
            
            await state.clear()
            
            await safe_edit_or_send(callback.message, 
                "Нажмите на кнопку ниже для оплаты:",
                reply_markup=keyboards.create_payment_keyboard(payment.confirmation.confirmation_url)
            )
        except Exception as e:
            logger.error(f"Не удалось создать платеж YooKassa: {e}", exc_info=True)
            await callback.message.answer("Не удалось создать ссылку на оплату.")
            await state.clear()

    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "pay_yoomoney")
    async def create_yoomoney_payment_handler(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer("Готовлю ссылку ЮMoney…")
        data = await state.get_data()
        user_data = get_user(callback.from_user.id)
        plan = get_plan_by_id(data.get('plan_id'))
        if not plan:
            await safe_edit_or_send(callback.message, "❌ Произошла ошибка при выборе тарифа.")
            await state.clear()
            return
        # Цена со скидкой по рефералке (как у других методов)
        base_price = Decimal(str(plan['price']))
        price_rub = base_price
        if user_data and user_data.get('referred_by') and user_data.get('total_spent', 0) == 0:
            try:
                discount_percentage = Decimal(get_setting("referral_discount") or "0")
            except Exception:
                discount_percentage = Decimal("0")
            if discount_percentage > 0:
                price_rub = base_price - (base_price * discount_percentage / 100).quantize(Decimal("0.01"))

        # Учитываем промокод (final_price хранится в состоянии как float)
        final_price_decimal = price_rub
        try:
            final_price_from_state = data.get('final_price')
            if final_price_from_state is not None:
                final_price_decimal = Decimal(str(final_price_from_state)).quantize(Decimal("0.01"))
        except Exception:
            pass

        if final_price_decimal < Decimal('0'):
            final_price_decimal = Decimal('0.00')

        final_price_float = float(final_price_decimal)

        ym_wallet = (get_setting("yoomoney_wallet") or "").strip()
        if not ym_wallet:
            await safe_edit_or_send(callback.message, "❌ Оплата через ЮMoney временно недоступна.")
            await state.clear()
            return

        months = int(plan['months'])
        user_id = callback.from_user.id
        payment_id = str(uuid.uuid4())
        metadata = {
            "payment_id": payment_id,
            "user_id": user_id,
            "months": months,
            "price": final_price_float,
            "action": data.get('action'),
            "key_id": data.get('key_id'),
            "host_name": data.get('host_name'),
            "plan_id": data.get('plan_id'),
            "customer_email": data.get('customer_email'),
            "payment_method": "YooMoney",
            "promo_code": data.get('promo_code'),
            "promo_discount_percent": data.get('promo_discount_percent'),
            "promo_discount_amount": data.get('promo_discount_amount'),
        }
        # Сохраняем pending транзакцию в БД
        try:
            create_pending_transaction(payment_id, user_id, final_price_float, metadata)
        except Exception as e:
            logger.warning(f"YooMoney: не удалось создать ожидающую транзакцию: {e}")

        # Формируем ссылку QuickPay
        try:
            success_url = f"https://t.me/{TELEGRAM_BOT_USERNAME}" if TELEGRAM_BOT_USERNAME else None
        except Exception:
            success_url = None
        targets = f"Оплата {months} мес."
        pay_url = _build_yoomoney_quickpay_url(
            wallet=ym_wallet,
            amount=final_price_float,
            label=payment_id,
            success_url=success_url,
            targets=targets,
        )

        await state.clear()
        try:
            await safe_edit_or_send(callback.message,
                "Нажмите на кнопку ниже для оплаты:",
                reply_markup=keyboards.create_payment_keyboard(pay_url)
            )
        except TelegramBadRequest:
            await callback.message.answer(
                "Нажмите на кнопку ниже для оплаты:",
                reply_markup=keyboards.create_payment_keyboard(pay_url)
            )

    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "pay_platega")
    async def create_platega_payment_handler(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer("Создаю ссылку на оплату...")

        data = await state.get_data()
        user_data = get_user(callback.from_user.id)

        plan_id = data.get('plan_id')
        plan = get_plan_by_id(plan_id)

        if not plan:
            await callback.message.answer("Произошла ошибка при выборе тарифа.")
            await state.clear()
            return

        base_price = Decimal(str(plan['price']))
        price_rub = base_price

        # Применяем реферальную скидку для первой покупки
        if user_data.get('referred_by') and user_data.get('total_spent', 0) == 0:
            discount_percentage_str = get_setting("referral_discount") or "0"
            discount_percentage = Decimal(discount_percentage_str)
            if discount_percentage > 0:
                discount_amount = (base_price * discount_percentage / 100).quantize(Decimal("0.01"))
                price_rub = base_price - discount_amount

        # Учитываем промокод
        final_price_decimal = price_rub
        try:
            final_price_from_state = data.get('final_price')
            if final_price_from_state is not None:
                final_price_decimal = Decimal(str(final_price_from_state)).quantize(Decimal("0.01"))
        except Exception:
            pass

        if final_price_decimal < Decimal('0'):
            final_price_decimal = Decimal('0.00')

        final_price_float = float(final_price_decimal)
        months = plan['months']

        pay_url = await _create_platega_payment_request(
            user_id=callback.from_user.id,
            price=final_price_float,
            months=months,
            host_name=data.get('host_name'),
            state_data=data,
        )

        if pay_url:
            await safe_edit_or_send(callback.message, 
                "Нажмите на кнопку ниже для оплаты:",
                reply_markup=keyboards.create_payment_keyboard(pay_url)
            )
            await state.clear()
        else:
            await safe_edit_or_send(callback.message, "❌ Не удалось создать счет Platega. Попробуйте другой способ оплаты.")

    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "pay_urlpay")
    async def create_urlpay_payment_handler(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer("Создаю ссылку на оплату...")

        data = await state.get_data()
        user_data = get_user(callback.from_user.id)

        plan_id = data.get('plan_id')
        plan = get_plan_by_id(plan_id)

        if not plan:
            await callback.message.answer("Произошла ошибка при выборе тарифа.")
            await state.clear()
            return

        base_price = Decimal(str(plan['price']))
        price_rub = base_price

        # Применяем реферальную скидку для первой покупки
        if user_data.get('referred_by') and user_data.get('total_spent', 0) == 0:
            discount_percentage_str = get_setting("referral_discount") or "0"
            discount_percentage = Decimal(discount_percentage_str)
            if discount_percentage > 0:
                discount_amount = (base_price * discount_percentage / 100).quantize(Decimal("0.01"))
                price_rub = base_price - discount_amount

        # Учитываем промокод
        final_price_decimal = price_rub
        try:
            final_price_from_state = data.get('final_price')
            if final_price_from_state is not None:
                final_price_decimal = Decimal(str(final_price_from_state)).quantize(Decimal("0.01"))
        except Exception:
            pass

        if final_price_decimal < Decimal('0'):
            final_price_decimal = Decimal('0.00')

        final_price_float = float(final_price_decimal)
        months = plan['months']

        pay_url = await _create_urlpay_payment_request(
            user_id=callback.from_user.id,
            price=final_price_float,
            months=months,
            host_name=data.get('host_name'),
            state_data=data,
        )

        if pay_url:
            await safe_edit_or_send(callback.message, 
                "Нажмите на кнопку ниже для оплаты:",
                reply_markup=keyboards.create_payment_keyboard(pay_url)
            )
            await state.clear()
        else:
            await safe_edit_or_send(callback.message, "❌ Не удалось создать счет URLPay. Попробуйте другой способ оплаты.")

    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "pay_stars")
    async def create_stars_invoice_handler(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
        await callback.answer("Готовлю счёт в Stars…")
        data = await state.get_data()
        user_data = get_user(callback.from_user.id)
        plan = get_plan_by_id(data.get('plan_id'))
        if not plan:
            await safe_edit_or_send(callback.message, "❌ Произошла ошибка при выборе тарифа.")
            await state.clear()
            return
        base_price = Decimal(str(plan['price']))
        price_rub = base_price
        if user_data and user_data.get('referred_by') and user_data.get('total_spent', 0) == 0:
            try:
                discount_percentage = Decimal(get_setting("referral_discount") or "0")
            except Exception:
                discount_percentage = Decimal("0")
            if discount_percentage > 0:
                price_rub = base_price - (base_price * discount_percentage / 100).quantize(Decimal("0.01"))
        months = int(plan['months'])
        price_decimal = Decimal(str(price_rub)).quantize(Decimal("0.01"))
        stars_count = _calc_stars_amount(price_decimal)
        # Для Stars ограничим payload до UUID, метаданные сохраним в pending‑транзакцию
        payment_id = str(uuid.uuid4())
        metadata = {
            "user_id": callback.from_user.id,
            "months": months,
            "price": float(price_decimal),
            "action": data.get('action'),
            "key_id": data.get('key_id'),
            "host_name": data.get('host_name'),
            "plan_id": data.get('plan_id'),
            "customer_email": data.get('customer_email'),
            "payment_method": "Stars",
            "promo_code": data.get('promo_code'),
            "promo_discount_percent": data.get('promo_discount_percent'),
            "promo_discount_amount": data.get('promo_discount_amount'),
        }
        try:
            create_pending_transaction(payment_id, callback.from_user.id, float(price_decimal), metadata)
        except Exception as e:
            logger.warning(f"Stars покупка: не удалось создать ожидающую транзакцию: {e}")
        payload = payment_id

        title = (get_setting("stars_title") or "Покупка VPN")
        description = (get_setting("stars_description") or f"Оплата {months} мес.")
        try:
            await bot.send_invoice(
                chat_id=callback.message.chat.id,
                title=title,
                description=description,
                payload=payload,
                currency="XTR",
                prices=[types.LabeledPrice(label=f"{months} мес.", amount=stars_count)],
            )
            await state.clear()
        except Exception as e:
            logger.error(f"Не удалось отправить счет Stars: {e}")
            await safe_edit_or_send(callback.message, "❌ Не удалось создать счёт Stars. Попробуйте другой способ оплаты.")
            await state.clear()

    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "pay_cryptobot")
    async def create_cryptobot_invoice_handler(callback: types.CallbackQuery, state: FSMContext):
        await callback.answer("Создаю счет в Crypto Pay...")
        
        data = await state.get_data()
        user_data = get_user(callback.from_user.id)
        
        plan_id = data.get('plan_id')
        user_id = data.get('user_id', callback.from_user.id)
        customer_email = data.get('customer_email')
        host_name = data.get('host_name')
        action = data.get('action')
        key_id = data.get('key_id')

        cryptobot_token = get_setting('cryptobot_token')
        if not cryptobot_token:
            logger.error(f"Попытка создания счета Crypto Pay не удалась для пользователя {user_id}: cryptobot_token не установлен.")
            await safe_edit_or_send(callback.message, "❌ Оплата криптовалютой временно недоступна. (Администратор не указал токен).")
            await state.clear()
            return

        plan = get_plan_by_id(plan_id)
        if not plan:
            logger.error(f"Попытка создания счета Crypto Pay не удалась для пользователя {user_id}: План с id {plan_id} не найден.")
            await safe_edit_or_send(callback.message, "❌ Произошла ошибка при выборе тарифа.")
            await state.clear()
            return

        base_price = Decimal(str(plan['price']))
        price_rub_decimal = base_price
        if user_data.get('referred_by') and user_data.get('total_spent', 0) == 0:
            discount_percentage_str = get_setting("referral_discount") or "0"
            discount_percentage = Decimal(discount_percentage_str)
            if discount_percentage > 0:
                discount_amount = (base_price * discount_percentage / 100).quantize(Decimal("0.01"))
                price_rub_decimal = base_price - discount_amount
        months = plan['months']

        final_price_float = float(price_rub_decimal)

        pay_url = await _create_cryptobot_invoice(
            user_id=callback.from_user.id,
            price_rub=final_price_float,
            months=plan['months'],
            host_name=data.get('host_name'),
            state_data=data,
        )
        
        if pay_url:
            await safe_edit_or_send(callback.message, 
                "Нажмите на кнопку ниже для оплаты:",
                reply_markup=keyboards.create_payment_keyboard(pay_url)
            )
            await state.clear()
        else:
            await safe_edit_or_send(callback.message, "❌ Не удалось создать счет CryptoBot. Попробуйте другой способ оплаты.")

    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "pay_tonconnect")
    async def create_ton_invoice_handler(callback: types.CallbackQuery, state: FSMContext):
        logger.info(f"Пользователь {callback.from_user.id}: Вход в create_ton_invoice_handler.")
        data = await state.get_data()
        user_id = callback.from_user.id
        wallet_address = get_setting("ton_wallet_address")
        plan = get_plan_by_id(data.get('plan_id'))
        
        if not wallet_address or not plan:
            await safe_edit_or_send(callback.message, "❌ Оплата через TON временно недоступна.")
            await state.clear()
            return

        await callback.answer("Создаю ссылку и QR-код для TON Connect...")
            
        price_rub = Decimal(str(data.get('final_price', plan['price'])))

        usdt_rub_rate = await get_usdt_rub_rate()
        ton_usdt_rate = await get_ton_usdt_rate()

        if not usdt_rub_rate or not ton_usdt_rate:
            await safe_edit_or_send(callback.message, "❌ Не удалось получить курс TON. Попробуйте позже.")
            await state.clear()
            return

        price_ton = (price_rub / usdt_rub_rate / ton_usdt_rate).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        amount_nanoton = int(price_ton * 1_000_000_000)
        
        payment_id = str(uuid.uuid4())
        metadata = {
            "user_id": user_id, "months": plan['months'], "price": float(price_rub),
            "action": data.get('action'), "key_id": data.get('key_id'),
            "host_name": data.get('host_name'), "plan_id": data.get('plan_id'),
            "customer_email": data.get('customer_email'), "payment_method": "TON Connect",
            "promo_code": data.get('promo_code'),
            "promo_discount_percent": data.get('promo_discount_percent'),
            "promo_discount_amount": data.get('promo_discount_amount'),
        }
        create_pending_transaction(payment_id, user_id, float(price_rub), metadata)

        transaction_payload = {
            'messages': [{'address': wallet_address, 'amount': str(amount_nanoton), 'payload': payment_id}],
            'valid_until': int(datetime.now().timestamp()) + 600
        }

        try:
            connect_url = await _start_ton_connect_process(user_id, transaction_payload)
            
            qr_img = qrcode.make(connect_url)
            bio = BytesIO()
            qr_img.save(bio, "PNG")
            qr_file = BufferedInputFile(bio.getvalue(), "ton_qr.png")

            # Удаляем предыдущее сообщение безопасно (если нельзя удалить, просто пропустим)
            try:
                await callback.message.delete()
            except Exception:
                pass
            await callback.message.answer_photo(
                photo=qr_file,
                caption=(
                    f"💎 **Оплата через TON Connect**\n\n"
                    f"Сумма к оплате: `{price_ton}` **TON**\n\n"
                    f"✅ **Способ 1 (на телефоне):** Нажмите кнопку **'Открыть кошелек'** ниже.\n"
                    f"✅ **Способ 2 (на компьютере):** Отсканируйте QR-код кошельком.\n\n"
                    f"После подключения кошелька подтвердите транзакцию."
                ),
                parse_mode="Markdown",
                reply_markup=keyboards.create_ton_connect_keyboard(connect_url)
            )
            await state.clear()

        except Exception as e:
            logger.error(f"Не удалось сгенерировать ссылку TON Connect для пользователя {user_id}: {e}", exc_info=True)
            await callback.message.answer("❌ Не удалось создать ссылку для TON Connect. Попробуйте позже.")
            await state.clear()

    @user_router.callback_query(PaymentProcess.waiting_for_payment_method, F.data == "pay_balance")
    async def pay_with_main_balance_handler(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
        await callback.answer()
        data = await state.get_data()
        user_id = callback.from_user.id
        plan = get_plan_by_id(data.get('plan_id'))
        if not plan:
            await safe_edit_or_send(callback.message, "❌ Ошибка: Тариф не найден.")
            await state.clear()
            return
        months = int(plan['months'])
        price = float(data.get('final_price', plan['price']))

        # Пытаемся списать средства с основного баланса
        if not deduct_from_balance(user_id, price):
            await callback.answer("Недостаточно средств на основном балансе.", show_alert=True)
            return

        metadata = {
            "user_id": user_id,
            "months": months,
            "price": price,
            "action": data.get('action'),
            "key_id": data.get('key_id'),
            "host_name": data.get('host_name'),
            "plan_id": data.get('plan_id'),
            "customer_email": data.get('customer_email'),
            "payment_method": "Balance",
            "promo_code": data.get('promo_code'),
            "promo_discount_percent": data.get('promo_discount_percent'),
            "promo_discount_amount": data.get('promo_discount_amount'),
            "chat_id": callback.message.chat.id,
            "message_id": callback.message.message_id
        }

        await state.clear()
        await process_successful_payment(bot, metadata)

    # Telegram Payments: подтверждаем pre_checkout
    @user_router.pre_checkout_query()
    async def pre_checkout_handler(pre_checkout_query: types.PreCheckoutQuery, bot: Bot):
        try:
            await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)
        except Exception as e:
            logger.warning(f"pre_checkout_handler не удался: {e}")

    # Сообщение об успешной оплате (в т.ч. Stars)
    @user_router.message(F.successful_payment)
    async def successful_payment_handler(message: types.Message, bot: Bot):
        try:
            sp = message.successful_payment
            payload = sp.invoice_payload or ""
            metadata = {}
            # 1) Пытаемся трактовать payload как JSON (на случай старых инвойсов)
            if payload:
                try:
                    parsed = json.loads(payload)
                    if isinstance(parsed, dict):
                        metadata = parsed
                except Exception:
                    metadata = {}
            # 2) Если JSON не получился — считаем, что payload это payment_id для pending‑транзакции
            if not metadata and payload:
                try:
                    currency = getattr(sp, 'currency', None)
                    total_amount = getattr(sp, 'total_amount', None)
                    payment_method = "Stars" if str(currency).upper() == "XTR" else "Card"
                    md = find_and_complete_pending_transaction(
                        payment_id=payload,
                        amount_rub=None,  # оставляем исходную сумму из pending
                        payment_method=payment_method,
                        currency_name=currency,
                        amount_currency=(float(total_amount) if total_amount is not None else None),
                    )
                    if md:
                        metadata = md
                except Exception as e:
                    logger.error(f"Не удалось разрешить ожидающую транзакцию по payload '{payload}': {e}")
        except Exception as e:
            logger.error(f"Не удалось разобрать payload успешного платежа: {e}")
            metadata = {}
        if not metadata:
            try:
                await message.answer("✅ Оплата получена, но нет данных заказа. Обратитесь в поддержку, если ключ не выдан.")
            except Exception:
                pass
            return
        await process_successful_payment(bot, metadata)


    # =========================================================
    # Перевод баланса между пользователями
    # =========================================================

    class TransferStates(StatesGroup):
        waiting_target = State()
        waiting_amount = State()
        waiting_confirm = State()

    @user_router.callback_query(F.data == "transfer_start")
    async def transfer_start(callback: types.CallbackQuery, state: FSMContext):
        from shop_bot.data_manager import database
        user_id = callback.from_user.id
        balance = database.get_balance(user_id)

        if balance is None or float(balance) <= 0:
            await callback.answer("На балансе нет средств для перевода.", show_alert=True)
            return

        await state.set_state(TransferStates.waiting_target)
        await callback.message.edit_text(
            f"💸 <b>Перевод средств</b>\n\n"
            f"Ваш баланс: <b>{float(balance):.2f} RUB</b>\n\n"
            f"Введите <b>Telegram ID</b> получателя:\n"
            f"<i>(например: 123456789)</i>",
            reply_markup=InlineKeyboardBuilder()
                .button(text="❌ Отмена", callback_data="transfer_cancel")
                .as_markup()
        )
        await callback.answer()

    @user_router.callback_query(F.data == "transfer_cancel")
    async def transfer_cancel(callback: types.CallbackQuery, state: FSMContext):
        await state.clear()
        await callback.message.edit_text("Перевод отменён.")
        await callback.answer()

    @user_router.message(TransferStates.waiting_target)
    async def transfer_got_target(message: types.Message, state: FSMContext):
        from shop_bot.data_manager import database
        text = (message.text or "").strip()
        if not text.lstrip("-").isdigit():
            await message.answer("Введите числовой Telegram ID.")
            return

        target_id = int(text)
        if target_id == message.from_user.id:
            await message.answer("Нельзя перевести самому себе. Введите другой ID.")
            return

        if not database.user_exists(target_id):
            await message.answer(
                "❌ Пользователь с таким ID не найден в боте.\n"
                "Проверьте ID и попробуйте снова."
            )
            return

        await state.update_data(target_id=target_id)
        await state.set_state(TransferStates.waiting_amount)
        balance = database.get_balance(message.from_user.id)
        await message.answer(
            f"Получатель найден.\n\n"
            f"Ваш баланс: <b>{float(balance):.2f} RUB</b>\n\n"
            f"Введите сумму для перевода:"
        )

    @user_router.message(TransferStates.waiting_amount)
    async def transfer_got_amount(message: types.Message, state: FSMContext):
        from shop_bot.data_manager import database
        try:
            amount = float((message.text or "").replace(",", ".").strip())
        except ValueError:
            await message.answer("Введите число, например: 100 или 100.50")
            return

        if amount <= 0:
            await message.answer("Сумма должна быть больше нуля.")
            return

        balance = float(database.get_balance(message.from_user.id) or 0)
        if amount > balance:
            await message.answer(
                f"❌ Недостаточно средств.\n"
                f"Ваш баланс: {balance:.2f} RUB"
            )
            return

        data = await state.get_data()
        await state.update_data(amount=round(amount, 2))
        await state.set_state(TransferStates.waiting_confirm)

        builder = InlineKeyboardBuilder()
        builder.button(text="✅ Подтвердить", callback_data="transfer_do")
        builder.button(text="❌ Отмена", callback_data="transfer_cancel")

        await message.answer(
            f"<b>Подтвердите перевод:</b>\n\n"
            f"👤 Получатель: <code>{data['target_id']}</code>\n"
            f"💸 Сумма: <b>{round(amount, 2):.2f} RUB</b>\n\n"
            f"Ваш баланс после перевода: <b>{balance - amount:.2f} RUB</b>",
            reply_markup=builder.as_markup()
        )

    @user_router.callback_query(F.data == "transfer_do", TransferStates.waiting_confirm)
    async def transfer_do(callback: types.CallbackQuery, state: FSMContext):
        from shop_bot.data_manager import database
        data = await state.get_data()
        target_id = data.get("target_id")
        amount = data.get("amount")

        if not target_id or not amount:
            await state.clear()
            await callback.message.edit_text("Ошибка: данные перевода потеряны. Начните заново.")
            await callback.answer()
            return

        result = database.transfer_balance(
            from_id=callback.from_user.id,
            to_id=target_id,
            amount=float(amount),
        )
        await state.clear()

        if not result.get("ok"):
            await callback.message.edit_text(f"❌ Ошибка перевода:\n{result.get('error')}")
            await callback.answer()
            return

        # уведомление получателю
        try:
            await callback.bot.send_message(
                target_id,
                f"💰 <b>Вам перевели {amount:.2f} RUB</b>\n\n"
                f"От пользователя: <code>{callback.from_user.id}</code>"
            )
        except Exception:
            pass  # получатель мог заблокировать бота

        new_balance = float(database.get_balance(callback.from_user.id) or 0)
        await callback.message.edit_text(
            f"✅ <b>Перевод выполнен</b>\n\n"
            f"Получатель: <code>{target_id}</code>\n"
            f"Сумма: <b>{amount:.2f} RUB</b>\n\n"
            f"Ваш новый баланс: <b>{new_balance:.2f} RUB</b>"
        )
        await callback.answer("Готово")
    
    return user_router

async def _create_platega_payment_request(
    user_id: int,
    price: float,
    months: int,
    host_name: str,
    state_data: dict,
) -> Optional[str]:
    """Создать счёт через Platega и вернуть ссылку на оплату.

    Возвращает URL на оплату или None при ошибке.
    """
    try:
        merchant_id = get_setting("platega_merchant_id")
        api_key = get_setting("platega_api_key")
        if not merchant_id or not api_key:
            logger.error("Platega: отсутствуют merchant_id/api_key в настройках.")
            return None

        # Генерируем уникальный ID транзакции
        transaction_id = str(uuid.uuid4())
        logger.info(f"[PLATEGA] Создаём транзакцию с ID: {transaction_id} для пользователя {user_id}")

        # Метаданные для вебхука
        metadata = {
            "payment_id": transaction_id,
            "user_id": user_id,
            "months": months,
            "price": float(price),
            "action": state_data.get("action"),
            "key_id": state_data.get("key_id"),
            "host_name": host_name,
            "plan_id": state_data.get("plan_id"),
            "customer_email": state_data.get("customer_email"),
            "payment_method": "Platega",
            "promo_code": state_data.get("promo_code"),
            "promo_discount_percent": state_data.get('promo_discount_percent'),
            "promo_discount_amount": state_data.get('promo_discount_amount'),
        }

        # Сохраняем pending транзакцию
        try:
            create_pending_transaction(transaction_id, user_id, float(price), metadata)
            logger.info(f"[PLATEGA] ✅ Pending транзакция создана: {transaction_id}")
        except Exception as e:
            logger.error(f"[PLATEGA] ❌ Не удалось создать ожидающую транзакцию: {e}", exc_info=True)

        # Формируем URL для редиректа
        dom_val = get_setting("domain")
        domain = (dom_val or "").strip() if isinstance(dom_val, str) else dom_val

        return_url = None
        failed_url = None
        try:
            if TELEGRAM_BOT_USERNAME:
                return_url = f"https://t.me/{TELEGRAM_BOT_USERNAME}"
                failed_url = f"https://t.me/{TELEGRAM_BOT_USERNAME}"
        except Exception:
            pass

        # Формируем payload для Platega (используем поле payload для передачи метаданных)
        payload_str = json.dumps(metadata, ensure_ascii=False, separators=(",", ":"))

        # Тело запроса к Platega API
        request_body = {
            "paymentMethod": 2,  # По умолчанию СБП/QR (можно сделать настраиваемым)
            "id": transaction_id,
            "paymentDetails": {
                "amount": float(price),
                "currency": "RUB"
            },
            "description": f"Подписка на {months} мес." if months > 0 else "Пополнение баланса",
            "payload": payload_str
        }

        if return_url:
            request_body["return"] = return_url
        if failed_url:
            request_body["failedUrl"] = failed_url

        # Заголовки для аутентификации
        headers = {
            "Content-Type": "application/json",
            "X-MerchantId": merchant_id,
            "X-Secret": api_key
        }

        # Отправляем запрос к Platega API
        endpoint = "https://app.platega.io/transaction/process"

        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(endpoint, json=request_body, headers=headers, timeout=15) as resp:
                    text = await resp.text()
                    if resp.status not in (200, 201):
                        logger.error(f"Platega: не удалось создать транзакцию (HTTP {resp.status}): {text}")
                        return None
                    try:
                        data_json = await resp.json()
                    except Exception:
                        logger.warning(f"Platega: неожиданный ответ (не JSON): {text}")
                        return None

                    # Получаем ссылку на оплату из ответа
                    pay_url = data_json.get("redirect")
                    if not pay_url:
                        logger.error(f"Platega: не найдено поле redirect в ответе: {data_json}")
                        return None

                    logger.info(f"Platega: создана транзакция {transaction_id} для пользователя {user_id}")
                    return str(pay_url)
            except Exception as e:
                logger.error(f"Platega: ошибка HTTP при создании транзакции: {e}", exc_info=True)
                return None
    except Exception as e:
        logger.error(f"Platega: общая ошибка при создании транзакции: {e}", exc_info=True)
        return None

async def _create_urlpay_payment_request(
    user_id: int,
    price: float,
    months: int,
    host_name: str,
    state_data: dict,
) -> Optional[str]:
    """Создать счёт через URLPay и вернуть ссылку на оплату.

    Возвращает URL на оплату или None при ошибке.
    """
    try:
        shop_id = get_setting("urlpay_shop_id")
        api_key = get_setting("urlpay_api_key")
        secret_key = get_setting("urlpay_secret_key")

        if not shop_id or not api_key or not secret_key:
            logger.error("URLPay: отсутствуют shop_id/api_key/secret_key в настройках.")
            return None

        # Генерируем уникальный UUID для заказа
        order_uuid = str(uuid.uuid4())
        logger.info(f"[URLPAY] Создаём транзакцию с UUID: {order_uuid} для пользователя {user_id}")

        # Метаданные для вебхука
        metadata = {
            "payment_id": order_uuid,
            "user_id": user_id,
            "months": months,
            "price": float(price),
            "action": state_data.get("action"),
            "key_id": state_data.get("key_id"),
            "host_name": host_name,
            "plan_id": state_data.get("plan_id"),
            "customer_email": state_data.get("customer_email"),
            "payment_method": "URLPay",
            "promo_code": state_data.get("promo_code"),
            "promo_discount_percent": state_data.get('promo_discount_percent'),
            "promo_discount_amount": state_data.get('promo_discount_amount'),
        }

        # Сохраняем pending транзакцию
        try:
            create_pending_transaction(order_uuid, user_id, float(price), metadata)
            logger.info(f"[URLPAY] ✅ Pending транзакция создана: {order_uuid}")
        except Exception as e:
            logger.error(f"[URLPAY] ❌ Не удалось создать ожидающую транзакцию: {e}", exc_info=True)

        # Формируем подпись: SHA1(currency + amount + shopId + secret_key)
        import hashlib
        currency = "rub"
        amount_str = f"{price:.2f}"
        sign_string = f"{currency}{amount_str}{shop_id}{secret_key}"
        sign = hashlib.sha1(sign_string.encode('utf-8')).hexdigest()

        # Описание платежа
        description = f"Подписка на {months} мес." if months > 0 else "Пополнение баланса"

        # Формируем items для чека (обязательно по API)
        items = [
            {
                "description": description,
                "quantity": 1,
                "price": float(price),
                "vat_code": 0,  # Без НДС
                "payment_subject": 4,  # Услуга
                "payment_mode": 4,  # Полный расчет
            }
        ]

        # Тело запроса к URLPay API
        request_body = {
            "currency": currency,
            "amount": amount_str,
            "uuid": order_uuid,
            "shopId": int(shop_id),
            "description": description,
            "sign": sign,
            "items": items,
        }

        # Заголовки для аутентификации
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}"
        }

        # Отправляем запрос к URLPay API
        endpoint = "https://urlpay.io/api/v2/payments"

        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(endpoint, json=request_body, headers=headers, timeout=15) as resp:
                    text = await resp.text()
                    if resp.status not in (200, 201):
                        logger.error(f"URLPay: не удалось создать транзакцию (HTTP {resp.status}): {text}")
                        return None
                    try:
                        data_json = await resp.json()
                    except Exception:
                        logger.warning(f"URLPay: неожиданный ответ (не JSON): {text}")
                        return None

                    # Проверяем успех
                    if not data_json.get("success"):
                        logger.error(f"URLPay: ошибка создания платежа: {data_json}")
                        return None

                    # Получаем ссылку на оплату из ответа
                    pay_url = data_json.get("paymentUrl")
                    if not pay_url:
                        logger.error(f"URLPay: не найдено поле paymentUrl в ответе: {data_json}")
                        return None

                    import time
                    logger.info(f"[URLPAY] ✅ Создана транзакция {order_uuid} для пользователя {user_id} в {time.strftime('%H:%M:%S')}")
                    return str(pay_url)
            except Exception as e:
                logger.error(f"URLPay: ошибка HTTP при создании транзакции: {e}", exc_info=True)
                return None
    except Exception as e:
        logger.error(f"URLPay: общая ошибка при создании транзакции: {e}", exc_info=True)
        return None

async def _create_heleket_payment_request(
    user_id: int,
    price: float,
    months: int,
    host_name: str,
    state_data: dict,
) -> Optional[str]:
    """Создать счёт через Heleket и вернуть ссылку на оплату.

    Формирует payload с подписью по той же схеме, которой пользуется вебхук:
    sign = md5( base64( json.dumps(data_sorted) ) + api_key ).

    Возвращает URL на оплату или None при ошибке.
    """
    try:
        merchant_id = get_setting("heleket_merchant_id")
        api_key = get_setting("heleket_api_key")
        if not merchant_id or not api_key:
            logger.error("Heleket: отсутствуют merchant_id/api_key в настройках.")
            return None

        # Метаданные, которые затем будут разобраны в webhook (`description` JSON)
        metadata = {
            "payment_id": str(uuid.uuid4()),
            "user_id": user_id,
            "months": months,
            "price": float(price),
            "action": state_data.get("action"),
            "key_id": state_data.get("key_id"),
            "host_name": host_name,
            "plan_id": state_data.get("plan_id"),
            "customer_email": state_data.get("customer_email"),
            "payment_method": "Crypto",
            "promo_code": state_data.get("promo_code"),
            "promo_discount_percent": state_data.get('promo_discount_percent'),
            "promo_discount_amount": state_data.get('promo_discount_amount'),
        }

        # Базовые поля счёта для Heleket
        dom_val = get_setting("domain")
        domain = (dom_val or "").strip() if isinstance(dom_val, str) else dom_val
        callback_url = None
        try:
            if domain:
                callback_url = f"{str(domain).rstrip('/')}/heleket-webhook"
        except Exception:
            callback_url = None

        # Укажем success_url как возврат в бота
        success_url = None
        try:
            if TELEGRAM_BOT_USERNAME:
                success_url = f"https://t.me/{TELEGRAM_BOT_USERNAME}"
        except Exception:
            success_url = None

        data: Dict[str, object] = {
            "merchant_id": merchant_id,
            "order_id": str(uuid.uuid4()),
            "amount": float(price),
            "currency": "RUB",
            "description": json.dumps(metadata, ensure_ascii=False, separators=(",", ":")),
        }
        if callback_url:
            data["callback_url"] = callback_url
        if success_url:
            data["success_url"] = success_url

        # Формируем подпись в соответствии с обработчиком вебхука
        sorted_data_str = json.dumps(data, sort_keys=True, separators=(",", ":"))
        base64_encoded = base64.b64encode(sorted_data_str.encode()).decode()
        raw_string = f"{base64_encoded}{api_key}"
        sign = hashlib.md5(raw_string.encode()).hexdigest()

        payload = dict(data)
        payload["sign"] = sign

        # Базовый URL API Heleket. Делаем настраиваемым через (необязательную) настройку heleket_api_base.
        api_base_val = get_setting("heleket_api_base")
        api_base = (api_base_val or "https://api.heleket.com").rstrip("/")
        endpoint = f"{api_base}/invoice/create"

        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(endpoint, json=payload, timeout=15) as resp:
                    text = await resp.text()
                    if resp.status not in (200, 201):
                        logger.error(f"Heleket: не удалось создать счёт (HTTP {resp.status}): {text}")
                        return None
                    try:
                        data_json = await resp.json()
                    except Exception:
                        # Если провайдер вернул не JSON
                        logger.warning(f"Heleket: неожиданный ответ (не JSON): {text}")
                        return None
                    pay_url = (
                        data_json.get("payment_url")
                        or data_json.get("pay_url")
                        or data_json.get("url")
                    )
                    if not pay_url:
                        logger.error(f"Heleket: не найдено поле URL в ответе: {data_json}")
                        return None
                    return str(pay_url)
            except Exception as e:
                logger.error(f"Heleket: ошибка HTTP при создании счёта: {e}", exc_info=True)
                return None
    except Exception as e:
        logger.error(f"Heleket: общая ошибка при создании счёта: {e}", exc_info=True)
        return None

async def _create_cryptobot_invoice(
    user_id: int,
    price_rub: float,
    months: int,
    host_name: str,
    state_data: dict,
) -> Optional[str]:
    """Создать счёт в Telegram Crypto Pay и вернуть ссылку на оплату.

    - Конвертирует RUB в USDT по рыночному курсу.
    - Формирует payload в формате, ожидаемом обработчиком вебхука `/cryptobot-webhook`:
      `user_id:months:price:action:key_id:host_name:plan_id:customer_email:payment_method`.
    """
    try:
        token = get_setting("cryptobot_token")
        if not token:
            logger.error("CryptoBot: не задан cryptobot_token")
            return None

        rate = await get_usdt_rub_rate()
        if not rate or rate <= 0:
            logger.error("CryptoBot: не удалось получить курс USDT/RUB")
            return None

        amount_usdt = (Decimal(str(price_rub)) / rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # Собираем payload для вебхука
        payload_parts = [
            str(user_id),
            str(months),
            str(float(price_rub)),
            str(state_data.get("action")),
            str(state_data.get("key_id")),
            str(host_name or ""),
            str(state_data.get("plan_id")),
            str(state_data.get("customer_email")),
            "CryptoBot",
            str(state_data.get("promo_code") or ""),
        ]
        payload = ":".join(payload_parts)

        cp = CryptoPay(token)
        # Пытаемся создать инвойс в USDT; описание — краткое
        invoice = await cp.create_invoice(
            asset="USDT",
            amount=float(amount_usdt),
            description="VPN оплата",
            payload=payload,
        )

        pay_url = None
        try:
            # У разных обёрток могут отличаться имена полей
            pay_url = getattr(invoice, "pay_url", None) or getattr(invoice, "bot_invoice_url", None)
        except Exception:
            pass
        if not pay_url and isinstance(invoice, dict):
            pay_url = invoice.get("pay_url") or invoice.get("bot_invoice_url") or invoice.get("url")
        if not pay_url:
            logger.error(f"CryptoBot: не удалось получить ссылку на оплату из ответа: {invoice}")
            return None
        return str(pay_url)
    except Exception as e:
        logger.error(f"CryptoBot: ошибка при создании счёта: {e}", exc_info=True)
        return None

async def get_usdt_rub_rate() -> Optional[Decimal]:
    """Получить курс USDT→RUB. Возвращает Decimal или None при ошибке."""
    try:
        url = "https://api.coingecko.com/api/v3/simple/price?ids=tether&vs_currencies=rub"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=10) as resp:
                if resp.status != 200:
                    logger.warning(f"USDT/RUB: HTTP {resp.status}")
                    return None
                data = await resp.json()
                val = data.get("tether", {}).get("rub")
                if val is None:
                    return None
                return Decimal(str(val))
    except Exception as e:
        logger.warning(f"USDT/RUB: ошибка получения курса: {e}")
        return None

async def get_ton_usdt_rate() -> Optional[Decimal]:
    """Получить курс TON→USDT (через USD). Возвращает Decimal или None при ошибке."""
    try:
        url = "https://api.coingecko.com/api/v3/simple/price?ids=toncoin&vs_currencies=usd"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=10) as resp:
                if resp.status != 200:
                    logger.warning(f"TON/USD: HTTP {resp.status}")
                    return None
                data = await resp.json()
                usd = data.get("toncoin", {}).get("usd")
                if usd is None:
                    return None
                return Decimal(str(usd))
    except Exception as e:
        logger.warning(f"TON/USD: ошибка получения курса: {e}")
        return None

async def _start_ton_connect_process(user_id: int, transaction_payload: Dict) -> str:
    """Упростённый генератор deep‑link для TON перевода.

    Вместо полноценного протокола TON Connect формируем ссылку вида:
    ton://transfer/<address>?amount=<nanoton>&text=<payload>
    Поддерживается большинством TON-кошельков и удобна для QR.
    """
    try:
        messages = transaction_payload.get("messages") or []
        if not messages:
            raise ValueError("transaction_payload.messages is empty")
        msg = messages[0]
        address = msg.get("address")
        amount = msg.get("amount")  # в нанотонах как строка
        payload_text = msg.get("payload") or ""
        if not address or not amount:
            raise ValueError("address/amount are required in transaction message")
        # Сформируем ton://transfer ...
        params = {"amount": amount}
        if payload_text:
            params["text"] = str(payload_text)
        query = urlencode(params)
        return f"ton://transfer/{address}?{query}"
    except Exception as e:
        logger.error(f"TON генерация deep link не удалась: {e}")
        # Фолбэк: без параметров
        return "ton://transfer"

def _build_yoomoney_quickpay_url(
    wallet: str,
    amount: float,
    label: str,
    success_url: Optional[str] = None,
    targets: Optional[str] = None,
) -> str:
    try:
        params = {
            "receiver": wallet,
            "quickpay-form": "shop",
            "sum": f"{float(amount):.2f}",
            "label": label,
        }
        if success_url:
            params["successURL"] = success_url
        if targets:
            params["targets"] = targets
        base = "https://yoomoney.ru/quickpay/confirm.xml"
        return f"{base}?{urlencode(params)}"
    except Exception:
        return "https://yoomoney.ru/"

async def notify_admin_of_purchase(bot: Bot, metadata: dict):
    try:
        admin_id_raw = get_setting("admin_telegram_id")
        if not admin_id_raw:
            return
        admin_id = int(admin_id_raw)
        user_id = metadata.get('user_id')
        host_name = metadata.get('host_name')
        months = metadata.get('months')
        price = metadata.get('price')
        action = metadata.get('action')
        payment_method = metadata.get('payment_method') or 'Unknown'
        # Локализация методов оплаты для уведомления админу
        payment_method_map = {
            'Balance': 'Баланс',
            'Card': 'Карта',
            'Crypto': 'Крипто',
            'USDT': 'USDT',
            'TON': 'TON',
        }
        payment_method_display = payment_method_map.get(payment_method, payment_method)
        plan_id = metadata.get('plan_id')
        plan = get_plan_by_id(plan_id)
        plan_name = plan.get('plan_name', 'Unknown') if plan else 'Unknown'

        text = (
            "📥 Новая оплата\n"
            f"👤 Пользователь: {user_id}\n"
            f"🗺️ Хост: {host_name}\n"
            f"📦 Тариф: {plan_name} ({months} мес.)\n"
            f"💳 Метод: {payment_method_display}\n"
            f"💰 Сумма: {float(price):.2f} RUB\n"
            f"⚙️ Действие: {'Новый ключ' if action == 'new' else 'Продление'}"
        )
        await bot.send_message(admin_id, text)
    except Exception as e:
        logger.warning(f"notify_admin_of_purchase не удался: {e}")

async def process_successful_payment(bot: Bot, metadata: dict):
    try:
        action = metadata.get('action')
        user_id = int(metadata.get('user_id'))
        price = float(metadata.get('price'))
        # Поля ниже нужны только для покупок ключей/продлений
        months = int(metadata.get('months', 0))
        key_id = int(metadata.get('key_id', 0)) if metadata.get('key_id') is not None else 0
        host_name = metadata.get('host_name', '')
        plan_id = int(metadata.get('plan_id', 0)) if metadata.get('plan_id') is not None else 0
        customer_email = metadata.get('customer_email')
        payment_method = metadata.get('payment_method')

        chat_id_to_delete = metadata.get('chat_id')
        message_id_to_delete = metadata.get('message_id')
        
    except (ValueError, TypeError) as e:
        logger.error(f"КРИТИЧЕСКАЯ ОШИБКА: Не удалось разобрать метаданные. Ошибка: {e}. Метаданные: {metadata}")
        return

    if chat_id_to_delete and message_id_to_delete:
        try:
            await bot.delete_message(chat_id=chat_id_to_delete, message_id=message_id_to_delete)
        except TelegramBadRequest as e:
            logger.warning(f"Не удалось удалить сообщение о платеже: {e}")

    # Спец-ветка: пополнение баланса
    if action == "top_up":
        try:
            ok = add_to_balance(user_id, float(price))
        except Exception as e:
            logger.error(f"Не удалось добавить к балансу для пользователя {user_id}: {e}", exc_info=True)
            ok = False
        # Лог транзакции
        try:
            user_info = get_user(user_id)
            log_username = user_info.get('username', 'N/A') if user_info else 'N/A'
            log_transaction(
                username=log_username,
                transaction_id=None,
                payment_id=str(uuid.uuid4()),
                user_id=user_id,
                status='paid',
                amount_rub=float(price),
                amount_currency=None,
                currency_name=None,
                payment_method=payment_method or 'Unknown',
                metadata=json.dumps({"action": "top_up"})
            )
        except Exception:
            pass
        try:
            current_balance = 0.0
            try:
                current_balance = float(get_balance(user_id))
            except Exception:
                pass
            if ok:
                await bot.send_message(
                    chat_id=user_id,
                    text=(
                        f"✅ Оплата получена!\n"
                        f"💼 Баланс пополнен на {float(price):.2f} RUB.\n"
                        f"Текущий баланс: {current_balance:.2f} RUB."
                    ),
                    reply_markup=keyboards.create_profile_keyboard()
                )
            else:
                await bot.send_message(
                    chat_id=user_id,
                    text=(
                        "⚠️ Оплата получена, но не удалось обновить баланс. "
                        "Обратитесь в поддержку."
                    ),
                    reply_markup=keyboards.create_support_keyboard()
                )
        except Exception:
            pass
        # Админ-уведомление о пополнении (по возможности)
        try:
            admins = [u for u in (get_all_users() or []) if is_admin(u.get('telegram_id') or 0)]
            for a in admins:
                admin_id = a.get('telegram_id')
                if admin_id:
                    await bot.send_message(admin_id, f"📥 Пополнение: пользователь {user_id}, сумма {float(price):.2f} RUB")
        except Exception:
            pass
        return

    processing_message = await bot.send_message(
        chat_id=user_id,
        text=f"✅ Оплата получена! Обрабатываю ваш запрос на сервере \"{host_name}\"..."
    )
    try:
        email = ""
        # Цена нужна ниже вне зависимости от ветки
        price = float(metadata.get('price'))
        result = None
        # Определяем email для операции и вызываем панель для обеих веток (new/extend)
        if action == "new":
            # Сформируем email в формате {username}@bot.local с авто-суффиксом при коллизиях
            user_data = get_user(user_id) or {}
            raw_username = (user_data.get('username') or f'user{user_id}').lower()
            username_slug = re.sub(r"[^a-z0-9._-]", "_", raw_username).strip("_")[:16] or f"user{user_id}"
            base_local = f"{username_slug}"
            candidate_local = base_local
            attempt = 1
            while True:
                candidate_email = f"{candidate_local}@bot.local"
                if not get_key_by_email(candidate_email):
                    break
                attempt += 1
                candidate_local = f"{base_local}-{attempt}"
                if attempt > 100:
                    candidate_local = f"{base_local}-{int(datetime.now().timestamp())}"
                    candidate_email = f"{candidate_local}@bot.local"
                    break
        else:
            # Продление существующего ключа — достаём email по key_id
            existing_key = get_key_by_id(key_id)
            if not existing_key or not existing_key.get('key_email'):
                await safe_edit_or_send(processing_message, "❌ Не удалось найти ключ для продления.")
                return
            candidate_email = existing_key['key_email']

        # Рассчитываем timestamp истечения
        new_expiry = datetime.now() + timedelta(days=int(months * 30))
        expiry_timestamp_ms = int(new_expiry.timestamp() * 1000)

        result = await xui_api.create_or_update_key_on_host(
            host_name=host_name,
            email=candidate_email,
            expiry_timestamp_ms=expiry_timestamp_ms
        )
        if not result:
            await safe_edit_or_send(processing_message, "❌ Не удалось создать/обновить ключ в панели.")
            return

        if action == "new":
            key_id = add_new_key(
                user_id=user_id,
                host_name=host_name,
                xui_client_uuid=result['client_uuid'],
                key_email=result['email'],
                expiry_timestamp_ms=result['expiry_timestamp_ms']
            )
        elif action == "extend":
            update_key_info(key_id, result['client_uuid'], result['expiry_timestamp_ms'])

        # Начисляем реферальное вознаграждение по покупке — применяется для new и extend
        user_data = get_user(user_id)
        referrer_id = user_data.get('referred_by') if user_data else None
        if referrer_id:
            try:
                referrer_id = int(referrer_id)
            except Exception:
                logger.warning(f"Referral: invalid referrer_id={referrer_id} for user {user_id}")
                referrer_id = None
        if referrer_id:
            # Выбор логики по типу: процент, фикс за покупку; для fixed_start_referrer — вознаграждение по покупке не начисляем
            try:
                reward_type = (get_setting("referral_reward_type") or "percent_purchase").strip()
            except Exception:
                reward_type = "percent_purchase"
            reward = Decimal("0")
            if reward_type == "fixed_start_referrer":
                reward = Decimal("0")
            elif reward_type == "fixed_purchase":
                try:
                    amount_raw = get_setting("fixed_referral_bonus_amount") or "50"
                    reward = Decimal(str(amount_raw)).quantize(Decimal("0.01"))
                except Exception:
                    reward = Decimal("50.00")
            else:
                # percent_purchase (по умолчанию)
                try:
                    percentage = Decimal(get_setting("referral_percentage") or "0")
                except Exception:
                    percentage = Decimal("0")
                reward = (Decimal(str(price)) * percentage / 100).quantize(Decimal("0.01"))
            logger.info(f"Referral: user={user_id}, referrer={referrer_id}, type={reward_type}, reward={float(reward):.2f}")
            if float(reward) > 0:
                try:
                    ok = add_to_balance(referrer_id, float(reward))
                except Exception as e:
                    logger.warning(f"Referral: add_to_balance failed for referrer {referrer_id}: {e}")
                    ok = False
                try:
                    add_to_referral_balance_all(referrer_id, float(reward))
                except Exception as e:
                    logger.warning(f"Failed to increment referral_balance_all for {referrer_id}: {e}")
                referrer_username = user_data.get('username', 'пользователь') if user_data else 'пользователь'
                if ok:
                    try:
                        await bot.send_message(
                            chat_id=referrer_id,
                            text=(
                                "💰 Вам начислено реферальное вознаграждение!\n"
                                f"Пользователь: {referrer_username} (ID: {user_id})\n"
                                f"Сумма: {float(reward):.2f} RUB"
                            )
                        )
                    except Exception as e:
                        logger.warning(f"Could not send referral reward notification to {referrer_id}: {e}")

        # Не учитываем в "Потрачено всего" покупки, оплаченные с внутреннего баланса
        try:
            pm_lower = (payment_method or '').strip().lower()
        except Exception:
            pm_lower = ''
        spent_for_stats = 0.0 if pm_lower == 'balance' else float(price)
        update_user_stats(user_id, spent_for_stats, months)
        
        user_info = get_user(user_id)

        log_username = user_info.get('username', 'N/A') if user_info else 'N/A'
        log_status = 'paid'
        log_amount_rub = float(price)
        log_method = metadata.get('payment_method', 'Unknown')
        
        log_metadata = json.dumps({
            "plan_id": metadata.get('plan_id'),
            "plan_name": get_plan_by_id(metadata.get('plan_id')).get('plan_name', 'Unknown') if get_plan_by_id(metadata.get('plan_id')) else 'Unknown',
            "host_name": metadata.get('host_name'),
            "customer_email": metadata.get('customer_email')
        })

        # Определяем payment_id для лога: берём из metadata, если есть (например, при отложенных транзакциях), иначе генерируем новый UUID
        payment_id_for_log = metadata.get('payment_id') or str(uuid.uuid4())

        log_transaction(
            username=log_username,
            transaction_id=None,
            payment_id=payment_id_for_log,
            user_id=user_id,
            status=log_status,
            amount_rub=log_amount_rub,
            amount_currency=None,
            currency_name=None,
            payment_method=log_method,
            metadata=log_metadata
        )
        # Если был применён промокод, фиксируем использование и при необходимости отключаем по лимиту
        try:
            promo_code_used = (metadata.get('promo_code') or '').strip()
            if promo_code_used:
                try:
                    # Пытаемся оценить применённую скидку, если доступна фиксированная сумма
                    applied_amt = 0.0
                    try:
                        if metadata.get('promo_discount_amount') is not None:
                            applied_amt = float(metadata.get('promo_discount_amount') or 0.0)
                    except Exception:
                        applied_amt = 0.0
                    redeemed = redeem_promo_code(
                        promo_code_used,
                        user_id,
                        applied_amount=float(applied_amt or 0.0),
                        order_id=payment_id_for_log,
                    )
                    if redeemed:
                        # Определяем причины для автоматической деактивации
                        limit_total = redeemed.get('usage_limit_total')
                        per_user_limit = redeemed.get('usage_limit_per_user')
                        used_total_now = redeemed.get('used_total') or 0
                        user_usage_count = redeemed.get('user_usage_count')
                        should_deactivate = False
                        reason_lines: list[str] = []

                        if limit_total:
                            try:
                                if used_total_now >= int(limit_total):
                                    should_deactivate = True
                                    reason_lines.append("достигнут общий лимит использования")
                            except Exception:
                                pass

                        if per_user_limit:
                            try:
                                if (user_usage_count or 0) >= int(per_user_limit):
                                    should_deactivate = True
                                    reason_lines.append("исчерпан лимит на пользователя")
                            except Exception:
                                pass

                        # Если не достигнуты лимиты, всё равно выключаем по требованию (при наличии любого лимита)
                        if not should_deactivate and (limit_total or per_user_limit):
                            should_deactivate = True
                            if per_user_limit and not reason_lines:
                                reason_lines.append("лимит на пользователя выставлен (код погашён)")
                            elif limit_total and not reason_lines:
                                reason_lines.append("лимит по количеству использований выставлен (код погашён)")

                        if should_deactivate:
                            try:
                                update_promo_code_status(promo_code_used, is_active=False)
                            except Exception:
                                pass

                        # Уведомим администраторов о факте использования
                        try:
                            plan = get_plan_by_id(plan_id)
                            plan_name = plan.get('plan_name', 'Unknown') if plan else 'Unknown'
                            admins = list(get_admin_ids() or [])
                            if should_deactivate:
                                status_line = "Статус: деактивирован"
                                if reason_lines:
                                    status_line += " (" + ", ".join(reason_lines) + ")"
                            else:
                                status_line = "Статус: активен"
                                if limit_total:
                                    status_line += f" (использовано {used_total_now} из {limit_total})"
                                else:
                                    status_line += f" (использовано {used_total_now})"
                            text = (
                                "🎟️ Промокод использован\n"
                                f"Код: {promo_code_used}\n"
                                f"Пользователь: {user_id}\n"
                                f"Тариф: {plan_name} ({months} мес.)\n"
                                f"{status_line}"
                            )
                            for aid in admins:
                                try:
                                    await bot.send_message(int(aid), text)
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception as e:
                    logger.warning(f"Promo redeem failed for user {user_id}, code {promo_code_used}: {e}")
        except Exception:
            pass
        
        # Аккуратно удаляем служебное сообщение о обработке, если возможно
        try:
            await processing_message.delete()
        except Exception:
            pass
        
        connection_string = None
        new_expiry_date = None
        try:
            connection_string = result.get('connection_string') if isinstance(result, dict) else None
            new_expiry_date = datetime.fromtimestamp(result['expiry_timestamp_ms'] / 1000) if isinstance(result, dict) and 'expiry_timestamp_ms' in result else None
        except Exception:
            connection_string = None
            new_expiry_date = None
        
        all_user_keys = get_user_keys(user_id)
        key_number = next((i + 1 for i, key in enumerate(all_user_keys) if key['key_id'] == key_id), len(all_user_keys))

        final_text = get_purchase_success_text(
            action="создан" if action == "new" else "продлен",
            key_number=key_number,
            expiry_date=new_expiry_date or datetime.now(),
            connection_string=connection_string or ""
        )
        
        await bot.send_message(
            chat_id=user_id,
            text=final_text,
            reply_markup=await keyboards.create_key_info_keyboard(key_id)
        )

        try:
            await notify_admin_of_purchase(bot, metadata)
        except Exception as e:
            logger.warning(f"Failed to notify admin of purchase: {e}")
        
    except Exception as e:
        logger.error(f"Error processing payment for user {user_id} on host {host_name}: {e}", exc_info=True)
        try:
            await safe_edit_or_send(processing_message, "❌ Ошибка при выдаче ключа.")
        except Exception:
            try:
                await bot.send_message(chat_id=user_id, text="❌ Ошибка при выдаче ключа.")
            except Exception:
                pass
