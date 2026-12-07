import asyncio
import json
import logging
import os
import sqlite3
from html import escape
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("tg_ai_bot")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)
BRAND = os.getenv("BRAND", "AI Bot")
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
SUPPORT_URL = os.getenv("SUPPORT_URL", "").strip()
CHANNEL_URL = os.getenv("CHANNEL_URL", "").strip()
USE_PREMIUM = os.getenv("USE_PREMIUM_EMOJI", "0") == "1"

PLANS = [("1 месяц", 99), ("3 месяца", 249), ("12 месяцев", 799)]
FALLBACK = {
    "bolt": "⚡", "globe": "🌐", "tv": "📺", "game": "🎮", "lock": "🔒",
    "support": "💬", "gem": "💎", "tree": "🎄", "check": "✅", "gift": "🎁",
}

def load_emoji_ids():
    try:
        return json.loads(Path("emoji_ids.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

EMOJI_IDS = load_emoji_ids()

def em(key: str, premium: bool = True) -> str:
    char = FALLBACK[key]
    custom_id = EMOJI_IDS.get(key)
    if premium and USE_PREMIUM and custom_id:
        return f'<tg-emoji emoji-id="{escape(str(custom_id))}">{char}</tg-emoji>'
    return char

def icon_button(label: str, key: str, premium: bool, **kwargs):
    custom_id = EMOJI_IDS.get(key)
    if premium and USE_PREMIUM and custom_id:
        return InlineKeyboardButton(text=label, icon_custom_emoji_id=str(custom_id), **kwargs)
    return InlineKeyboardButton(text=f"{FALLBACK[key]} {label}", **kwargs)

DB_PATH = os.getenv("DATABASE_PATH", "bot.db")
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute("""CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, joined TEXT DEFAULT CURRENT_TIMESTAMP,
    trial_used INTEGER NOT NULL DEFAULT 0
)""")
db.commit()

def save_user(user_id: int, name: str):
    db.execute(
        "INSERT INTO users(id,name) VALUES(?,?) "
        "ON CONFLICT(id) DO UPDATE SET name=excluded.name",
        (user_id, name),
    )
    db.commit()

def get_user(user_id: int):
    return db.execute(
        "SELECT name, joined, trial_used FROM users WHERE id=?", (user_id,)
    ).fetchone()

def welcome(name: str, premium: bool):
    e = lambda key: em(key, premium)
    return (
        f"{e('tree')} <b>Привет, {escape(name)}!</b>\n\n"
        f"{e('lock')} <b>{escape(BRAND)}</b> — твой цифровой сервис.\n\n"
        f"<b>Возможности:</b>\n"
        f"{e('bolt')} высокая скорость\n{e('globe')} разные страны и локации\n"
        f"{e('tv')} просмотр видео\n{e('game')} комфорт для игр\n"
        f"{e('lock')} приватность и защита\n{e('support')} поддержка\n\n"
        f"{e('gem')} <b>Премиум-подписка</b> открывает дополнительные возможности.\n"
        f"{e('gift')} Новым пользователям доступен бесплатный тест.\n\n"
        "Выбери действие в меню ниже."
    )

def plans_text(premium: bool):
    e = lambda key: em(key, premium)
    lines = [f"{e('gem')} <b>Тарифы</b>\n"]
    lines.extend(f"{e('check')} {escape(title)} — <b>{price} ₽</b>" for title, price in PLANS)
    lines.append("\nОплата пока не подключена. Выбери тариф, чтобы увидеть информацию.")
    return "\n".join(lines)

def profile_text(user_id: int, premium: bool):
    e = lambda key: em(key, premium)
    row = get_user(user_id)
    name, joined, trial_used = row if row else ("—", "—", 0)
    return (
        f"{e('check')} <b>Профиль</b>\n\n"
        f"ID: <code>{user_id}</code>\nИмя: {escape(str(name))}\n"
        f"С нами с: {escape(str(joined))[:10]}\n"
        f"{e('gift')} Бесплатный тест: {'использован' if trial_used else 'доступен'}"
    )

def main_keyboard(premium: bool):
    kb = InlineKeyboardBuilder()
    kb.row(icon_button("Тарифы", "gem", premium, callback_data="plans"))
    kb.row(
        icon_button("Профиль", "check", premium, callback_data="profile"),
        icon_button("Бесплатный тест", "gift", premium, callback_data="trial"),
    )
    if WEBAPP_URL:
        kb.row(icon_button("Открыть приложение", "globe", premium, web_app=WebAppInfo(url=WEBAPP_URL)))
    links = []
    if SUPPORT_URL:
        links.append(icon_button("Поддержка", "support", premium, url=SUPPORT_URL))
    if CHANNEL_URL:
        links.append(icon_button("Канал", "bolt", premium, url=CHANNEL_URL))
    if links:
        kb.row(*links)
    return kb.as_markup()

def plans_keyboard(premium: bool):
    kb = InlineKeyboardBuilder()
    for index, (title, price) in enumerate(PLANS):
        kb.row(icon_button(f"{title} — {price} ₽", "gem", premium, callback_data=f"buy:{index}"))
    kb.row(icon_button("Назад", "tree", premium, callback_data="back"))
    return kb.as_markup()

def back_keyboard(premium: bool):
    kb = InlineKeyboardBuilder()
    kb.row(icon_button("Назад", "tree", premium, callback_data="back"))
    return kb.as_markup()

async def show(message: Message, text_fn, keyboard_fn, edit=False):
    for premium in (True, False):
        try:
            text = text_fn(premium)
            markup = keyboard_fn(premium)
            if edit:
                await message.edit_text(text, reply_markup=markup)
            else:
                await message.answer(text, reply_markup=markup)
            return
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return
            log.warning("Message send failed (premium=%s): %s", premium, exc)
    if not edit:
        await message.answer("Не удалось отправить меню. Попробуй /start ещё раз.")

router = Router()

@router.message(CommandStart())
async def start(message: Message):
    user = message.from_user
    save_user(user.id, user.first_name or "друг")
    await show(message, lambda premium: welcome(user.first_name or "друг", premium), main_keyboard)

@router.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "Команды бота:\n/start — главное меню\n/help — помощь\n"
        "Для связи используй кнопку поддержки в меню."
    )

@router.callback_query(F.data == "back")
async def back(callback: CallbackQuery):
    await show(callback.message, lambda premium: welcome(callback.from_user.first_name or "друг", premium), main_keyboard, edit=True)
    await callback.answer()

@router.callback_query(F.data == "plans")
async def plans(callback: CallbackQuery):
    await show(callback.message, plans_text, plans_keyboard, edit=True)
    await callback.answer()

@router.callback_query(F.data == "profile")
async def profile(callback: CallbackQuery):
    await show(callback.message, lambda premium: profile_text(callback.from_user.id, premium), back_keyboard, edit=True)
    await callback.answer()

@router.callback_query(F.data == "trial")
async def trial(callback: CallbackQuery):
    row = get_user(callback.from_user.id)
    if not row:
        save_user(callback.from_user.id, callback.from_user.first_name or "друг")
        row = get_user(callback.from_user.id)
    if row[2]:
        await callback.answer("Бесплатный тест уже использован.", show_alert=True)
        return
    db.execute("UPDATE users SET trial_used=1 WHERE id=?", (callback.from_user.id,))
    db.commit()
    await callback.answer(
        "Заявка на бесплатный тест отмечена. Выдача ключа/доступа ещё не подключена — свяжитесь с поддержкой.",
        show_alert=True,
    )

@router.callback_query(F.data.startswith("buy:"))
async def buy(callback: CallbackQuery):
    try:
        index = int(callback.data.split(":", 1)[1])
        title, price = PLANS[index]
    except (ValueError, IndexError):
        await callback.answer("Неизвестный тариф.", show_alert=True)
        return
    await callback.answer(
        f"Тариф «{title}» — {price} ₽. Приём платежей ещё не подключён.",
        show_alert=True,
    )

def admin_filter(message: Message):
    return ADMIN_ID != 0 and message.from_user and message.from_user.id == ADMIN_ID

@router.message(Command("stats"))
async def stats(message: Message):
    if not admin_filter(message):
        return
    total = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    trials = db.execute("SELECT COUNT(*) FROM users WHERE trial_used=1").fetchone()[0]
    await message.answer(f"Пользователей: <b>{total}</b>\nТестов отмечено: <b>{trials}</b>")

@router.message(Command("broadcast"))
async def broadcast(message: Message, command: CommandObject, bot: Bot):
    if not admin_filter(message):
        return
    if not command.args:
        await message.answer("Использование: /broadcast текст сообщения")
        return
    user_ids = [row[0] for row in db.execute("SELECT id FROM users").fetchall()]
    sent = failed = 0
    for user_id in user_ids:
        try:
            await bot.send_message(user_id, command.args)
            sent += 1
        except (TelegramForbiddenError, TelegramBadRequest):
            failed += 1
        await asyncio.sleep(0.05)
    await message.answer(f"Рассылка завершена. Доставлено: {sent}, ошибок: {failed}")

@router.message()
async def unknown_message(message: Message):
    if message.text and not message.text.startswith("/"):
        await message.answer("Я пока работаю как бот подписки. Используй /start для открытия меню.")

async def main():
    if not BOT_TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN. Добавь его в Railway → Variables.")
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    await bot.delete_webhook(drop_pending_updates=True)
    me = await bot.get_me()
    log.info("Бот @%s запущен", me.username)
    try:
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()
        db.close()

if __name__ == "__main__":
    asyncio.run(main())
