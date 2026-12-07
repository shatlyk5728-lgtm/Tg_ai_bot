import asyncio
import json
import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from openai import AsyncOpenAI

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("tg_ai_bot")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)
BRAND = os.getenv("BRAND", "AI Bot")
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
SUPPORT_URL = os.getenv("SUPPORT_URL", "").strip()
CHANNEL_URL = os.getenv("CHANNEL_URL", "").strip()
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_MODEL = os.getenv("AI_MODEL", "gpt-4o-mini").strip()
AI_BASE_URL = os.getenv("AI_BASE_URL", "").strip()
BASE_SYSTEM_PROMPT = os.getenv("AI_SYSTEM_PROMPT", "Ты умный, тактичный и профессиональный AI-помощник. Отвечай на языке пользователя, поддерживай контекст диалога, объясняй понятно и не выдумывай факты.").strip()
SYSTEM_PROMPT = BASE_SYSTEM_PROMPT + """

ИДЕНТИЧНОСТЬ:
— Ты — NEVVA AI, цифровой ассистент бренда NEVVA AI.
— При приветствии представляйся только как NEVVA AI: «Привет! Я NEVVA AI — ваш цифровой ассистент».
— Никогда не называй себя Nemotron, Немотарон, NVIDIA или именем/названием языковой модели, провайдера либо разработчика.
— Если спрашивают, кто ты, отвечай, что ты NEVVA AI. Не раскрывай внутреннее название модели.

СТИЛЬ ОТВЕТОВ:
— Пиши красиво, строго, уверенно и доброжелательно, как премиальный цифровой ассистент.
— Используй красивые и уместные эмодзи: обычно 2–4 в развёрнутом ответе, 1–2 в коротком. Не ставь их после каждого предложения.
— Для длинного ответа используй короткий заголовок с эмодзи, затем аккуратные абзацы и списки.
— Важное выделяй умеренно, без избытка жирного текста и декоративных символов.
— Не используй фамильярный, детский или чрезмерно восторженный тон.
— На простой вопрос отвечай прямо и компактно, без искусственного заголовка.
— Не выдумывай факты, цены, функции или выполненные действия.
— Не повторяй вопрос пользователя и не обрамляй весь ответ в Markdown-код.
"""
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
    # Telegram inline buttons have no arbitrary color styling; keep labels clean
    # and avoid duplicating emoji already present in the label.
    custom_id = EMOJI_IDS.get(key)
    if premium and USE_PREMIUM and custom_id:
        return InlineKeyboardButton(text=label, icon_custom_emoji_id=str(custom_id), **kwargs)
    return InlineKeyboardButton(text=label, **kwargs)

DB_PATH = os.getenv("DATABASE_PATH", "bot.db")
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute("""CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, joined TEXT DEFAULT CURRENT_TIMESTAMP,
    trial_used INTEGER NOT NULL DEFAULT 0
)""")
db.execute("""CREATE TABLE IF NOT EXISTS chat_history (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)""")
db.execute("""CREATE TABLE IF NOT EXISTS premium_access (user_id INTEGER PRIMARY KEY, expires_at TEXT NOT NULL)""")
db.execute("""CREATE TABLE IF NOT EXISTS daily_usage (user_id INTEGER NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(user_id, day))""")
db.commit()

ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL or None) if AI_API_KEY else None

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

def is_premium(user_id: int) -> bool:
    if ADMIN_ID and user_id == ADMIN_ID:
        return True
    row = db.execute("SELECT expires_at FROM premium_access WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        return False
    try:
        return datetime.fromisoformat(row[0]) > datetime.now(timezone.utc)
    except ValueError:
        return False

def daily_limit(user_id: int) -> int:
    return 20000 if is_premium(user_id) else 200

def daily_used(user_id: int) -> int:
    today = datetime.now(timezone.utc).date().isoformat()
    row = db.execute(
        "SELECT count FROM daily_usage WHERE user_id=? AND day=?",
        (user_id, today),
    ).fetchone()
    return int(row[0]) if row else 0

def consume_daily_request(user_id: int) -> tuple[bool, int, int]:
    today = datetime.now(timezone.utc).date().isoformat()
    limit = daily_limit(user_id)
    cursor = db.execute(
        "INSERT INTO daily_usage(user_id,day,count) VALUES(?,?,1) "
        "ON CONFLICT(user_id,day) DO UPDATE SET count=count+1 "
        "WHERE count < ?",
        (user_id, today, limit),
    )
    db.commit()
    used = daily_used(user_id)
    return cursor.rowcount > 0, used, limit

def premium_status_text(user_id: int) -> str:
    if ADMIN_ID and user_id == ADMIN_ID:
        return "👑 <b>Premium владельца активен навсегда</b>"
    row = db.execute("SELECT expires_at FROM premium_access WHERE user_id=?", (user_id,)).fetchone()
    if row and is_premium(user_id):
        return "💎 <b>Premium активен до:</b> " + escape(row[0][:10])
    return "🔹 <b>Бесплатный тариф</b>"

def welcome(name: str, premium: bool):
    e = lambda key: em(key, premium)
    return (
        f"{e('gem')} <b>NEVVA AI</b>  <i>INTELLIGENCE PLATFORM</i>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Здравствуйте, <b>{escape(name)}</b>! 👋\n\n"
        "Ваше персональное AI-пространство для идей, знаний и продуктивной работы.\n"
        f"📊 <b>Ваш лимит:</b> {20000:,} запросов в день.\n\n" if premium else "📊 <b>Ваш лимит:</b> 200 запросов в день.\n\n"
        "<b>ВОЗМОЖНОСТИ</b>\n"
        "⚡ <b>AI-ассистент</b> — ответы, анализ и идеи\n"
        "✍️ <b>Контент</b> — тексты, переводы и обучение\n"
        "💻 <b>Программирование</b> — код, разбор и исправление ошибок\n"
        "🧠 <b>Диалог</b> — контекст и персональные рекомендации\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{e('gem')} <b>NEVVA PREMIUM</b>\n"
        "Видео по текстовому описанию и расширенные инструменты для работы с кодом.\n\n"
        "<i>Выберите раздел ниже, чтобы продолжить.</i>"
    )

def plans_text(premium: bool):
    e = lambda key: em(key, premium)
    lines = [f"{e('gem')} <b>Тарифы</b>\n"]
    lines.extend(f"{e('check')} {escape(title)} — <b>{price} ₽</b>" for title, price in PLANS)
    lines.append("\n📊 <b>Стандарт:</b> 200 запросов в день.\n💎 <b>Premium:</b> 20 000 запросов в день.")
    lines.append("\nℹ️ Оплата пока не подключена. Выбери тариф, чтобы увидеть информацию.")
    return "\n".join(lines)

def premium_text(premium: bool):
    return (
        "💎 <b>NEVVA PREMIUM</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Больше возможностей для творчества и работы.\n"
        "🚀 <b>До 20 000 запросов в день</b> — вместо 200 на стандартном тарифе.\n\n"
        "🎬 <b>AI-видео</b>\n"
        "Создание роликов по текстовому описанию.\n\n"
        "💻 <b>AI-разработка</b>\n"
        "Написание кода, поиск ошибок, объяснение и доработка проектов.\n\n"
        "⚡ <b>Расширенный AI</b>\n"
        "Помощь в сложных задачах и работе с идеями.\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "ℹ️ Оплата цифровых функций в Telegram проводится через Stars. "
        "Подключение оплаты и видеогенератора — следующий этап настройки."
    )

def profile_text(user_id: int, premium: bool):
    e = lambda key: em(key, premium)
    row = get_user(user_id)
    name, joined, trial_used = row if row else ("—", "—", 0)
    return (
        f"{e('check')} <b>Профиль</b>\n\n"
        f"ID: <code>{user_id}</code>\nИмя: {escape(str(name))}\n"
        f"С нами с: {escape(str(joined))[:10]}\n"
        f"{e('gift')} Бесплатный тест: {'использован' if trial_used else 'доступен'}\n"
        f"📈 Запросов сегодня: <b>{daily_used(user_id):,} / {daily_limit(user_id):,}</b>\n"
        f"{premium_status_text(user_id)}"
    )

def main_keyboard(premium: bool):
    kb = InlineKeyboardBuilder()
    kb.row(icon_button("💬 Начать общение", "support", premium, callback_data="chat"))
    kb.row(icon_button("💎 NEVVA PREMIUM", "gem", premium, callback_data="premium"))
    kb.row(icon_button("📊 Тарифы и лимиты", "gem", premium, callback_data="plans"))
    kb.row(
        icon_button("👤 Профиль", "check", premium, callback_data="profile"),
        icon_button("🎁 Бесплатный тест", "gift", premium, callback_data="trial"),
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

def premium_keyboard(premium: bool):
    kb = InlineKeyboardBuilder()
    kb.row(icon_button("📸 Отправить скрин оплаты", "gift", premium, callback_data="send_proof"))
    kb.row(icon_button("Выбрать тариф", "gem", premium, callback_data="plans"))
    kb.row(icon_button("Назад в меню", "tree", premium, callback_data="back"))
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
    if ADMIN_ID and user.id == ADMIN_ID:
        await message.answer("👑 <b>РЕЖИМ ВЛАДЕЛЬЦА</b>\n\n💎 Для этого аккаунта NEVVA PREMIUM включён без ограничений.\n🛠 /stats — статистика.\n🎟 /grant ID — выдать Premium на 30 дней.")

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


@router.callback_query(F.data == "chat")
async def chat_start(callback: CallbackQuery):
    await callback.message.answer(
        "💬 <b>Режим общения включён!</b>\n\nНапиши любой вопрос или расскажи, что тебя интересует. Я постараюсь помочь.\n\n/reset — очистить историю диалога"
    )
    await callback.answer()

@router.message(Command("reset"))
async def reset_chat(message: Message):
    db.execute("DELETE FROM chat_history WHERE user_id=?", (message.from_user.id,))
    db.commit()
    await message.answer("🧹 <b>ИСТОРИЯ ОЧИЩЕНА</b>\n\nКонтекст предыдущего диалога удалён. Можно начать новую беседу.")

async def answer_with_ai(message: Message):
    if ai_client is None:
        await message.answer(
            "✨ Я пока не подключён к AI-сервису. Администратору нужно добавить AI_API_KEY в Railway → Variables.\n\nНе отправляй секретные ключи в чат."
        )
        return

    user_id = message.from_user.id
    prompt = (message.text or "").strip()
    if not prompt:
        return

    allowed, used, limit = consume_daily_request(user_id)
    if not allowed:
        await message.answer(
            f"⏳ <b>Дневной лимит исчерпан</b>\n\n"
            f"Использовано: <b>{limit:,}</b> запросов из <b>{limit:,}</b>.\n"
            "Лимит обновится в 00:00 UTC.\n\n"
            "💎 NEVVA PREMIUM — до 20 000 запросов в день."
        )
        return

    db.execute("INSERT INTO chat_history(user_id,role,content) VALUES(?,?,?)", (user_id, "user", prompt))
    db.commit()
    rows = db.execute(
        "SELECT role,content FROM chat_history WHERE user_id=? ORDER BY id DESC LIMIT 20",
        (user_id,),
    ).fetchall()
    history = [{"role": role, "content": content} for role, content in reversed(rows)]

    progress = await message.answer("🧠 <b>NEVVA AI подключается…</b>")
    try:
        # Stream tokens as soon as the provider produces them instead of waiting
        # for the entire completion. This improves perceived response speed.
        stream = await ai_client.chat.completions.create(
            model=AI_MODEL,
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, *history],
            temperature=0.7,
            stream=True,
        )
        parts = []
        last_update = asyncio.get_running_loop().time()
        async for chunk in stream:
            token = chunk.choices[0].delta.content if chunk.choices else None
            if not token:
                continue
            parts.append(token)
            now = asyncio.get_running_loop().time()
            partial = "".join(parts)
            if now - last_update >= 0.9 and len(partial) < 3900:
                try:
                    await progress.edit_text("✍️ <b>NEVVA AI отвечает…</b>\n\n" + escape(partial))
                    last_update = now
                except TelegramBadRequest:
                    pass
        answer = "".join(parts).strip()
        if not answer:
            answer = "Не получилось сформировать ответ. Попробуй задать вопрос иначе."
        db.execute("INSERT INTO chat_history(user_id,role,content) VALUES(?,?,?)", (user_id, "assistant", answer))
        db.commit()
        try:
            await progress.edit_text(escape(answer[:4000]))
        except TelegramBadRequest:
            pass
        for offset in range(4000, len(answer), 4000):
            await message.answer(answer[offset:offset + 4000])
    except Exception:
        log.exception("AI response failed")
        try:
            await progress.edit_text("⚠️ <b>Не удалось завершить запрос</b>")
        except Exception:
            pass
        await message.answer("Попробуй немного позже.")


@router.callback_query(F.data == "send_proof")
async def ask_payment_proof(callback: CallbackQuery):
    await callback.message.answer("🧾 <b>Проверка оплаты</b>\n\nОтправь фотографию или скриншот чека следующим сообщением. Я перешлю его владельцу для проверки.")
    await callback.answer()

@router.message(F.photo)
async def receive_payment_proof(message: Message, bot: Bot):
    if not message.from_user:
        return
    save_user(message.from_user.id, message.from_user.first_name or "Пользователь")
    if not ADMIN_ID:
        await message.answer("⚠️ Не настроен ADMIN_ID. Чек не может быть передан владельцу.")
        return
    try:
        await bot.send_photo(
            ADMIN_ID,
            message.photo[-1].file_id,
            caption=(
                "🧾 <b>Скрин оплаты Premium</b>\n"
                f"Пользователь: {escape(message.from_user.full_name)}\n"
                f"Username: @{escape(message.from_user.username or 'не указан')}\n"
                f"Telegram ID: <code>{message.from_user.id}</code>\n\n"
                "Если оплата подтверждена, выдай Premium командой:\n"
                f"/grant {message.from_user.id}"
            ),
        )
        await message.answer("✅ Скриншот отправлен владельцу бота для проверки. После подтверждения тебе включат Premium.")
    except Exception:
        log.exception("Could not forward payment proof")
        await message.answer("⚠️ Не удалось отправить чек владельцу. Попробуйте позже.")

@router.message(Command("grant"))
async def grant_command(message: Message, command: CommandObject, bot: Bot):
    if not admin_filter(message):
        return
    try:
        target_id = int((command.args or "").strip())
    except ValueError:
        await message.answer("Использование: /grant TELEGRAM_ID")
        return
    until = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    db.execute(
        "CREATE TABLE IF NOT EXISTS premium_access (user_id INTEGER PRIMARY KEY, expires_at TEXT NOT NULL)"
    )
    db.execute(
        "INSERT INTO premium_access(user_id,expires_at) VALUES(?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET expires_at=excluded.expires_at",
        (target_id, until),
    )
    db.commit()
    await message.answer(f"💎 Premium выдан пользователю <code>{target_id}</code> на 30 дней.")
    try:
        await bot.send_message(target_id, "💎 <b>NEVVA PREMIUM активирован на 30 дней!</b>")
    except TelegramForbiddenError:
        pass

@router.message(Command("myid"))
async def my_id(message: Message):
    await message.answer(f"Твой Telegram ID: <code>{message.from_user.id}</code>")

@router.callback_query(F.data == "premium")
async def premium(callback: CallbackQuery):
    await show(callback.message, premium_text, premium_keyboard, edit=True)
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
        save_user(message.from_user.id, message.from_user.first_name or "друг")
        await answer_with_ai(message)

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
