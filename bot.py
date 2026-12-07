import asyncio
import json
import logging
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, KeyboardButton, Message, ReplyKeyboardMarkup, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from openai import AsyncOpenAI
import httpx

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
AI_FAST_MODEL = os.getenv("AI_FAST_MODEL", "nvidia/nemotron-3.5-bolt-e4b").strip()
WEBSITE_MODEL = os.getenv("WEBSITE_MODEL", "deepseek-ai/deepseek-v4-flash").strip()
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://integrate.api.nvidia.com/v1").strip().rstrip("/")
# Accept either the API base URL or a pasted endpoint URL; the OpenAI SDK appends
# /chat/completions itself, so keeping that suffix here causes a 404.
for _endpoint_suffix in ("/chat/completions", "/models"):
    if AI_BASE_URL.endswith(_endpoint_suffix):
        AI_BASE_URL = AI_BASE_URL[:-len(_endpoint_suffix)].rstrip("/")
if "integrate.api.nvidia.com" in AI_BASE_URL and not AI_BASE_URL.endswith("/v1"):
    AI_BASE_URL += "/v1"
RUNWAY_API_KEY = os.getenv("RUNWAY_API_KEY", "").strip()
BASE_SYSTEM_PROMPT = os.getenv("AI_SYSTEM_PROMPT", "Ты умный, тактичный и профессиональный AI-помощник. Отвечай на языке пользователя, поддерживай контекст диалога, объясняй понятно и не выдумывай факты.").strip()
SYSTEM_PROMPT = BASE_SYSTEM_PROMPT + """

ИДЕНТИЧНОСТЬ:
— Ты — NEVVA AI, цифровой ассистент бренда NEVVA AI.
— При приветствии представляйся только как NEVVA AI: «Привет! Я NEVVA AI — ваш цифровой ассистент».
— Никогда не называй себя Nemotron, Немотарон, NVIDIA или именем/названием языковой модели, провайдера либо разработчика.
— Если спрашивают, кто ты, отвечай, что ты NEVVA AI. Не раскрывай внутреннее название модели.
— Если спрашивают «кто твой владелец», «кто создал бота» или «кто основатель NEVVA AI», отвечай точно: «Мой владелец — @Shatlyk_python».
— Не приписывай владельцу другие имена, должности или биографические сведения.
— Старайся решать запрос пользователя по существу: сначала дай готовый результат, затем кратко объясни его. Если данных недостаточно, задай один конкретный уточняющий вопрос. Не отвечай шаблонным отказом, если задачу можно выполнить в рамках доступных возможностей.
— Для задач с вычислениями проверяй результат; для кода давай рабочий пример и инструкции; для текста сразу создавай готовый вариант.

СТИЛЬ ОТВЕТОВ:
— Пиши красиво, строго, уверенно и доброжелательно, как премиальный цифровой ассистент.
— Используй уместные эмодзи как понятные визуальные подсказки в интерфейсе и ответах: 🏠 главное меню, 💬 диалог, 🧰 инструменты, 👤 профиль, 💎 Premium, 💳 тарифы и оплата, ⚙️ настройки, 📊 статистика, ✅ успех, ⚠️ предупреждение, ❌ ошибка, ⏳ ожидание, 💡 совет.
— Добавляй 1–3 эмодзи в заголовки, пункты меню и важные статусы, чтобы человеку было легко ориентироваться. Не ставь эмодзи в каждое предложение и не перегружай текст; для серьёзных тем сохраняй спокойный профессиональный тон.
— Для длинного ответа используй короткий заголовок, затем аккуратные абзацы и списки.
— Важное выделяй умеренно, без избытка жирного текста и декоративных символов.
— Не используй фамильярный, детский или чрезмерно восторженный тон.
— На простой вопрос отвечай прямо и компактно, без искусственного заголовка.
— Если пользователь просит сменить, выбрать или переключить AI-модель, не отвечай, что это невозможно. Это действие интерфейса NEVVA AI: обработчик бота должен открыть меню моделей или применить явно названную доступную модель.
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


# Старые цветные стикеры и анимации удалены в рамках перехода на TITANIUM GRAY.

DB_PATH = os.getenv("DATABASE_PATH", "bot.db")
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute("""CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, joined TEXT DEFAULT CURRENT_TIMESTAMP,
    trial_used INTEGER NOT NULL DEFAULT 0
)""")
db.execute("""CREATE TABLE IF NOT EXISTS chat_history (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)""")
db.execute("""CREATE TABLE IF NOT EXISTS premium_access (user_id INTEGER PRIMARY KEY, expires_at TEXT NOT NULL)""")
db.execute("""CREATE TABLE IF NOT EXISTS daily_usage (user_id INTEGER NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(user_id, day))""")
db.execute("""CREATE TABLE IF NOT EXISTS user_modes (user_id INTEGER PRIMARY KEY, mode TEXT NOT NULL)""")
db.execute("""CREATE TABLE IF NOT EXISTS user_models (user_id INTEGER PRIMARY KEY, model TEXT NOT NULL)""")
db.execute("""CREATE TABLE IF NOT EXISTS premium_usage (user_id INTEGER PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0)""")
db.execute("""CREATE TABLE IF NOT EXISTS user_languages (user_id INTEGER PRIMARY KEY, language TEXT NOT NULL DEFAULT 'ru')""")
AVAILABLE_MODELS = []
db.commit()

ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL or None) if AI_API_KEY else None

LANGUAGES = {"ru": "Русский", "en": "English", "tk": "Türkmençe"}

def get_language(user_id: int) -> str:
    row = db.execute("SELECT language FROM user_languages WHERE user_id=?", (user_id,)).fetchone()
    value = row[0] if row else "ru"
    return value if value in LANGUAGES else "ru"

def set_language(user_id: int, language: str):
    if language not in LANGUAGES:
        raise ValueError("Unsupported language")
    db.execute(
        "INSERT INTO user_languages(user_id,language) VALUES(?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET language=excluded.language",
        (user_id, language),
    )
    db.commit()

def language_keyboard():
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="Русский", callback_data="lang:ru"),
        InlineKeyboardButton(text="English", callback_data="lang:en"),
        InlineKeyboardButton(text="Türkmençe", callback_data="lang:tk"),
    )
    return kb.as_markup()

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
    if is_premium(user_id) and not (ADMIN_ID and user_id == ADMIN_ID):
        row = db.execute("SELECT count FROM premium_usage WHERE user_id=?", (user_id,)).fetchone()
        return int(row[0]) if row else 0
    today = datetime.now(timezone.utc).date().isoformat()
    row = db.execute(
        "SELECT count FROM daily_usage WHERE user_id=? AND day=?",
        (user_id, today),
    ).fetchone()
    return int(row[0]) if row else 0

def consume_daily_request(user_id: int) -> tuple[bool, int, int]:
    if ADMIN_ID and user_id == ADMIN_ID:
        return True, 0, 0
    if is_premium(user_id):
        cursor = db.execute("INSERT INTO premium_usage(user_id,count) VALUES(?,1) ON CONFLICT(user_id) DO UPDATE SET count=count+1 WHERE count < 20000", (user_id,))
        db.commit()
        used = daily_used(user_id)
        return cursor.rowcount > 0, used, 20000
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

def welcome(name: str, premium: bool, user_id: int = 0):
    language = get_language(user_id) if user_id else "ru"
    limit = quota_display(user_id) if user_id else f"{20000 if premium else 200:,}"
    if language == "en":
        return (
            "✦ <b>NEVVA AI</b>  <i>INTELLIGENCE PLATFORM</i>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Welcome, <b>{escape(name)}</b>!\n"
            "Your AI assistant for ideas, learning, work and creation.\n\n"
            "◾️ Chat and research\n◾️ Tools for writing, study and business\n"
            "◾️ Code, websites and downloadable project files\n"
            "◾️ Photo, video and voice\n\n"
            f"<b>Your limit:</b> {limit} requests\n"
            "Choose a section below or simply send a message."
        )
    if language == "tk":
        return (
            "✦ <b>NEVVA AI</b>  <i>INTELLIGENCE PLATFORM</i>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Hoş geldiňiz, <b>{escape(name)}</b>!\n"
            "Pikirler, okuw, iş we döredijilik üçin AI kömekçiňiz.\n\n"
            "◾️ Söhbet we gözleg\n◾️ Tekst, okuw we iş gurallary\n"
            "◾️ Kod, web sahypalar we taýýar faýllar\n"
            "◾️ Surat, wideo we ses\n\n"
            f"<b>Çägiňiz:</b> {limit} ýüzlenme\n"
            "Aşakdaky bölümi saýlaň ýa-da habaryňyzy ýazyň."
        )
    return (
        "✦ <b>NEVVA AI</b>  <i>INTELLIGENCE PLATFORM</i>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Добро пожаловать, <b>{escape(name)}</b>!\n"
        "Ваш AI-помощник для идей, учёбы, работы и творчества.\n\n"
        "◾️ Диалог и интеллектуальный поиск\n◾️ Инструменты для текстов, учёбы и бизнеса\n"
        "◾️ Код, сайты и готовые файлы проекта\n"
        "◾️ Фото, видео и голос\n\n"
        f"<b>Ваш лимит:</b> {limit} запросов\n"
        "Выберите раздел ниже или просто отправьте сообщение."
    )
def plans_text(premium: bool):
    e = lambda key: em(key, premium)
    lines = ["💳 <b>ТАРИФЫ NEVVA AI</b>\n", "━━━━━━━━━━━━━━━━━━━━"]
    lines.extend(f"🥇 {escape(title)}  ·  <b>{price} ₽</b>" for title, price in PLANS)
    lines.append("\n🩶 <b>STANDARD</b>  ·  200 запросов в день.\n🥇 <b>PREMIUM</b>  ·  20 000 запросов на 3 дня.")
    lines.append("\n<i>Оплата пока не подключена. Цены отображаются справочно.</i>")
    return "\n".join(lines)

def premium_text(premium: bool):
    return (
        "🥇 <b>NEVVA PREMIUM</b>  <i>· GOLD EDITION</i>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "Больше пространства для серьёзных задач и ежедневной работы.\n\n"
        "◈ <b>20 000 запросов всего на срок 3 дня</b>\n"
        "◈ <b>Выбор AI-модели из доступных по API-ключу</b>\n"
        "◈ <b>522 AI-инструмента</b> для разных сценариев\n"
        "◈ <b>Помощь с кодом, текстами, анализом и планированием</b>\n\n"
        "🩶 <i>TITANIUM GREY · спокойный стиль, точные ответы</i>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "ℹ️ Оплата через Telegram Stars и дополнительные функции Premium пока не подключены."
    )

def remaining_requests(user_id: int) -> int:
    if ADMIN_ID and user_id == ADMIN_ID:
        return -1
    return max(0, daily_limit(user_id) - daily_used(user_id))

def quota_display(user_id: int) -> str:
    if ADMIN_ID and user_id == ADMIN_ID:
        return "∞ · безлимит"
    return f"{remaining_requests(user_id):,} из {daily_limit(user_id):,}"

def usage_text(user_id: int) -> str:
    limit = daily_limit(user_id)
    used = daily_used(user_id)
    left = max(0, limit - used)
    left_label = quota_display(user_id)
    plan = "PREMIUM" if is_premium(user_id) else "STANDARD"
    return (
        "📊 <b>ЛИМИТ ЗАПРОСОВ NEVVA AI</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💎 Тариф: <b>{plan}</b>\n"
        f"📥 Использовано за срок тарифа: <b>{used:,}</b>\n"
        f"✅ Осталось: <b>{left_label}</b>\n\n"
        "<i>Бесплатный лимит обновляется ежедневно; Premium — 20 000 запросов на весь срок 3 дня.</i>"
    )

def profile_text(user_id: int, premium: bool):
    e = lambda key: em(key, premium)
    row = get_user(user_id)
    name, joined, trial_used = row if row else ("—", "—", 0)
    return (
        "👤 <b>ЛИЧНЫЙ ПРОФИЛЬ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "◉  ▪  ▫  ◈  ♡\n"
        f"Имя: <b>{escape(str(name))}</b>\n"
        f"ID: <code>{user_id}</code>\n"
        f"Дата регистрации: {escape(str(joined))[:10]}\n"
        f"Статус теста: {'использован' if trial_used else 'доступен'}\n"
        f"Использовано за срок тарифа: <b>{daily_used(user_id):,}</b>\n"
        f"Осталось запросов: <b>{quota_display(user_id)}</b>\n\n"
        f"{premium_status_text(user_id)}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🩶 <i>NEVVA AI · GOLD & TITANIUM</i>"
    )

def main_keyboard(premium: bool, user_id: int = 0):
    language = get_language(user_id) if user_id else "ru"
    if language == "en":
        labels = ["Chat", "AI tools", "Create cartoon", "My profile", "Premium", "Change model", "Code & development", "Language", "Plans", "Help"]
    elif language == "tk":
        labels = ["Söhbet", "AI gurallary", "Multfilm döret", "Profilim", "Premium", "Modeli üýtget", "Kod we işläp düzmek", "Dil", "Tarifler", "Kömek"]
    else:
        labels = ["Начать диалог", "AI-инструменты", "Создать мультфильм", "Мой профиль", "Premium", "Сменить модель", "◾️ Код и разработка", "⚙️ Язык / Language / Dil", "Тарифы", "Помощь"]
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=labels[0]), KeyboardButton(text=labels[1])],
            [KeyboardButton(text=labels[2]), KeyboardButton(text=labels[3])],
            [KeyboardButton(text=labels[4]), KeyboardButton(text=labels[5])],
            [KeyboardButton(text=labels[6]), KeyboardButton(text=labels[7])],
            [KeyboardButton(text=labels[8]), KeyboardButton(text=labels[9])],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Message for NEVVA AI…" if language == "en" else "NEVVA AI üçin habar…" if language == "tk" else "Сообщение для NEVVA AI…",
    )
def plans_keyboard(premium: bool):
    kb = InlineKeyboardBuilder()
    for index, (title, price) in enumerate(PLANS):
        kb.row(icon_button(f"{title} — {price} ₽", "gem", premium, callback_data=f"buy:{index}"))
    kb.row(icon_button("Назад", "tree", premium, callback_data="back"))
    return kb.as_markup()

def premium_keyboard(premium: bool):
    kb = InlineKeyboardBuilder()
    kb.row(icon_button("◼ Выбрать AI-модель", "bolt", premium, callback_data="models"))
    kb.row(icon_button("● Отправить скрин оплаты", "gift", premium, callback_data="send_proof"))
    kb.row(icon_button("◆ Выбрать тариф", "gem", premium, callback_data="plans"))
    kb.row(icon_button("◼ Назад в меню", "tree", premium, callback_data="back"))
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
PENDING_CARTOON_PROMPTS = set()

@router.message(CommandStart())
async def start(message: Message):
    user = message.from_user
    save_user(user.id, user.first_name or "друг")
    await show(message, lambda premium: welcome(user.first_name or "друг", premium, user.id), lambda premium: main_keyboard(premium, user.id))
    if ADMIN_ID and user.id == ADMIN_ID:
        await message.answer("👑 <b>РЕЖИМ ВЛАДЕЛЬЦА</b>\n\n💎 Для этого аккаунта NEVVA PREMIUM включён без ограничений.\n🛠 /stats — статистика.\n🎟 /grant ID — выдать Premium на 30 дней.")

@router.message(Command("language"))
async def language_command(message: Message):
    current = get_language(message.from_user.id)
    names = {"ru": "Русский", "en": "English", "tk": "Türkmençe"}
    await message.answer(
        "⚙️ <b>Язык интерфейса / Interface language / Interfeýs dili</b>\n"
        f"Текущий язык: <b>{names[current]}</b>\nВыбери язык:",
        reply_markup=language_keyboard(),
    )

@router.callback_query(F.data.startswith("lang:"))
async def language_callback(callback: CallbackQuery):
    language = callback.data.split(":", 1)[1]
    if language not in LANGUAGES:
        await callback.answer("Unknown language", show_alert=True)
        return
    set_language(callback.from_user.id, language)
    messages = {
        "ru": "Язык изменён на русский.",
        "en": "Language changed to English.",
        "tk": "Dil türkmen diline üýtgedildi.",
    }
    await callback.message.edit_text(messages[language])
    await callback.message.answer(
        welcome(callback.from_user.first_name or "friend", is_premium(callback.from_user.id), callback.from_user.id),
        reply_markup=main_keyboard(is_premium(callback.from_user.id), callback.from_user.id),
    )
    await callback.answer()

@router.message(Command("usage"))
async def usage_command(message: Message):
    await message.answer(usage_text(message.from_user.id))

@router.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "📚 <b>ПОМОЩЬ NEVVA AI</b>\n\n"
        "🏠 /start — открыть главное меню\n"
        "📊 /usage — посмотреть остаток запросов\n"
        "⚙ /models — выбрать AI-модель (Premium)\n"
        "🧹 /reset — очистить историю диалога\n"
        "❔ /help — показать эту справку\n\n"
        "💬 Чтобы начать, нажми «Начать диалог» или просто напиши сообщение.\n"
        "🧰 Для готовых сценариев открой «AI-инструменты»."
    )
@router.callback_query(F.data == "back")
async def back(callback: CallbackQuery):
    # ReplyKeyboardMarkup cannot be attached to editMessageText.
    # Remove the old inline buttons, then send the home screen as a new message.
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except TelegramBadRequest:
        pass
    await show(callback.message, lambda premium: welcome(callback.from_user.first_name or "друг", premium, callback.from_user.id), lambda premium: main_keyboard(premium, callback.from_user.id))
    await callback.answer()


TOOL_PROMPTS = {
    "rewrite": "Перепиши текст ясно, грамотно и естественно, сохранив смысл.",
    "proofread": "Исправь орфографию, пунктуацию и грамматику. Кратко перечисли важные исправления.",
    "summarize": "Сделай краткое структурированное резюме, выдели главные мысли и выводы.",
    "translate": "Переведи текст. Если язык не указан, определи его и переведи на русский; спроси, если направление неоднозначно.",
    "english": "Помоги с английским: переведи, объясни грамматику и приведи естественный пример.",
    "email": "Подготовь профессиональное письмо с темой и вежливым тоном.",
    "post": "Создай цепляющий пост для соцсетей с хорошей структурой и уместными эмодзи.",
    "ideas": "Предложи 10 оригинальных идей и кратко оцени плюсы каждой.",
    "plan": "Составь реалистичный пошаговый план с этапами и приоритетами.",
    "study": "Объясни тему простыми словами, затем дай пример и мини-проверку понимания.",
    "math": "Реши задачу пошагово, проверь вычисления и объясни ход решения.",
    "code": "Напиши чистый, понятный и безопасный код. Укажи как его запустить.",
    "debug": "Проанализируй код или ошибку, найди вероятную причину и предложи исправление.",
    "review": "Проведи code review: найди баги, риски безопасности и улучшения, ранжируй по важности.",
    "data": "Проанализируй предоставленные данные, выдели закономерности и сделай выводы. Не выдумывай отсутствующие данные.",
    "resume": "Помоги составить сильное резюме: структурируй опыт и достижения, не выдумывая факты.",
    "interview": "Проведи тренировочное собеседование: задавай по одному вопросу и оценивай ответы.",
    "recipe": "Предложи рецепт с ингредиентами, количеством, временем и пошаговым приготовлением.",
    "fitness": "Составь общий план физической активности с учётом указанных целей и ограничений; не заменяй медицинскую консультацию.",
    "travel": "Составь маршрут поездки по указанным предпочтениям, бюджету и датам; отмечай, что актуальные детали нужно проверить.",
    "story": "Напиши оригинальный рассказ с выразительным сюжетом и персонажами по запросу.",
    "marketing": "Разработай маркетинговую идею: аудитория, предложение, каналы и измеримые показатели.",
    "product": "Помоги улучшить идею продукта: аудитория, проблема, ценность, MVP и следующие шаги.",
    "explain": "Объясни тему простым языком, от базового к сложному, с аналогиями и примерами.",
}

TOOL_LABELS = [
    ("rewrite", "✍️ Переписать текст"), ("proofread", "🪄 Проверить текст"),
    ("summarize", "📑 Краткое резюме"), ("translate", "🌍 Переводчик"),
    ("english", "🇬🇧 Английский"), ("email", "📧 Письмо"),
    ("post", "📱 Пост для соцсетей"), ("ideas", "💡 Генератор идей"),
    ("plan", "🗓 Планировщик"), ("study", "📚 Репетитор"),
    ("math", "➗ Математик"), ("code", "💻 Написать код"),
    ("debug", "🐞 Исправить ошибку"), ("review", "🔍 Проверить код"),
    ("data", "📊 Анализ данных"), ("resume", "🧑‍💼 Резюме"),
    ("interview", "🎤 Собеседование"), ("recipe", "🍳 Рецепты"),
    ("fitness", "🏃 План активности"), ("travel", "🧳 Путешествия"),
    ("story", "📖 Рассказ"), ("marketing", "📣 Маркетинг"),
    ("product", "🚀 Идея продукта"), ("explain", "🧠 Объяснить тему"),
]

EXTRA_TOOLS = [
  [
    "biz_create",
    "🏢 Бизнес Создать",
    "Контекст инструмента: бизнес-модели, клиенты, ценность и операционные процессы. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "biz_analyze",
    "🏢 Бизнес Анализ",
    "Контекст инструмента: бизнес-модели, клиенты, ценность и операционные процессы. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "biz_plan",
    "🏢 Бизнес План",
    "Контекст инструмента: бизнес-модели, клиенты, ценность и операционные процессы. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "biz_improve",
    "🏢 Бизнес Улучшить",
    "Контекст инструмента: бизнес-модели, клиенты, ценность и операционные процессы. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "biz_ideas",
    "🏢 Бизнес Идеи",
    "Контекст инструмента: бизнес-модели, клиенты, ценность и операционные процессы. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "biz_compare",
    "🏢 Бизнес Сравнить",
    "Контекст инструмента: бизнес-модели, клиенты, ценность и операционные процессы. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "biz_template",
    "🏢 Бизнес Шаблон",
    "Контекст инструмента: бизнес-модели, клиенты, ценность и операционные процессы. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "biz_check",
    "🏢 Бизнес Проверка",
    "Контекст инструмента: бизнес-модели, клиенты, ценность и операционные процессы. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "budget_create",
    "💰 Бюджет Создать",
    "Контекст инструмента: личные и проектные бюджеты, расходы и накопления. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "budget_analyze",
    "💰 Бюджет Анализ",
    "Контекст инструмента: личные и проектные бюджеты, расходы и накопления. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "budget_plan",
    "💰 Бюджет План",
    "Контекст инструмента: личные и проектные бюджеты, расходы и накопления. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "budget_improve",
    "💰 Бюджет Улучшить",
    "Контекст инструмента: личные и проектные бюджеты, расходы и накопления. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "budget_ideas",
    "💰 Бюджет Идеи",
    "Контекст инструмента: личные и проектные бюджеты, расходы и накопления. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "budget_compare",
    "💰 Бюджет Сравнить",
    "Контекст инструмента: личные и проектные бюджеты, расходы и накопления. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "budget_template",
    "💰 Бюджет Шаблон",
    "Контекст инструмента: личные и проектные бюджеты, расходы и накопления. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "budget_check",
    "💰 Бюджет Проверка",
    "Контекст инструмента: личные и проектные бюджеты, расходы и накопления. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "hr_create",
    "🧑‍💼 HR Создать",
    "Контекст инструмента: найм, адаптация, развитие и командная работа. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "hr_analyze",
    "🧑‍💼 HR Анализ",
    "Контекст инструмента: найм, адаптация, развитие и командная работа. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "hr_plan",
    "🧑‍💼 HR План",
    "Контекст инструмента: найм, адаптация, развитие и командная работа. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "hr_improve",
    "🧑‍💼 HR Улучшить",
    "Контекст инструмента: найм, адаптация, развитие и командная работа. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "hr_ideas",
    "🧑‍💼 HR Идеи",
    "Контекст инструмента: найм, адаптация, развитие и командная работа. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "hr_compare",
    "🧑‍💼 HR Сравнить",
    "Контекст инструмента: найм, адаптация, развитие и командная работа. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "hr_template",
    "🧑‍💼 HR Шаблон",
    "Контекст инструмента: найм, адаптация, развитие и командная работа. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "hr_check",
    "🧑‍💼 HR Проверка",
    "Контекст инструмента: найм, адаптация, развитие и командная работа. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "ux_create",
    "🎨 UX/UI Создать",
    "Контекст инструмента: пользовательский опыт, интерфейсы и доступность. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "ux_analyze",
    "🎨 UX/UI Анализ",
    "Контекст инструмента: пользовательский опыт, интерфейсы и доступность. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "ux_plan",
    "🎨 UX/UI План",
    "Контекст инструмента: пользовательский опыт, интерфейсы и доступность. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "ux_improve",
    "🎨 UX/UI Улучшить",
    "Контекст инструмента: пользовательский опыт, интерфейсы и доступность. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "ux_ideas",
    "🎨 UX/UI Идеи",
    "Контекст инструмента: пользовательский опыт, интерфейсы и доступность. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "ux_compare",
    "🎨 UX/UI Сравнить",
    "Контекст инструмента: пользовательский опыт, интерфейсы и доступность. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "ux_template",
    "🎨 UX/UI Шаблон",
    "Контекст инструмента: пользовательский опыт, интерфейсы и доступность. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "ux_check",
    "🎨 UX/UI Проверка",
    "Контекст инструмента: пользовательский опыт, интерфейсы и доступность. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "seo_create",
    "🔎 SEO Создать",
    "Контекст инструмента: поисковый контент, структура сайта и поисковое намерение. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "seo_analyze",
    "🔎 SEO Анализ",
    "Контекст инструмента: поисковый контент, структура сайта и поисковое намерение. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "seo_plan",
    "🔎 SEO План",
    "Контекст инструмента: поисковый контент, структура сайта и поисковое намерение. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "seo_improve",
    "🔎 SEO Улучшить",
    "Контекст инструмента: поисковый контент, структура сайта и поисковое намерение. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "seo_ideas",
    "🔎 SEO Идеи",
    "Контекст инструмента: поисковый контент, структура сайта и поисковое намерение. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "seo_compare",
    "🔎 SEO Сравнить",
    "Контекст инструмента: поисковый контент, структура сайта и поисковое намерение. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "seo_template",
    "🔎 SEO Шаблон",
    "Контекст инструмента: поисковый контент, структура сайта и поисковое намерение. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "seo_check",
    "🔎 SEO Проверка",
    "Контекст инструмента: поисковый контент, структура сайта и поисковое намерение. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "sales_create",
    "🤝 Продажи Создать",
    "Контекст инструмента: клиентские потребности, переговоры и коммерческие предложения. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "sales_analyze",
    "🤝 Продажи Анализ",
    "Контекст инструмента: клиентские потребности, переговоры и коммерческие предложения. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "sales_plan",
    "🤝 Продажи План",
    "Контекст инструмента: клиентские потребности, переговоры и коммерческие предложения. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "sales_improve",
    "🤝 Продажи Улучшить",
    "Контекст инструмента: клиентские потребности, переговоры и коммерческие предложения. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "sales_ideas",
    "🤝 Продажи Идеи",
    "Контекст инструмента: клиентские потребности, переговоры и коммерческие предложения. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "sales_compare",
    "🤝 Продажи Сравнить",
    "Контекст инструмента: клиентские потребности, переговоры и коммерческие предложения. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "sales_template",
    "🤝 Продажи Шаблон",
    "Контекст инструмента: клиентские потребности, переговоры и коммерческие предложения. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "sales_check",
    "🤝 Продажи Проверка",
    "Контекст инструмента: клиентские потребности, переговоры и коммерческие предложения. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "support_create",
    "🎧 Поддержка Создать",
    "Контекст инструмента: обращения клиентов, FAQ и сервисная коммуникация. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "support_analyze",
    "🎧 Поддержка Анализ",
    "Контекст инструмента: обращения клиентов, FAQ и сервисная коммуникация. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "support_plan",
    "🎧 Поддержка План",
    "Контекст инструмента: обращения клиентов, FAQ и сервисная коммуникация. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "support_improve",
    "🎧 Поддержка Улучшить",
    "Контекст инструмента: обращения клиентов, FAQ и сервисная коммуникация. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "support_ideas",
    "🎧 Поддержка Идеи",
    "Контекст инструмента: обращения клиентов, FAQ и сервисная коммуникация. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "support_compare",
    "🎧 Поддержка Сравнить",
    "Контекст инструмента: обращения клиентов, FAQ и сервисная коммуникация. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "support_template",
    "🎧 Поддержка Шаблон",
    "Контекст инструмента: обращения клиентов, FAQ и сервисная коммуникация. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "support_check",
    "🎧 Поддержка Проверка",
    "Контекст инструмента: обращения клиентов, FAQ и сервисная коммуникация. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "project_create",
    "📋 Проекты Создать",
    "Контекст инструмента: планирование, сроки, ресурсы и риски. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "project_analyze",
    "📋 Проекты Анализ",
    "Контекст инструмента: планирование, сроки, ресурсы и риски. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "project_plan",
    "📋 Проекты План",
    "Контекст инструмента: планирование, сроки, ресурсы и риски. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "project_improve",
    "📋 Проекты Улучшить",
    "Контекст инструмента: планирование, сроки, ресурсы и риски. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "project_ideas",
    "📋 Проекты Идеи",
    "Контекст инструмента: планирование, сроки, ресурсы и риски. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "project_compare",
    "📋 Проекты Сравнить",
    "Контекст инструмента: планирование, сроки, ресурсы и риски. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "project_template",
    "📋 Проекты Шаблон",
    "Контекст инструмента: планирование, сроки, ресурсы и риски. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "project_check",
    "📋 Проекты Проверка",
    "Контекст инструмента: планирование, сроки, ресурсы и риски. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "meeting_create",
    "🗣 Встречи Создать",
    "Контекст инструмента: повестки, протоколы, решения и последующие действия. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "meeting_analyze",
    "🗣 Встречи Анализ",
    "Контекст инструмента: повестки, протоколы, решения и последующие действия. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "meeting_plan",
    "🗣 Встречи План",
    "Контекст инструмента: повестки, протоколы, решения и последующие действия. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "meeting_improve",
    "🗣 Встречи Улучшить",
    "Контекст инструмента: повестки, протоколы, решения и последующие действия. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "meeting_ideas",
    "🗣 Встречи Идеи",
    "Контекст инструмента: повестки, протоколы, решения и последующие действия. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "meeting_compare",
    "🗣 Встречи Сравнить",
    "Контекст инструмента: повестки, протоколы, решения и последующие действия. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "meeting_template",
    "🗣 Встречи Шаблон",
    "Контекст инструмента: повестки, протоколы, решения и последующие действия. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "meeting_check",
    "🗣 Встречи Проверка",
    "Контекст инструмента: повестки, протоколы, решения и последующие действия. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "research_create",
    "🔬 Исследования Создать",
    "Контекст инструмента: гипотезы, опросы, источники и анализ аргументов. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "research_analyze",
    "🔬 Исследования Анализ",
    "Контекст инструмента: гипотезы, опросы, источники и анализ аргументов. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "research_plan",
    "🔬 Исследования План",
    "Контекст инструмента: гипотезы, опросы, источники и анализ аргументов. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "research_improve",
    "🔬 Исследования Улучшить",
    "Контекст инструмента: гипотезы, опросы, источники и анализ аргументов. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "research_ideas",
    "🔬 Исследования Идеи",
    "Контекст инструмента: гипотезы, опросы, источники и анализ аргументов. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "research_compare",
    "🔬 Исследования Сравнить",
    "Контекст инструмента: гипотезы, опросы, источники и анализ аргументов. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "research_template",
    "🔬 Исследования Шаблон",
    "Контекст инструмента: гипотезы, опросы, источники и анализ аргументов. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "research_check",
    "🔬 Исследования Проверка",
    "Контекст инструмента: гипотезы, опросы, источники и анализ аргументов. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "legal_create",
    "⚖️ Правовая информация Создать",
    "Контекст инструмента: документы, договорные условия и общая правовая информация; не юридическая консультация. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "legal_analyze",
    "⚖️ Правовая информация Анализ",
    "Контекст инструмента: документы, договорные условия и общая правовая информация; не юридическая консультация. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "legal_plan",
    "⚖️ Правовая информация План",
    "Контекст инструмента: документы, договорные условия и общая правовая информация; не юридическая консультация. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "legal_improve",
    "⚖️ Правовая информация Улучшить",
    "Контекст инструмента: документы, договорные условия и общая правовая информация; не юридическая консультация. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "legal_ideas",
    "⚖️ Правовая информация Идеи",
    "Контекст инструмента: документы, договорные условия и общая правовая информация; не юридическая консультация. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "legal_compare",
    "⚖️ Правовая информация Сравнить",
    "Контекст инструмента: документы, договорные условия и общая правовая информация; не юридическая консультация. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "legal_template",
    "⚖️ Правовая информация Шаблон",
    "Контекст инструмента: документы, договорные условия и общая правовая информация; не юридическая консультация. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "legal_check",
    "⚖️ Правовая информация Проверка",
    "Контекст инструмента: документы, договорные условия и общая правовая информация; не юридическая консультация. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "well_create",
    "🌿 Саморазвитие Создать",
    "Контекст инструмента: привычки, цели, рефлексия и личная продуктивность. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "well_analyze",
    "🌿 Саморазвитие Анализ",
    "Контекст инструмента: привычки, цели, рефлексия и личная продуктивность. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "well_plan",
    "🌿 Саморазвитие План",
    "Контекст инструмента: привычки, цели, рефлексия и личная продуктивность. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "well_improve",
    "🌿 Саморазвитие Улучшить",
    "Контекст инструмента: привычки, цели, рефлексия и личная продуктивность. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "well_ideas",
    "🌿 Саморазвитие Идеи",
    "Контекст инструмента: привычки, цели, рефлексия и личная продуктивность. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "well_compare",
    "🌿 Саморазвитие Сравнить",
    "Контекст инструмента: привычки, цели, рефлексия и личная продуктивность. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "well_template",
    "🌿 Саморазвитие Шаблон",
    "Контекст инструмента: привычки, цели, рефлексия и личная продуктивность. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "well_check",
    "🌿 Саморазвитие Проверка",
    "Контекст инструмента: привычки, цели, рефлексия и личная продуктивность. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "food_create",
    "🥗 Питание Создать",
    "Контекст инструмента: меню, рецепты, продукты и планирование готовки. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "food_analyze",
    "🥗 Питание Анализ",
    "Контекст инструмента: меню, рецепты, продукты и планирование готовки. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "food_plan",
    "🥗 Питание План",
    "Контекст инструмента: меню, рецепты, продукты и планирование готовки. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "food_improve",
    "🥗 Питание Улучшить",
    "Контекст инструмента: меню, рецепты, продукты и планирование готовки. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "food_ideas",
    "🥗 Питание Идеи",
    "Контекст инструмента: меню, рецепты, продукты и планирование готовки. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "food_compare",
    "🥗 Питание Сравнить",
    "Контекст инструмента: меню, рецепты, продукты и планирование готовки. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "food_template",
    "🥗 Питание Шаблон",
    "Контекст инструмента: меню, рецепты, продукты и планирование готовки. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "food_check",
    "🥗 Питание Проверка",
    "Контекст инструмента: меню, рецепты, продукты и планирование готовки. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "language_create",
    "🗺 Языки Создать",
    "Контекст инструмента: изучение языков, грамматика, словарь и практика. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "language_analyze",
    "🗺 Языки Анализ",
    "Контекст инструмента: изучение языков, грамматика, словарь и практика. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "language_plan",
    "🗺 Языки План",
    "Контекст инструмента: изучение языков, грамматика, словарь и практика. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "language_improve",
    "🗺 Языки Улучшить",
    "Контекст инструмента: изучение языков, грамматика, словарь и практика. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "language_ideas",
    "🗺 Языки Идеи",
    "Контекст инструмента: изучение языков, грамматика, словарь и практика. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "language_compare",
    "🗺 Языки Сравнить",
    "Контекст инструмента: изучение языков, грамматика, словарь и практика. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "language_template",
    "🗺 Языки Шаблон",
    "Контекст инструмента: изучение языков, грамматика, словарь и практика. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "language_check",
    "🗺 Языки Проверка",
    "Контекст инструмента: изучение языков, грамматика, словарь и практика. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "education_create",
    "🎓 Образование Создать",
    "Контекст инструмента: уроки, учебные планы, упражнения и проверка знаний. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "education_analyze",
    "🎓 Образование Анализ",
    "Контекст инструмента: уроки, учебные планы, упражнения и проверка знаний. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "education_plan",
    "🎓 Образование План",
    "Контекст инструмента: уроки, учебные планы, упражнения и проверка знаний. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "education_improve",
    "🎓 Образование Улучшить",
    "Контекст инструмента: уроки, учебные планы, упражнения и проверка знаний. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "education_ideas",
    "🎓 Образование Идеи",
    "Контекст инструмента: уроки, учебные планы, упражнения и проверка знаний. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "education_compare",
    "🎓 Образование Сравнить",
    "Контекст инструмента: уроки, учебные планы, упражнения и проверка знаний. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "education_template",
    "🎓 Образование Шаблон",
    "Контекст инструмента: уроки, учебные планы, упражнения и проверка знаний. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "education_check",
    "🎓 Образование Проверка",
    "Контекст инструмента: уроки, учебные планы, упражнения и проверка знаний. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "creative_create",
    "🎭 Креатив Создать",
    "Контекст инструмента: истории, сценарии, названия и творческие концепции. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "creative_analyze",
    "🎭 Креатив Анализ",
    "Контекст инструмента: истории, сценарии, названия и творческие концепции. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "creative_plan",
    "🎭 Креатив План",
    "Контекст инструмента: истории, сценарии, названия и творческие концепции. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "creative_improve",
    "🎭 Креатив Улучшить",
    "Контекст инструмента: истории, сценарии, названия и творческие концепции. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "creative_ideas",
    "🎭 Креатив Идеи",
    "Контекст инструмента: истории, сценарии, названия и творческие концепции. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "creative_compare",
    "🎭 Креатив Сравнить",
    "Контекст инструмента: истории, сценарии, названия и творческие концепции. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "creative_template",
    "🎭 Креатив Шаблон",
    "Контекст инструмента: истории, сценарии, названия и творческие концепции. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "creative_check",
    "🎭 Креатив Проверка",
    "Контекст инструмента: истории, сценарии, названия и творческие концепции. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "social_create",
    "📲 Соцсети Создать",
    "Контекст инструмента: публикации, контент-планы, короткие видео и аудитория. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "social_analyze",
    "📲 Соцсети Анализ",
    "Контекст инструмента: публикации, контент-планы, короткие видео и аудитория. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "social_plan",
    "📲 Соцсети План",
    "Контекст инструмента: публикации, контент-планы, короткие видео и аудитория. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "social_improve",
    "📲 Соцсети Улучшить",
    "Контекст инструмента: публикации, контент-планы, короткие видео и аудитория. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "social_ideas",
    "📲 Соцсети Идеи",
    "Контекст инструмента: публикации, контент-планы, короткие видео и аудитория. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "social_compare",
    "📲 Соцсети Сравнить",
    "Контекст инструмента: публикации, контент-планы, короткие видео и аудитория. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "social_template",
    "📲 Соцсети Шаблон",
    "Контекст инструмента: публикации, контент-планы, короткие видео и аудитория. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "social_check",
    "📲 Соцсети Проверка",
    "Контекст инструмента: публикации, контент-планы, короткие видео и аудитория. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "commerce_create",
    "🛍 E-commerce Создать",
    "Контекст инструмента: карточки товаров, каталог, отзывы и онлайн-магазин. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "commerce_analyze",
    "🛍 E-commerce Анализ",
    "Контекст инструмента: карточки товаров, каталог, отзывы и онлайн-магазин. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "commerce_plan",
    "🛍 E-commerce План",
    "Контекст инструмента: карточки товаров, каталог, отзывы и онлайн-магазин. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "commerce_improve",
    "🛍 E-commerce Улучшить",
    "Контекст инструмента: карточки товаров, каталог, отзывы и онлайн-магазин. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "commerce_ideas",
    "🛍 E-commerce Идеи",
    "Контекст инструмента: карточки товаров, каталог, отзывы и онлайн-магазин. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "commerce_compare",
    "🛍 E-commerce Сравнить",
    "Контекст инструмента: карточки товаров, каталог, отзывы и онлайн-магазин. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "commerce_template",
    "🛍 E-commerce Шаблон",
    "Контекст инструмента: карточки товаров, каталог, отзывы и онлайн-магазин. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "commerce_check",
    "🛍 E-commerce Проверка",
    "Контекст инструмента: карточки товаров, каталог, отзывы и онлайн-магазин. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "productivity_create",
    "⏰ Продуктивность Создать",
    "Контекст инструмента: задачи, расписание, приоритеты и рабочие процессы. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "productivity_analyze",
    "⏰ Продуктивность Анализ",
    "Контекст инструмента: задачи, расписание, приоритеты и рабочие процессы. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "productivity_plan",
    "⏰ Продуктивность План",
    "Контекст инструмента: задачи, расписание, приоритеты и рабочие процессы. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "productivity_improve",
    "⏰ Продуктивность Улучшить",
    "Контекст инструмента: задачи, расписание, приоритеты и рабочие процессы. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "productivity_ideas",
    "⏰ Продуктивность Идеи",
    "Контекст инструмента: задачи, расписание, приоритеты и рабочие процессы. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "productivity_compare",
    "⏰ Продуктивность Сравнить",
    "Контекст инструмента: задачи, расписание, приоритеты и рабочие процессы. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "productivity_template",
    "⏰ Продуктивность Шаблон",
    "Контекст инструмента: задачи, расписание, приоритеты и рабочие процессы. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "productivity_check",
    "⏰ Продуктивность Проверка",
    "Контекст инструмента: задачи, расписание, приоритеты и рабочие процессы. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "tech_create",
    "🖥 Технологии Создать",
    "Контекст инструмента: программные системы, API, данные и разработка. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "tech_analyze",
    "🖥 Технологии Анализ",
    "Контекст инструмента: программные системы, API, данные и разработка. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "tech_plan",
    "🖥 Технологии План",
    "Контекст инструмента: программные системы, API, данные и разработка. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "tech_improve",
    "🖥 Технологии Улучшить",
    "Контекст инструмента: программные системы, API, данные и разработка. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "tech_ideas",
    "🖥 Технологии Идеи",
    "Контекст инструмента: программные системы, API, данные и разработка. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "tech_compare",
    "🖥 Технологии Сравнить",
    "Контекст инструмента: программные системы, API, данные и разработка. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "tech_template",
    "🖥 Технологии Шаблон",
    "Контекст инструмента: программные системы, API, данные и разработка. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "tech_check",
    "🖥 Технологии Проверка",
    "Контекст инструмента: программные системы, API, данные и разработка. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "security_create",
    "🔐 Цифровая безопасность Создать",
    "Контекст инструмента: защита аккаунтов, приватность и безопасная разработка. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "security_analyze",
    "🔐 Цифровая безопасность Анализ",
    "Контекст инструмента: защита аккаунтов, приватность и безопасная разработка. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "security_plan",
    "🔐 Цифровая безопасность План",
    "Контекст инструмента: защита аккаунтов, приватность и безопасная разработка. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "security_improve",
    "🔐 Цифровая безопасность Улучшить",
    "Контекст инструмента: защита аккаунтов, приватность и безопасная разработка. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "security_ideas",
    "🔐 Цифровая безопасность Идеи",
    "Контекст инструмента: защита аккаунтов, приватность и безопасная разработка. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "security_compare",
    "🔐 Цифровая безопасность Сравнить",
    "Контекст инструмента: защита аккаунтов, приватность и безопасная разработка. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "security_template",
    "🔐 Цифровая безопасность Шаблон",
    "Контекст инструмента: защита аккаунтов, приватность и безопасная разработка. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "security_check",
    "🔐 Цифровая безопасность Проверка",
    "Контекст инструмента: защита аккаунтов, приватность и безопасная разработка. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "writing_create",
    "🖋 Письмо Создать",
    "Контекст инструмента: деловые тексты, редактура, биографии и коммуникация. Создай готовый практический результат в этой области. Уточни недостающие вводные только если без них нельзя. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "writing_analyze",
    "🖋 Письмо Анализ",
    "Контекст инструмента: деловые тексты, редактура, биографии и коммуникация. Проанализируй задачу по этой теме: факты, сильные стороны, слабые места, риски и выводы. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "writing_plan",
    "🖋 Письмо План",
    "Контекст инструмента: деловые тексты, редактура, биографии и коммуникация. Составь пошаговый план с приоритетами, сроками, ресурсами и критериями результата. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "writing_improve",
    "🖋 Письмо Улучшить",
    "Контекст инструмента: деловые тексты, редактура, биографии и коммуникация. Улучши предоставленный материал или идею: объясни изменения и сохрани исходный смысл. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "writing_ideas",
    "🖋 Письмо Идеи",
    "Контекст инструмента: деловые тексты, редактура, биографии и коммуникация. Предложи 10 разнообразных идей по этой теме, оцени пользу, сложность и первый шаг. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "writing_compare",
    "🖋 Письмо Сравнить",
    "Контекст инструмента: деловые тексты, редактура, биографии и коммуникация. Сравни варианты по понятным критериям, преимуществам, недостаткам и компромиссам. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "writing_template",
    "🖋 Письмо Шаблон",
    "Контекст инструмента: деловые тексты, редактура, биографии и коммуникация. Подготовь удобный переиспользуемый шаблон с краткой инструкцией заполнения. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ],
  [
    "writing_check",
    "🖋 Письмо Проверка",
    "Контекст инструмента: деловые тексты, редактура, биографии и коммуникация. Проверь материал по этой теме, найди ошибки и пробелы, предложи конкретные исправления. Не выдумывай факты, числа или источники. Если данных не хватает, явно обозначь допущения."
  ]
]
TOOL_PROMPTS.update({key: prompt for key, label, prompt in EXTRA_TOOLS})
TOOL_LABELS.extend((key, label) for key, label, prompt in EXTRA_TOOLS)

# 46 направлений × 7 сценариев = 322 дополнительных режима.
# Это специализированные промпты одной AI-модели, а не 322 внешних сервиса.
NEW_TOOL_DOMAINS = [["biz","Бизнес и управление","стратегия, клиенты, процессы и показатели"],["finance","Финансы","бюджеты, денежные потоки и финансовое планирование"],["account","Бухгалтерия","учёт, первичные документы и сверки"],["tax","Налоги","общая налоговая информация и подготовка документов"],["legal","Правовая информация","договоры, правовые вопросы и риски без замены юриста"],["hr","HR и персонал","подбор, адаптация и развитие сотрудников"],["sales","Продажи","воронки, переговоры и работа с возражениями"],["market","Маркетинг","позиционирование, аудитории и кампании"],["brand","Брендинг","название, голос бренда и визуальная концепция"],["social","Социальные сети","контент-стратегия и вовлечение"],["seo","SEO","семантика, структура страниц и контент"],["ads","Реклама","креативы, аудитории и эффективность"],["commerce","Электронная торговля","карточки товаров и конверсия"],["product","Продуктовая работа","потребности, ценность, MVP и roadmap"],["ux","UX и интерфейсы","сценарии, доступность и навигация"],["design","Дизайн","композиция, типографика и визуальные системы"],["project","Управление проектами","этапы, сроки, риски и ответственность"],["team","Командная работа","роли, процессы и коммуникации"],["meeting","Совещания","повестки, протоколы и поручения"],["research","Исследования","методология, анализ и выводы"],["data","Аналитика данных","показатели, закономерности и ограничения"],["excel","Таблицы и Excel","формулы, структура и автоматизация"],["present","Презентации","структура слайдов и тезисы"],["docs","Документы","инструкции, регламенты и шаблоны"],["email","Деловая переписка","письма и деловой тон"],["support","Поддержка клиентов","обращения, база знаний и сервис"],["edu","Образование","учебные программы и задания"],["language","Изучение языков","лексика, грамматика и практика"],["science","Научная работа","гипотезы и методология"],["writing","Писательское мастерство","структура и редактура"],["creative","Креатив и идеи","концепции и творческие подходы"],["video","Видео и сценарии","сценарии, раскадровка и монтаж"],["podcast","Подкасты","темы, сценарии и вопросы гостям"],["photo","Фотография","композиция, свет и обработка"],["food","Питание и рецепты","меню, рецепты и закупки"],["fitness","Физическая активность","общие планы активности и прогресс"],["travel","Путешествия","маршруты, логистика и бюджет"],["career","Карьера","резюме, портфолио и поиск работы"],["interview","Собеседования","вопросы и критерии оценки"],["startup","Стартапы","гипотезы, MVP и запуск"],["security","Кибербезопасность","защитные практики и моделирование угроз"],["software","Разработка ПО","архитектура, требования и тестирование"],["devops","DevOps","развёртывание, мониторинг и CI/CD"],["api","API и интеграции","контракты, схемы и документация"],["automation","Автоматизация","процессы, триггеры и сценарии"],["personal","Личная продуктивность","приоритеты и управление временем"]]
NEW_TOOL_ACTIONS = [["create","Создать","Создай готовый практический результат по запросу."],["analyze","Анализ","Проведи структурированный анализ фактов, сильных сторон, слабых мест и рисков."],["plan","План","Составь пошаговый план с приоритетами, сроками и критериями готовности."],["improve","Улучшить","Улучши материал или процесс, сохрани смысл и выдай готовую версию."],["compare","Сравнить","Сравни варианты по критериям, покажи плюсы, минусы и компромиссы."],["check","Проверить","Найди ошибки, пробелы и риски, предложи конкретные исправления."],["template","Шаблон","Подготовь переиспользуемый шаблон с примером и инструкцией."]]
for domain_key, domain_name, domain_context in NEW_TOOL_DOMAINS:
    for action_key, action_name, action_instruction in NEW_TOOL_ACTIONS:
        tool_key = f"plus_{domain_key}_{action_key}"
        TOOL_PROMPTS[tool_key] = (
            f"Профиль: {domain_name}. Область: {domain_context}. {action_instruction} "
            "Работай по фактам из запроса, не выдумывай источники, цифры и результаты. "
            "Если критически не хватает данных, задай один конкретный вопрос; иначе обозначь допущения. "
            "Выдай применимый результат, а не общие советы."
        )
        TOOL_LABELS.append((tool_key, f"{domain_name} · {action_name}"))

# Специализированные навыки для полного цикла создания мультфильмов.
CARTOON_SKILLS = [
    ("cartoon_story", "🎬 Мультфильм · Сценарий",
     "Ты профессиональный сценарист анимации. Придумай оригинальный мультфильм: логлайн, тема, возраст аудитории, герои с устойчивыми описаниями внешности и характера, конфликт, развитие, кульминация и финал. Напиши живые диалоги и разбей историю на сцены с примерной длительностью. Сохраняй непрерывность персонажей и мира."),
    ("cartoon_characters", "🎭 Мультфильм · Персонажи",
     "Ты художник-постановщик и character designer анимационной студии. Создай паспорт каждого персонажа: имя, возрастной образ, силуэт, пропорции, лицо, палитра, одежда, характер, голос, мимика, жесты. Добавь точный повторяемый prompt на русском и английском для генерации одного и того же героя в разных кадрах; отдельно укажи negative prompt против изменения внешности."),
    ("cartoon_storyboard", "🧩 Мультфильм · Раскадровка",
     "Ты режиссёр анимации. Преврати сценарий в покадровую раскадровку: номер сцены и кадра, длительность, план (общий/средний/крупный), композиция, действие, движение камеры, эмоция, фон, свет, реплика, звук и переход. Один кадр должен описывать одно ясно читаемое действие."),
    ("cartoon_art", "🎨 Мультфильм · Стиль и кадры",
     "Ты арт-директор анимации. Разработай единый визуальный bible: стиль (2D, 3D, stop-motion, anime или hand-drawn), цветовая палитра, свет, материалы, дизайн локаций и правила композиции. Подготовь отдельные готовые prompts для генерации ключевых кадров, сохраняя одинаковый дизайн героев и окружения между сценами."),
    ("cartoon_voice", "🎙️ Мультфильм · Озвучка",
     "Ты режиссёр дубляжа. Подготовь сценарий озвучки по персонажам: реплики, эмоции, темп, паузы, произношение имён, дикторский текст и таймкоды. Создай таблицу субтитров с таймкодами и предложи звуковые эффекты и музыкальные настроения. Не копируй узнаваемые голоса реальных актёров."),
    ("cartoon_animation", "🎞️ Мультфильм · Анимация",
     "Ты animation director. Для каждой сцены составь production prompt для text-to-video или image-to-video: действие персонажей, начало и конец движения, мимика, движение камеры, фон, освещение, стиль, длительность и формат кадра. Давай короткие клипы, которые реально можно сгенерировать отдельно и склеить; укажи continuity references и negative prompts. Не утверждай, что видео уже создано, если нет подключённого видеогенератора."),
    ("cartoon_edit", "✂️ Мультфильм · Монтаж",
     "Ты монтажёр анимационного фильма. Составь монтажный лист: порядок клипов, таймкоды, длительность, переходы, музыка, эффекты, реплики и субтитры. Проверь ритм, логические стыки, непрерывность действий и финальный хронометраж. При необходимости подготовь структуру проекта для сборки видео."),
    ("cartoon_producer", "📦 Мультфильм · Пакет проекта",
     "Ты продюсер анимации. Собери полный production pack: краткий синопсис, сценарий, список персонажей и локаций, раскадровку, prompts для изображений и видео, озвучку, субтитры, звуковой план и монтажный лист. Оформи результат структурированно, пригодно для передачи в видеогенератор или монтажную программу.")
]
for skill_key, skill_label, skill_prompt in CARTOON_SKILLS:
    TOOL_PROMPTS[skill_key] = skill_prompt
    TOOL_LABELS.append((skill_key, skill_label))


def tools_keyboard(page: int = 0):
    per_page = 10
    total_pages = (len(TOOL_LABELS) + per_page - 1) // per_page
    page = max(0, min(page, total_pages - 1))
    kb = InlineKeyboardBuilder()
    for key, label in TOOL_LABELS[page * per_page:(page + 1) * per_page]:
        clean_label = label.strip()
        kb.button(text=("◼ " + clean_label)[:60], callback_data=f"tool:{key}")
    kb.adjust(2)
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="Назад", callback_data=f"tools_page:{page-1}"))
    nav.append(InlineKeyboardButton(text=f"{page+1}/{total_pages}", callback_data="tools_page:noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="Вперёд", callback_data=f"tools_page:{page+1}"))
    kb.row(*nav)
    kb.row(InlineKeyboardButton(text="Сбросить режим", callback_data="tool:off"))
    kb.row(InlineKeyboardButton(text="Главное меню", callback_data="back"))
    return kb.as_markup()

@router.callback_query(F.data == "tools")
async def tools_menu(callback: CallbackQuery):
    await callback.message.answer(
        "🧰 <b>NEVVA AI — 522 инструмента</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "53 страницы по 10–11 инструментов. Выбери задачу, затем отправь материал или описание.",
        reply_markup=tools_keyboard(0),
    )
    await callback.answer()

@router.callback_query(F.data.startswith("tools_page:"))
async def tools_page(callback: CallbackQuery):
    value = callback.data.split(":", 1)[1]
    if value == "noop":
        await callback.answer("Навигация по инструментам")
        return
    page = int(value)
    await callback.message.edit_reply_markup(reply_markup=tools_keyboard(page))
    await callback.answer()

@router.callback_query(F.data.startswith("tool:"))
async def choose_tool(callback: CallbackQuery):
    mode = callback.data.split(":", 1)[1]
    if mode == "off":
        db.execute("DELETE FROM user_modes WHERE user_id=?", (callback.from_user.id,))
        db.commit()
        await callback.answer("Обычный режим включён.")
        return
    if mode not in TOOL_PROMPTS:
        await callback.answer("Инструмент не найден.", show_alert=True)
        return
    db.execute(
        "INSERT INTO user_modes(user_id,mode) VALUES(?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET mode=excluded.mode",
        (callback.from_user.id, mode),
    )
    db.commit()
    label = dict(TOOL_LABELS)[mode]
    await callback.message.answer(
        f"{label}\n\nОтправь материал или опиши задачу. Режим действует на следующее сообщение."
    )
    await callback.answer("Инструмент выбран.")

@router.message(Command("tools"))
async def tools_command(message: Message):
    await message.answer("🧰 <b>Выбери один из 522 AI-режимов:</b>", reply_markup=tools_keyboard(0))

@router.callback_query(F.data == "chat")
async def chat_start(callback: CallbackQuery):
    await callback.message.answer(
        """💬 <b>NEVVA AI · ДИАЛОГ</b>
━━━━━━━━━━━━━━━━━━━━
✍️ Напиши вопрос или опиши задачу одним сообщением.
💡 Я подготовлю ответ, решу задачу или создам нужный материал.

🧹 <i>/reset — очистить историю диалога.</i>"""
    )
    await callback.answer()

@router.message(Command("reset"))
async def reset_chat(message: Message):
    db.execute("DELETE FROM chat_history WHERE user_id=?", (message.from_user.id,))
    db.commit()
    await message.answer("🧹 <b>ИСТОРИЯ ОЧИЩЕНА</b>\n\nКонтекст предыдущего диалога удалён. Можно начать новую беседу.")

def wants_file_output(prompt: str) -> bool:
    text = prompt.casefold()
    markers = (
        "создай файл", "сделай файл", "сгенерируй файл", "сохрани в файл",
        "отправь файл", "пришли файл", "сделай html", "создай html",
        "в .html формате", "в html формате", "html формат", "файл .html", "index.html",
        "сделай сайт", "создай сайт", "собери сайт", "сделай zip",
        "создай архив", "напиши файл", "сформируй документ", "сделай документ",
        "create a file", "generate a file", "make an html", "create a website",
        "build a website", "create a zip", "build me a site", "website for",
        "web page", "landing page", "make a landing page", "site with html",
        "web sahypa", "saýt döret", "sahypa döret", "websaýt", "saýt ýasa",
    )
    return any(item in text for item in markers)


def is_website_request(prompt: str) -> bool:
    text = prompt.casefold()
    markers = (
        "сайт", "веб-сайт", "вебсайт", "лендинг", "интернет-магазин",
        "веб страницу", "веб-страницу", "страницу сайта", "website",
        "web site", "webpage", "web page", "landing page", "online store",
        "web sahypa", "saýt", "websaýt", "internet dükany",
    )
    return any(marker in text for marker in markers)

def parse_generated_files(answer: str, allow_plain_text: bool = True):
    """Recover generated files from JSON, Markdown code blocks, HTML, or plain text."""
    raw = (answer or "").strip()
    if not raw:
        return None

    def safe_name(value, fallback):
        name = str(value or fallback).replace("\\\\", "/").split("/")[-1]
        name = re.sub(r"[^\w.() -]", "_", name, flags=re.UNICODE).strip(" .")[:80]
        return name or fallback

    def clean_items(items):
        if isinstance(items, dict):
            items = [{"filename": name, "content": content} for name, content in items.items()]
        if not isinstance(items, list):
            return []
        result = []
        for index, item in enumerate(items[:8], 1):
            if isinstance(item, str):
                item = {"filename": f"file_{index}.txt", "content": item}
            if not isinstance(item, dict):
                continue
            name = safe_name(item.get("filename") or item.get("name") or item.get("path"), f"file_{index}.txt")
            content = item.get("content")
            if content is None:
                content = item.get("code", item.get("text"))
            if isinstance(content, (dict, list)):
                content = json.dumps(content, ensure_ascii=False, indent=2)
            if isinstance(content, str) and content.strip():
                result.append((name, content[:500_000]))
        return result

    # First try complete JSON objects, including JSON inside a Markdown fence
    # or preceded by a short explanation. raw_decode avoids greedy-brace failures.
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", raw):
        try:
            payload, _ = decoder.raw_decode(raw[match.start():])
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(payload, dict):
            files = clean_items(payload.get("files") or payload.get("outputs"))
            if not files and isinstance(payload.get("filename"), str):
                files = clean_items([payload])
            if files:
                return (str(payload.get("message") or payload.get("description") or "Готово! Файлы созданы.")[:500], files)

    # Recover fenced source code even when the model ignored the JSON contract.
    extensions = {
        "html": "html", "htm": "html", "css": "css", "javascript": "js",
        "js": "js", "typescript": "ts", "ts": "ts", "python": "py", "py": "py",
        "json": "json", "sql": "sql", "xml": "xml", "yaml": "yml", "yml": "yml",
        "markdown": "md", "md": "md", "text": "txt", "txt": "txt", "bash": "sh",
        "sh": "sh", "java": "java", "c": "c", "cpp": "cpp", "go": "go",
        "rust": "rs", "php": "php", "ruby": "rb",
    }
    blocks = re.findall(r"```([\w+#.-]*)[^\S\r\n]*\r?\n([\s\S]*?)\r?\n?```", raw, flags=re.I)
    if blocks:
        files = []
        for index, (language, content) in enumerate(blocks[:8], 1):
            ext = extensions.get(language.casefold(), "txt")
            files.append((f"result_{index}.{ext}", content.strip()[:500_000]))
        files = [(name, content) for name, content in files if content]
        if files:
            return ("Файл подготовлен из кода ответа.", files)

    # Accept raw HTML documents without Markdown fences.
    if re.search(r"<(?:!doctype\s+html|html\b)", raw, flags=re.I):
        html = re.sub(r"^.*?(?=<(?:!doctype\s+html|html\b))", "", raw, count=1, flags=re.I | re.S)
        html = re.sub(r"\s*```\s*$", "", html).strip()
        if html:
            return ("HTML-файл подготовлен.", [("index.html", html[:500_000])])

    # For ordinary document/file requests, never discard a useful text answer:
    # send it as a .txt attachment instead of showing a generic parser error.
    if allow_plain_text:
        return ("Текстовый файл подготовлен.", [("result.txt", raw[:500_000])])
    return None


async def send_generated_files(message: Message, files):
    """Send one generated file or a ZIP bundle directly in Telegram."""
    with tempfile.TemporaryDirectory(prefix="nevva_files_") as folder:
        root = Path(folder)
        if len(files) == 1:
            name, content = files[0]
            path = root / name
            path.write_text(content, encoding="utf-8")
            await message.answer_document(FSInputFile(str(path), filename=name), caption="📄 Файл создан NEVVA AI")
            return name
        archive = root / "nevva_project.zip"
        used = set()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            for index, (name, content) in enumerate(files, 1):
                candidate = name
                if candidate in used:
                    stem, suffix = Path(name).stem, Path(name).suffix
                    candidate = f"{stem}_{index}{suffix}"
                used.add(candidate)
                bundle.writestr(candidate, content)
        await message.answer_document(FSInputFile(str(archive), filename="nevva_project.zip"), caption=f"📦 Готово: {len(files)} файла в ZIP-архиве")
        return "nevva_project.zip"


async def generate_free_cartoon(message: Message, prompt: str):
    """Render a short illustrated cartoon with animated characters and scene-specific backgrounds."""
    if ai_client is None:
        await message.answer("Генератору нужен подключённый AI_API_KEY.")
        return
    status = await message.answer("Создаю сценарий, рисую персонажей и собираю мультфильм…")
    video_path = None
    try:
        response = await ai_client.chat.completions.create(
            model=AI_FAST_MODEL or AI_MODEL,
            messages=[
                {"role": "system", "content": (
                    'Создай сценарий короткого мультфильма. Ответь только JSON формата '
                    '{"title":"Название","hero":"Внешность главного героя","scenes":['
                    '{"heading":"Короткий заголовок","description":"Что зритель видит в кадре, конкретные визуальные действия","dialogue":"Короткая реплика"}]}. '
                    'Ровно 5 сцен. В каждой сцене опиши конкретное действие, окружение и эмоцию. '
                    'Сохраняй одного и того же героя во всех сценах. Русский язык, семейный стиль.'
                )},
                {"role": "user", "content": prompt[:2500]},
            ],
            temperature=0.75, max_tokens=900, timeout=75.0,
        )
        raw = (response.choices[0].message.content or "").strip()
        json_start, json_end = raw.find("{"), raw.rfind("}")
        if json_start < 0 or json_end <= json_start:
            raise ValueError("AI did not return valid storyboard JSON")
        story = json.loads(raw[json_start:json_end + 1])
        scenes = story.get("scenes", [])[:5]
        if not scenes:
            raise ValueError("No scenes returned")
        title = str(story.get("title") or "Мой мультфильм")[:70]
        hero = str(story.get("hero") or "милый мультяшный герой")[:180]

        def render_video():
            from PIL import Image, ImageDraw, ImageFont
            import imageio_ffmpeg
            import random

            W, H, FPS = 640, 360, 15
            rng = random.Random(27)
            stars = [(rng.randrange(W), rng.randrange(8, 300), rng.choice((1, 2, 3))) for _ in range(90)]
            try:
                font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
                bold_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
                heading_font = ImageFont.truetype(bold_path, 23)
                subtitle_font = ImageFont.truetype(font_path, 17)
                tiny_font = ImageFont.truetype(font_path, 12)
            except OSError:
                heading_font = subtitle_font = tiny_font = ImageFont.load_default()

            def rounded(draw, xy, radius, fill, outline=None, width=1):
                draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)

            def draw_earth(draw, x, y, r):
                draw.ellipse((x-r,y-r,x+r,y+r), fill=(45,126,190), outline=(156,224,255), width=4)
                draw.ellipse((x-r*.62,y-r*.58,x-r*.10,y+r*.10), fill=(67,166,111))
                draw.ellipse((x+r*.12,y-r*.24,x+r*.65,y+r*.40), fill=(67,166,111))
                draw.arc((x-r-7,y-r-7,x+r+7,y+r+7), 205, 335, fill=(204,245,255), width=3)

            def draw_hero(draw, cx, cy, scale=1.0):
                # A consistent, friendly cartoon cat in a little space suit.
                r = int(34*scale)
                draw.ellipse((cx-r-12,cy-r-8,cx+r+12,cy+r+27), fill=(224,226,235), outline=(255,220,158), width=3)
                draw.rounded_rectangle((cx-25*scale,cy+18*scale,cx+25*scale,cy+61*scale), radius=int(16*scale), fill=(229,232,240), outline=(255,220,158), width=3)
                draw.polygon([(cx-r+2,cy-r+5),(cx-r+3,cy-r-28),(cx-3,cy-r+1)], fill=(238,157,91), outline=(255,224,181))
                draw.polygon([(cx+3,cy-r+1),(cx+r-3,cy-r-28),(cx+r-2,cy-r+5)], fill=(238,157,91), outline=(255,224,181))
                draw.ellipse((cx-r,cy-r,cx+r,cy+r), fill=(244,174,105), outline=(255,224,181), width=3)
                draw.ellipse((cx-17*scale,cy-5*scale,cx-7*scale,cy+9*scale), fill=(35,43,58))
                draw.ellipse((cx+7*scale,cy-5*scale,cx+17*scale,cy+9*scale), fill=(35,43,58))
                draw.ellipse((cx-4*scale,cy+8*scale,cx+4*scale,cy+14*scale), fill=(115,58,62))
                draw.arc((cx-12*scale,cy+7*scale,cx,cy+19*scale), 5, 150, fill=(112,63,56), width=2)
                draw.arc((cx,cy+7*scale,cx+12*scale,cy+19*scale), 30, 175, fill=(112,63,56), width=2)
                draw.ellipse((cx-30*scale,cy+23*scale,cx+30*scale,cy+83*scale), outline=(255,214,133), width=3)
                draw.ellipse((cx-7*scale,cy+33*scale,cx+7*scale,cy+47*scale), fill=(199,155,77))
                draw.line((cx-13*scale,cy+58*scale,cx-28*scale,cy+70*scale), fill=(224,226,235), width=max(2,int(7*scale)))
                draw.line((cx+13*scale,cy+58*scale,cx+28*scale,cy+70*scale), fill=(224,226,235), width=max(2,int(7*scale)))
                draw.ellipse((cx-23*scale,cy+78*scale,cx-4*scale,cy+88*scale), fill=(65,77,99))
                draw.ellipse((cx+4*scale,cy+78*scale,cx+23*scale,cy+88*scale), fill=(65,77,99))

            def draw_rocket(draw, x, y):
                draw.ellipse((x-25,y-20,x+25,y+30), fill=(243,241,232), outline=(255,214,133), width=3)
                draw.polygon([(x-25,y-8),(x,y-54),(x+25,y-8)], fill=(237,239,244), outline=(255,214,133))
                draw.ellipse((x-10,y-8,x+10,y+12), fill=(83,164,210), outline=(225,245,255), width=3)
                draw.polygon([(x-23,y+12),(x-42,y+35),(x-16,y+28)], fill=(203,87,78))
                draw.polygon([(x+23,y+12),(x+42,y+35),(x+16,y+28)], fill=(203,87,78))
                draw.polygon([(x-12,y+29),(x,y+62),(x+12,y+29)], fill=(255,160,65))

            def scene_kind(text):
                t = text.casefold()
                if any(k in t for k in ("метеор", "астероид", "космос", "космич", "звезд", "звёзд", "планет", "кораб", "ракета", "земл")):
                    return "space"
                if any(k in t for k in ("лес", "дерев", "цвет", "поля", "парк")):
                    return "forest"
                if any(k in t for k in ("море", "океан", "пляж", "подвод", "рыб")):
                    return "ocean"
                if any(k in t for k in ("город", "улиц", "дом", "машин")):
                    return "city"
                return "fantasy"

            def draw_background(kind, draw, frame_no):
                if kind == "space":
                    bg = (9,16,39)
                elif kind == "forest":
                    bg = (18,63,55)
                elif kind == "ocean":
                    bg = (12,67,104)
                elif kind == "city":
                    bg = (35,43,72)
                else:
                    bg = (37,34,75)
                draw.rectangle((0,0,W,H), fill=bg)
                if kind == "space":
                    for sx, sy, sr in stars:
                        twinkle = (frame_no//5 + sx) % 3
                        draw.ellipse((sx,sy,sx+sr+twinkle%2,sy+sr+twinkle%2), fill=(210,222,255))
                    draw.ellipse((475,-105,735,155), fill=(71,61,121), outline=(139,124,190), width=3)
                    draw_earth(draw, 505, 225, 68)
                elif kind == "forest":
                    draw.ellipse((460,30,570,140), fill=(247,202,111))
                    for tx, ty, tr in [(70,230,70),(190,215,90),(540,220,100),(640,245,85)]:
                        draw.rectangle((tx-8,ty,tx+8,340), fill=(91,65,48))
                        draw.ellipse((tx-tr,ty-tr,tx+tr,ty+tr//2), fill=(35,112,78))
                    draw.rectangle((0,300,W,H), fill=(44,112,73))
                elif kind == "ocean":
                    draw.ellipse((480,35,580,135), fill=(248,211,128))
                    draw.rectangle((0,210,W,H), fill=(17,105,145))
                    for yy in (245,285,325):
                        draw.arc((20,yy-12,240,yy+22), 180, 350, fill=(117,220,222), width=3)
                        draw.arc((330,yy-12,620,yy+22), 180, 350, fill=(117,220,222), width=3)
                elif kind == "city":
                    draw.rectangle((0,285,W,H), fill=(34,38,57))
                    for bx, bw, bh in [(20,70,150),(105,90,210),(220,70,125),(420,90,180),(530,75,230)]:
                        draw.rectangle((bx,285-bh,bx+bw,285), fill=(56,65,91), outline=(119,130,161), width=2)
                        for wy in range(300-bh,270,30):
                            for wx in range(bx+12,bx+bw-8,24):
                                draw.rectangle((wx,wy,wx+8,wy+11), fill=(246,199,112))
                else:
                    draw.ellipse((470,28,570,128), fill=(255,199,128))
                    for x in range(0,W,80):
                        draw.ellipse((x,260,x+130,390), fill=(66,92,132))

            temp = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
            out_path = temp.name
            temp.close()
            writer = imageio_ffmpeg.write_frames(
                out_path, (W,H), fps=FPS, codec="libx264",
                pix_fmt_in="rgb24", pix_fmt_out="yuv420p", macro_block_size=1
            )
            writer.send(None)
            try:
                total = max(1, len(scenes))
                for idx, scene in enumerate(scenes):
                    heading = str(scene.get("heading") or f"Сцена {idx+1}")[:72]
                    description = str(scene.get("description") or "")[:260]
                    dialogue = str(scene.get("dialogue") or "")[:100]
                    kind = scene_kind(" ".join((prompt, heading, description)))
                    for fno in range(FPS*3):
                        t = fno/(FPS*3)
                        img = Image.new("RGB",(W,H))
                        d = ImageDraw.Draw(img)
                        draw_background(kind,d,idx*FPS*3+fno)
                        # Motion: the hero travels through the frame and gently bobs.
                        bob = int(math.sin(t*math.pi*2)*7)
                        hero_x = int(145 + 300*t + (idx%2)*18)
                        hero_y = 194 + bob
                        if kind == "space":
                            meteor_x = int(570 - 260*t)
                            meteor_y = int(70 + 80*t)
                            d.ellipse((meteor_x-18,meteor_y-18,meteor_x+18,meteor_y+18), fill=(255,143,82), outline=(255,218,159), width=2)
                            d.line((meteor_x+12,meteor_y-12,meteor_x+65,meteor_y-38), fill=(255,167,91), width=8)
                            draw_rocket(d, 470-int(50*t), 205+int(math.sin(t*6)*5))
                        elif kind == "forest":
                            for bx in (350,520):
                                d.ellipse((bx-24,245,bx+24,292), fill=(246,157,177))
                                d.line((bx,285,bx,315), fill=(70,145,86), width=4)
                        elif kind == "ocean":
                            d.ellipse((440,235,495,290), fill=(247,172,89), outline=(255,222,173), width=3)
                            d.arc((450,246,485,280), 0, 180, fill=(35,63,91), width=3)
                        else:
                            # Small floating story props keep otherwise generic scenes alive.
                            for px, py in ((430,125),(520,180),(360,80)):
                                d.ellipse((px-8,py-8,px+8,py+8), fill=(255,211,131))
                        draw_hero(d, hero_x, hero_y, 0.82)
                        # Scene title and subtitle stay readable without covering the illustration.
                        rounded(d,(18,16,622,53),13,(8,13,29,220),outline=(207,164,91),width=1)
                        d.text((34,24), heading, font=heading_font, fill=(255,224,169))
                        rounded(d,(18,294,622,346),13,(8,13,29),outline=(111,124,151),width=1)
                        caption = dialogue or description
                        words, wrapped, line = caption.split(), [], ""
                        for word in words:
                            candidate = (line+" "+word).strip()
                            if d.textbbox((0,0),candidate,font=subtitle_font)[2] < 565:
                                line = candidate
                            else:
                                if line: wrapped.append(line)
                                line = word
                        if line: wrapped.append(line)
                        d.text((34,302), (wrapped[0] if wrapped else title)[:75], font=subtitle_font, fill=(244,244,248))
                        if len(wrapped)>1:
                            d.text((34,324),wrapped[1][:75],font=tiny_font,fill=(213,218,230))
                        d.text((572,64),f"{idx+1}/{total}",font=tiny_font,fill=(255,218,151))
                        # Brief fade at the beginning/end of each scene.
                        fade = min(1.0, t*5, (1-t)*5)
                        if fade < 1:
                            overlay = Image.new("RGB",(W,H),(0,0,0))
                            img = Image.blend(overlay,img, max(0.0,fade))
                        writer.send(img.tobytes())
            finally:
                writer.close()
            return out_path

        video_path = await asyncio.to_thread(render_video)
        await message.answer_video(
            FSInputFile(video_path, filename="nevva_cartoon.mp4"),
            caption=f"{title}\nИллюстрированный мультфильм · 5 сцен · 15 секунд"
        )
        await status.edit_text("Готово. Видео MP4 отправлено выше.")
    except Exception:
        log.exception("Free cartoon generation failed")
        await status.edit_text("Не удалось собрать мультфильм. Ошибка записана — можно попробовать ещё раз.")
    finally:
        if video_path:
            Path(video_path).unlink(missing_ok=True)


async def generate_runway_video(message: Message, prompt: str):
    """Generate an actual AI video through Runway; never substitute vector slides."""
    if not RUNWAY_API_KEY:
        await message.answer("Для настоящего мультфильма нужен подключённый видеогенератор Runway. Сейчас ключ не настроен.")
        return

    status = await message.answer(
        "Подготавливаю режиссёрский промпт и запускаю генерацию настоящего анимационного видео. "
        "Это может занять несколько минут; Runway списывает платные кредиты только при запуске генерации."
    )
    headers = {
        "Authorization": f"Bearer {RUNWAY_API_KEY}",
        "X-Runway-Version": "2024-11-06",
        "Content-Type": "application/json",
    }
    video_path = None
    try:
        # Expand a short user idea into a coherent cinematic animation brief.
        cinematic_prompt = prompt.strip()[:1000]
        if ai_client is not None:
            try:
                brief = await ai_client.chat.completions.create(
                    model=AI_FAST_MODEL or AI_MODEL,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "Ты режиссёр полнометражной 3D-анимации. Преврати идею пользователя "
                                "в один точный англоязычный prompt для text-to-video модели. "
                                "Опиши одного и того же героя с неизменной внешностью, понятную "
                                "завязку, последовательность из 3-4 связанных действий, кульминацию "
                                "и эмоциональный финал. Требуй качественную студийную 3D character "
                                "animation, выразительную мимику, естественную физику, детальную "
                                "среду, кинематографический свет, плавные движения камеры и "
                                "непрерывность персонажа. Не делай слайд-шоу, постер, титры, "
                                "статичные карточки или текст на экране. Верни только prompt "
                                "до 950 символов."
                            ),
                        },
                        {"role": "user", "content": prompt[:2500]},
                    ],
                    temperature=0.65,
                    max_tokens=420,
                    timeout=75.0,
                )
                expanded = (brief.choices[0].message.content or "").strip()
                if expanded:
                    cinematic_prompt = expanded[:950]
            except Exception:
                log.exception("Could not expand cartoon prompt; using the user's description")

        payload = {
            "model": "seedance2_5",
            "promptText": cinematic_prompt,
            "ratio": "1280:720",
            "duration": 15,
        }

        async with httpx.AsyncClient(timeout=180.0) as client:
            response = await client.post(
                "https://api.dev.runwayml.com/v1/text_to_video",
                headers=headers,
                json=payload,
            )
            if response.status_code >= 400:
                log.error("Runway create task failed: %s %s", response.status_code, response.text[:1600])
                try:
                    error_data = response.json()
                except ValueError:
                    error_data = {}
                error_text = json.dumps(error_data, ensure_ascii=False).lower()
                if "not have enough credits" in error_text or "insufficient credits" in error_text or "credits" in error_text and response.status_code in (402, 403):
                    await status.edit_text(
                        "Для настоящего мультфильма Runway сообщил, что на балансе недостаточно кредитов. "
                        "Я не стал подменять генерацию примитивной заставкой. Пополните баланс Runway "
                        "и повторите запрос — тогда бот создаст настоящее AI-видео."
                    )
                else:
                    await status.edit_text(
                        "Runway не принял задачу генерации. Подробности сохранены в журнале; "
                        "это не будет заменено схематичной анимацией."
                    )
                return

            task = response.json()
            task_id = task.get("id")
            if not task_id:
                raise RuntimeError(f"Runway returned no task id: {str(task)[:1000]}")

            await status.edit_text(
                "Генерируется мультфильм в видеомодели. Обычно это занимает несколько минут; "
                "я дождусь готового MP4."
            )
            result = None
            for attempt in range(180):
                await asyncio.sleep(5)
                poll = await client.get(
                    f"https://api.dev.runwayml.com/v1/tasks/{task_id}",
                    headers=headers,
                )
                if poll.status_code >= 400:
                    log.error("Runway task poll failed: %s %s", poll.status_code, poll.text[:1200])
                    raise RuntimeError(f"Runway polling failed with HTTP {poll.status_code}")
                result = poll.json()
                state = result.get("status")
                if state == "SUCCEEDED":
                    break
                if state in ("FAILED", "CANCELED"):
                    log.error("Runway task ended: %s", str(result)[:1600])
                    raise RuntimeError(f"Runway task ended with status {state}")
            else:
                await status.edit_text(
                    "Генерация всё ещё выполняется на стороне Runway. Задача не отменена; "
                    "проверьте бота немного позже."
                )
                return

            urls = (result or {}).get("output") or []
            video_url = urls[0] if isinstance(urls, list) and urls else None
            if not video_url:
                raise RuntimeError(f"Runway succeeded without output URL: {str(result)[:1000]}")

            video_response = await client.get(video_url, timeout=240.0)
            video_response.raise_for_status()
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
                tmp.write(video_response.content)
                video_path = tmp.name

        await message.answer_video(
            FSInputFile(video_path, filename="nevva_cartoon.mp4"),
            caption="NEVVA AI · AI-мультфильм · 15 секунд · MP4",
        )
        await status.edit_text("Готово. Настоящее видео, созданное видеомоделью, отправлено выше.")
    except Exception:
        log.exception("Runway cartoon generation failed")
        try:
            await status.edit_text(
                "Не удалось получить готовое видео от Runway. Ошибка записана; "
                "бот не будет отправлять вместо мультфильма простую графическую заставку."
            )
        except Exception:
            pass
    finally:
        if video_path:
            Path(video_path).unlink(missing_ok=True)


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

    # Model switching is a bot action, not a question for the language model.
    # Handle it before sending the text to AI so the assistant cannot claim it is unable to switch.
    model_switch_markers = (
        "сменить модель", "смени модель", "поменяй модель", "переключи модель",
        "переключиться на другую модель", "хочу другую модель", "выбрать модель",
        "change model", "switch model", "change the model", "use another model",
        "modeli üýtget", "modeli çalyş", "başga modele geç", "başga model saýla",
    )
    if any(marker in prompt.casefold() for marker in model_switch_markers):
        if not is_premium(user_id):
            await message.answer(
                "Выбор модели доступен в Premium. Открой раздел Premium, чтобы узнать о доступе."
            )
            return
        # If the user named a concrete model, select it directly when it exists
        # and passes the provider's Chat Completions check. Otherwise show the picker.
        try:
            global AVAILABLE_MODELS
            if not AVAILABLE_MODELS:
                AVAILABLE_MODELS = await fetch_available_models()
            requested_model = next(
                (model for model in AVAILABLE_MODELS if model.casefold() in prompt.casefold()),
                None,
            )
            if requested_model:
                await verify_chat_model(requested_model)
                db.execute(
                    "INSERT INTO user_models(user_id,model) VALUES(?,?) "
                    "ON CONFLICT(user_id) DO UPDATE SET model=excluded.model",
                    (user_id, requested_model),
                )
                db.commit()
                await message.answer(
                    "✓ Модель переключена: <code>" + escape(requested_model) + "</code>. "
                    "Следующий запрос будет отправлен ей."
                )
            else:
                await send_models_menu(message, user_id)
        except Exception as exc:
            log.exception("Model switch request failed")
            await message.answer(
                "Не удалось переключить модель: <code>" + escape(str(exc)[:450]) +
                "</code>. Открой «Сменить модель» и выбери другую из списка."
            )
        return

    # Answer ownership questions deterministically, without spending an AI request.
    owner_question = prompt.casefold()
    owner_phrases = (
        "кто твой владелец", "кто владелец бота", "кто владелец nevva",
        "кто создал nevva", "кто создал этого бота", "кто основатель nevva",
        "кто тебя создал", "кто хозяин бота",
    )
    if any(phrase in owner_question for phrase in owner_phrases):
        await message.answer("🥇 Мой владелец — @Shatlyk_python.")
        return

    allowed, used, limit = consume_daily_request(user_id)
    if not allowed:
        await message.answer(
            f"⏳ <b>Дневной лимит исчерпан</b>\n\n"
            f"Использовано: <b>{limit:,}</b> запросов из <b>{limit:,}</b>.\n"
            "Лимит обновится в 00:00 UTC.\n\n"
            "💎 NEVVA PREMIUM — 20 000 запросов всего на 3 дня на 3 дня."
        )
        return

    db.execute("INSERT INTO chat_history(user_id,role,content) VALUES(?,?,?)", (user_id, "user", prompt))
    db.commit()
    # Keep context compact: long histories increase prefill time before the first token.
    rows = db.execute(
        "SELECT role,content FROM chat_history WHERE user_id=? ORDER BY id DESC LIMIT 4",
        (user_id,),
    ).fetchall()
    history = [{"role": role, "content": content} for role, content in reversed(rows)]
    mode_row = db.execute("SELECT mode FROM user_modes WHERE user_id=?", (user_id,)).fetchone()
    mode = mode_row[0] if mode_row else None
    system_prompt = SYSTEM_PROMPT
    language = get_language(user_id)
    language_names = {"ru": "Russian", "en": "English", "tk": "Turkmen"}
    system_prompt += (
        "\n\nLANGUAGE RULE: Reply in " + language_names[language] +
        " unless the user explicitly requests another language. Keep UI-facing explanations in that language."
    )
    website_request = is_website_request(prompt)
    file_output = wants_file_output(prompt) or website_request
    coding_request = website_request or any(
        marker in prompt.casefold() for marker in (
            "код", "программ", "python", "javascript", "typescript", "html",
            "css", "разработ", "debug", "кодинг", "programming", "code",
            "kod", "programmirleme", "programma",
        )
    )
    if website_request:
        system_prompt += """

РЕЖИМ ПРОФЕССИОНАЛЬНОЙ РАЗРАБОТКИ САЙТА:
Ты должен создать готовый работающий сайт, а не объяснять, как его сделать.
Верни только валидный JSON без Markdown:
{"message":"Краткое описание сайта","files":[
{"filename":"index.html","content":"полный HTML"},
{"filename":"styles.css","content":"полный адаптивный CSS"},
{"filename":"script.js","content":"полный JavaScript"},
{"filename":"README.txt","content":"как открыть сайт"}
]}
Всегда включай index.html и styles.css; script.js добавляй, если нужна интерактивность. Создай законченный адаптивный дизайн для телефона и компьютера, семантический HTML, современную типографику, аккуратные отступы, доступные контрасты, рабочую навигацию и кнопки. Все локальные ссылки должны совпадать с именами файлов. Не используй внешние библиотеки и платные API без необходимости. Если стиль не указан, выбери современный премиальный минимализм. Добавь реалистичный текст по теме, без lorem ipsum и заглушек. Все файлы должны быть полными и согласованными. Текст интерфейса сайта и README пиши на выбранном пользователем языке, если пользователь явно не попросил другой. Не возвращай инструкции вместо файлов.
"""
    if file_output:
        system_prompt += """

РЕЖИМ СОЗДАНИЯ ФАЙЛОВ:
Пользователь просит создать файл, сайт или проект. Верни ТОЛЬКО корректный JSON без Markdown и пояснений:
{"message":"Краткое описание результата","files":[{"filename":"index.html","content":"полное содержимое файла"}]}
Создавай реальные законченные файлы, а не инструкции по копированию кода. Для сайта следуй отдельному режиму профессиональной разработки выше и всегда включай необходимые HTML/CSS/JS файлы. Для нескольких файлов верни все файлы в одном JSON. Имена файлов должны быть безопасными, без путей и ../. Не обещай сохранить файл на устройстве пользователя — файл будет отправлен ему в Telegram.
"""
    if mode in TOOL_PROMPTS:
        system_prompt += "\n\nАКТИВНЫЙ ИНСТРУМЕНТ: " + TOOL_PROMPTS[mode]
        db.execute("DELETE FROM user_modes WHERE user_id=?", (user_id,))
        db.commit()

    # Nemotron 3.5 defaults to a reasoning phase, which slows the first visible token.
    # Disable it for ordinary chat; retain it for clearly complex tasks.
    deep_markers = (
        "докажи", "доказательство", "выведи формулу", "математ", "алгоритм",
        "сложн", "пошагово рассчитай", "проанализируй подробно", "найди ошибку",
        "отлад", "debug", "разработай", "архитектур", "оптимизируй код",
        "prove", "derive", "algorithm", "debug", "architecture", "optimize",
    )
    needs_deep_reasoning = len(prompt) > 700 or any(
        marker in prompt.casefold() for marker in deep_markers
    )
    model_row = db.execute("SELECT model FROM user_models WHERE user_id=?", (user_id,)).fetchone()
    selected_model = WEBSITE_MODEL if website_request else (model_row[0] if is_premium(user_id) and model_row else (AI_MODEL if (needs_deep_reasoning or coding_request) else AI_FAST_MODEL))
    # Purge previously saved non-chat models (for example video detectors).
    if model_row and not is_chat_model_id(model_row[0]):
        log.warning("Removing previously saved non-chat model %s for user %s", model_row[0], user_id)
        db.execute("DELETE FROM user_models WHERE user_id=?", (user_id,))
        db.commit()
        selected_model = WEBSITE_MODEL if website_request else AI_FAST_MODEL

    progress = await message.answer("⚡ <b>NEVVA AI готовит ответ…</b>")
    heartbeat = None
    try:
        # Keep the user informed during slow first-token latency from the provider.
        async def show_wait_status():
            statuses = [
                "🧠 <b>NEVVA AI обрабатывает запрос…</b>",
                "⚡ <b>Подготавливаю ответ…</b>",
                "✨ <b>Почти готово, формирую ответ…</b>",
            ]
            index = 0
            while True:
                await asyncio.sleep(6)
                try:
                    await progress.edit_text(statuses[index % len(statuses)])
                except Exception:
                    pass
                index += 1

        heartbeat = asyncio.create_task(show_wait_status())
        request_messages = [{"role": "system", "content": system_prompt}, *history]
        try:
            stream = await ai_client.chat.completions.create(
                model=selected_model,
                messages=request_messages,
                temperature=0.5,
                max_tokens=6000 if website_request else 3500 if file_output else 1800 if (needs_deep_reasoning or coding_request) else 900,
                stream=True,
                timeout=75.0,
            )
        except Exception as model_exc:
            # Website generation uses its own dedicated model, then falls back
            # to the configured main model and finally the fast model.
            fallback_models = [AI_MODEL, AI_FAST_MODEL] if website_request else [AI_FAST_MODEL]
            if model_row and selected_model == model_row[0] and not website_request:
                db.execute("DELETE FROM user_models WHERE user_id=?", (user_id,))
                db.commit()
            last_error = model_exc
            stream = None
            for fallback_model in dict.fromkeys(m for m in fallback_models if m and m != selected_model):
                try:
                    log.warning("Model %s failed; retrying with %s: %s", selected_model, fallback_model, last_error)
                    stream = await ai_client.chat.completions.create(
                        model=fallback_model,
                        messages=request_messages,
                        temperature=0.5,
                        max_tokens=6000 if website_request else 3500 if file_output else 1800 if coding_request else 900,
                        stream=True,
                        timeout=120.0 if website_request else 75.0,
                    )
                    log.info("Fallback model %s accepted for request", fallback_model)
                    break
                except Exception as fallback_exc:
                    last_error = fallback_exc
            if stream is None:
                raise last_error
        async def collect_text(response_stream):
            collected = []
            last_edit = asyncio.get_running_loop().time()
            async for chunk in response_stream:
                if not chunk.choices:
                    continue
                token = chunk.choices[0].delta.content
                # Some providers send non-text reasoning/tool chunks before the answer.
                if isinstance(token, str) and token:
                    collected.append(token)
                    if heartbeat and not heartbeat.done():
                        heartbeat.cancel()
                    now = asyncio.get_running_loop().time()
                    partial_text = "".join(collected)
                    if now - last_edit >= 0.8 and len(partial_text) < 3900:
                        try:
                            await progress.edit_text("<b>NEVVA AI</b> · ответ\\n\\n" + escape(partial_text))
                            last_edit = now
                        except TelegramBadRequest:
                            pass
            return "".join(collected).strip()

        answer = await collect_text(stream)
        # A provider may accept the request but finish the stream without any
        # text (for example, a reasoning-only or temporarily broken model).
        # Retry with configured chat models instead of showing an empty answer.
        if not answer:
            empty_fallbacks = [AI_MODEL, AI_FAST_MODEL]
            if website_request:
                empty_fallbacks = [AI_MODEL, AI_FAST_MODEL]
            last_error = None
            for fallback_model in dict.fromkeys(
                model for model in empty_fallbacks
                if model and model != selected_model
            ):
                try:
                    log.warning(
                        "Model %s returned an empty stream; retrying with %s",
                        selected_model, fallback_model,
                    )
                    fallback_stream = await ai_client.chat.completions.create(
                        model=fallback_model,
                        messages=request_messages,
                        temperature=0.5,
                        max_tokens=6000 if website_request else 3500 if file_output else 1800 if coding_request else 900,
                        stream=True,
                        timeout=120.0 if website_request else 75.0,
                    )
                    answer = await collect_text(fallback_stream)
                    if answer:
                        log.info("Empty-response fallback succeeded with %s", fallback_model)
                        break
                except Exception as fallback_exc:
                    last_error = fallback_exc
                    log.exception("Empty-response fallback failed for model %s", fallback_model)
            if not answer:
                if last_error:
                    raise last_error
                raise RuntimeError(
                    "Выбранная модель и резервные модели завершили ответ без текста. "
                    "Проверь AI_MODEL и AI_FAST_MODEL в Railway Variables."
                )
        if heartbeat and not heartbeat.done():
            heartbeat.cancel()
            heartbeat = None
        if file_output:
            generated = parse_generated_files(answer, allow_plain_text=True)
            if generated:
                description, files = generated
                db.execute("INSERT INTO chat_history(user_id,role,content) VALUES(?,?,?)", (user_id, "assistant", description))
                db.commit()
                try:
                    await progress.edit_text("✅ <b>" + escape(description) + "</b>\n\n📎 Отправляю готовый файл…")
                except TelegramBadRequest:
                    pass
                await send_generated_files(message, files)
                await message.answer(f"📊 Осталось запросов: <b>{quota_display(user_id)}</b>")
                return
            answer = "⚠️ Не получилось собрать файл в готовый формат. Попробуй уточнить название файла и что в нём должно быть."
        db.execute("INSERT INTO chat_history(user_id,role,content) VALUES(?,?,?)", (user_id, "assistant", answer))
        db.commit()
        try:
            await progress.edit_text(escape(answer[:4000]) + f"\n\n<i>Осталось запросов: {quota_display(user_id)}</i>")
        except TelegramBadRequest:
            await message.answer(answer[:4000])
        for offset in range(4000, len(answer), 4000):
            await message.answer(answer[offset:offset + 4000])
    except Exception as exc:
        if heartbeat and not heartbeat.done():
            heartbeat.cancel()
        log.exception("AI response failed")
        try:
            await progress.edit_text("<b>Не удалось получить ответ от AI-сервиса.</b>\n<code>" + escape((type(exc).__name__ + ": " + str(exc))[:700]) + "</code>")
        except Exception:
            pass
        await message.answer("Причина ошибки показана выше. Если проблема повторится, отправь владельцу этот текст ошибки без API-ключей.")



def is_chat_model_id(model: str) -> bool:
    """Exclude model families that are not intended for chat completions."""
    value = model.casefold()
    non_chat_markers = (
        "embed", "embedding", "rerank", "re-rank", "ranker", "nvclip",
        "clip-", "whisper", "parakeet", "tts", "asr", "transcribe",
        "guard", "safety", "pii", "classifier", "reward", "critic",
        "llava-critic", "cosmos-predict", "video-detector", "synthetic-video",
        "text-to-video", "image-to-video", "video-generation", "image-generation",
        "stable-diffusion", "flux-", "sdxl", "segmentation", "depth-estimation",
        "object-detection", "image-classification", "ocr", "optical-flow",
        "speech-", "audio-", "musicgen", "imagen", "vila-", "nvila-",
    )
    return bool(value) and not any(marker in value for marker in non_chat_markers)


def _switch_to_official_nvidia_client():
    """Recover from a stale/custom NVIDIA base URL and use NVIDIA's canonical endpoint."""
    global ai_client, AI_BASE_URL
    if not AI_API_KEY:
        raise RuntimeError("AI_API_KEY не настроен.")
    canonical = "https://integrate.api.nvidia.com/v1"
    if AI_BASE_URL.rstrip("/") != canonical:
        ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=canonical)
        AI_BASE_URL = canonical
        log.warning("AI_BASE_URL returned 404; switched to NVIDIA's canonical endpoint")
    return ai_client


async def verify_chat_model(model: str):
    """Verify a model; retry a 404 once against NVIDIA's canonical API endpoint."""
    if ai_client is None:
        raise RuntimeError("AI_API_KEY не настроен.")
    try:
        result = await ai_client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Reply with OK."}],
            max_tokens=8,
            temperature=0,
            stream=False,
            timeout=35.0,
        )
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        if status == 404 and "nvidia" in AI_BASE_URL.casefold():
            try:
                fallback_client = _switch_to_official_nvidia_client()
                result = await fallback_client.chat.completions.create(
                    model=model,
                    messages=[{"role": "user", "content": "Reply with OK."}],
                    max_tokens=8,
                    temperature=0,
                    stream=False,
                    timeout=35.0,
                )
            except Exception as retry_exc:
                retry_status = getattr(retry_exc, "status_code", None)
                retry_body = getattr(retry_exc, "body", None)
                raise RuntimeError(
                    f"NVIDIA вернул HTTP {retry_status or 404} даже на официальном адресе "
                    f"https://integrate.api.nvidia.com/v1: {str(retry_body or retry_exc)[:350]}"
                ) from retry_exc
        else:
            body = getattr(exc, "body", None)
            detail = str(body if body is not None else exc)[:450]
            if status:
                raise RuntimeError(
                    f"Провайдер отклонил модель через AI_BASE_URL (HTTP {status}): {detail}"
                ) from exc
            raise RuntimeError(f"Не удалось проверить модель: {detail}") from exc
    if not getattr(result, "choices", None):
        raise RuntimeError("Модель не вернула ответ через Chat Completions.")


async def fetch_available_models():
    if ai_client is None:
        raise RuntimeError("AI_API_KEY не настроен")
    try:
        payload = await ai_client.models.list()
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        if status == 404 and "nvidia" in AI_BASE_URL.casefold():
            try:
                payload = await _switch_to_official_nvidia_client().models.list()
            except Exception as retry_exc:
                retry_status = getattr(retry_exc, "status_code", None)
                retry_body = getattr(retry_exc, "body", None)
                raise RuntimeError(
                    f"Не удалось получить каталог даже с официального NVIDIA API "
                    f"(HTTP {retry_status or 404}): {str(retry_body or retry_exc)[:350]}"
                ) from retry_exc
        else:
            detail = str(getattr(exc, "body", None) or exc)[:450]
            raise RuntimeError(
                f"Не удалось получить список моделей через AI_BASE_URL"
                + (f" (HTTP {status})" if status else "")
                + f": {detail}"
            ) from exc
    # Provider catalogs may include embeddings, ranking and safety models.
    # Actual Chat Completions compatibility is checked before saving a choice.
    return sorted({
        item.id for item in payload.data
        if getattr(item, "id", None) and is_chat_model_id(item.id)
    })


def code_model_indices():
    markers = ("coder", "code", "coding", "deepseek", "qwen")
    return [i for i, model in enumerate(AVAILABLE_MODELS) if any(x in model.casefold() for x in markers)]

def code_models_keyboard():
    kb = InlineKeyboardBuilder()
    indices = code_model_indices()
    for index in indices[:20]:
        kb.row(InlineKeyboardButton(text=AVAILABLE_MODELS[index][:60], callback_data=f"setmodel:{index}"))
    if not indices:
        kb.row(InlineKeyboardButton(text="Открыть все доступные модели", callback_data="models"))
    kb.row(InlineKeyboardButton(text="‹ Назад к моделям", callback_data="models"))
    return kb.as_markup()

async def send_code_models_menu(message: Message, user_id: int):
    global AVAILABLE_MODELS
    if not is_premium(user_id):
        await message.answer("Категория моделей для программирования доступна в Premium.")
        return
    try:
        if not AVAILABLE_MODELS:
            AVAILABLE_MODELS = await fetch_available_models()
        indices = code_model_indices()
        if not indices:
            await message.answer(
                "В каталоге провайдера сейчас нет моделей, явно обозначенных как специализированные для кода. "
                "Для задач программирования NEVVA AI использует основную модель AI_MODEL. "
                "Можно открыть общий список и проверить другие модели.",
                reply_markup=code_models_keyboard(),
            )
            return
        await message.answer(
            "◆ <b>КОД И РАЗРАБОТКА</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            "Здесь показаны доступные чат-модели с названиями, указывающими на специализацию или ориентацию на программирование. "
            "Совместимость проверяется перед сохранением. Для сложных задач также используется основная модель AI_MODEL.",
            reply_markup=code_models_keyboard(),
        )
    except Exception as exc:
        log.warning("Could not load coding models: %s", exc)
        await message.answer("Не удалось загрузить модели для программирования. Проверь доступ к каталогу моделей провайдера.")

@router.callback_query(F.data == "codemodels")
async def code_models_callback(callback: CallbackQuery):
    await send_code_models_menu(callback.message, callback.from_user.id)
    await callback.answer()

def models_keyboard(offset: int = 0):
    kb = InlineKeyboardBuilder()
    page_size = 15
    for index, model in enumerate(AVAILABLE_MODELS[offset:offset + page_size], start=offset):
        kb.row(InlineKeyboardButton(text=model[:60], callback_data=f"setmodel:{index}"))
    nav = []
    if offset > 0:
        nav.append(InlineKeyboardButton(text="← Назад", callback_data=f"models_page:{max(0, offset-page_size)}"))
    if offset + page_size < len(AVAILABLE_MODELS):
        nav.append(InlineKeyboardButton(text="Далее →", callback_data=f"models_page:{offset+page_size}"))
    if nav:
        kb.row(*nav)
    kb.row(InlineKeyboardButton(text="◆ Код и разработка", callback_data="codemodels"))
    kb.row(InlineKeyboardButton(text="Обновить список", callback_data="models"))
    return kb.as_markup()


async def send_models_menu(message: Message, user_id: int, offset: int = 0, refresh: bool = True):
    global AVAILABLE_MODELS
    if not is_premium(user_id):
        await message.answer("Выбор моделей доступен в Premium.")
        return
    try:
        if refresh or not AVAILABLE_MODELS:
            AVAILABLE_MODELS = await fetch_available_models()
        if not AVAILABLE_MODELS:
            await message.answer("Провайдер не вернул список моделей для этого API-ключа.")
            return
        row = db.execute("SELECT model FROM user_models WHERE user_id=?", (user_id,)).fetchone()
        current = row[0] if row else "Автовыбор"
        await message.answer(
            "⚙ <b>ВЫБОР AI-МОДЕЛИ</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            f"Текущая модель: <code>{escape(current)}</code>\n"
            f"Доступно в API: <b>{len(AVAILABLE_MODELS)}</b>\n\n"
            "Выбери модель. Фактический доступ зависит от прав и лимитов провайдера.",
            reply_markup=models_keyboard(offset),
        )
    except Exception as exc:
        log.warning("Model discovery failed: %s", exc)
        await message.answer("Не удалось получить список моделей. Проверь API-ключ и поддержку /models у провайдера.")


@router.callback_query(F.data == "models")
async def models_callback(callback: CallbackQuery):
    await send_models_menu(callback.message, callback.from_user.id)
    await callback.answer()


@router.callback_query(F.data.startswith("models_page:"))
async def models_page_callback(callback: CallbackQuery):
    try:
        offset = max(0, int(callback.data.split(":", 1)[1]))
        await send_models_menu(callback.message, callback.from_user.id, offset, refresh=False)
    except ValueError:
        await callback.answer("Некорректная страница.", show_alert=True)
        return
    await callback.answer()


@router.callback_query(F.data.startswith("setmodel:"))
async def set_model_callback(callback: CallbackQuery):
    if not is_premium(callback.from_user.id):
        await callback.answer("Выбор модели доступен только в Premium.", show_alert=True)
        return
    try:
        model = AVAILABLE_MODELS[int(callback.data.split(":", 1)[1])]
    except (ValueError, IndexError):
        await callback.answer("Список моделей устарел. Открой его заново.", show_alert=True)
        return
    await callback.answer("Проверяю совместимость модели…")
    try:
        await verify_chat_model(model)
    except Exception as exc:
        log.warning("Rejected non-chat or unavailable model %s: %s", model, exc)
        await callback.message.answer(
            "⚠️ Эта модель не прошла проверку NVIDIA Chat Completions и не будет сохранена.\n"
            "<code>" + escape(str(exc)[:500]) + "</code>\n\n"
            "Выбери другую модель из списка."
        )
        return
    db.execute("INSERT INTO user_models(user_id,model) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET model=excluded.model", (callback.from_user.id, model))
    db.commit()
    await callback.message.answer(f"✓ Модель проверена и выбрана: <code>{escape(model)}</code>.")


@router.message(Command("models"))
async def models_command(message: Message):
    await send_models_menu(message, message.from_user.id)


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
    until = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    db.execute(
        "CREATE TABLE IF NOT EXISTS premium_access (user_id INTEGER PRIMARY KEY, expires_at TEXT NOT NULL)"
    )
    db.execute(
        "INSERT INTO premium_access(user_id,expires_at) VALUES(?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET expires_at=excluded.expires_at",
        (target_id, until),
    )
    db.execute("INSERT INTO premium_usage(user_id,count) VALUES(?,0) ON CONFLICT(user_id) DO UPDATE SET count=0", (target_id,))
    db.commit()
    await message.answer(f"💎 Premium выдан пользователю <code>{target_id}</code> на 3 дня · 20 000 запросов всего на 3 дня.")
    try:
        await bot.send_message(target_id, "💎 <b>NEVVA PREMIUM активирован на 3 дня!\nЛимит: 20 000 запросов всего на 3 дня. Модели — в меню Premium.</b>")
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

@router.message(F.text.in_({
    "Начать диалог", "AI-инструменты", "Создать мультфильм", "Мой профиль", "Premium", "Тарифы", "Помощь",
    "● Начать диалог", "◼ AI-инструменты", "◆ Создать мультфильм", "● Мой профиль", "◆ Premium", "◼ Сменить модель", "● Тарифы", "◼ Помощь", "◾️ Код и разработка", "⚙️ Язык / Language / Dil",
    "Начать диалог", "🧰 AI-инструменты", "Мой профиль", "Premium", "Тарифы", "Помощь",
    "◈ Купить", "◈ Баланс", "Установить", "Устройства",
    "Инструкции", "Поддержка", "Рефералы", "Подарки",
    "Новости", "Веб-сайт", "Личный кабинет",
    "✦ Начать общение", "◈ AI-инструменты",
    "Chat", "AI tools", "Create cartoon", "My profile", "Change model", "Code & development", "Language", "Plans", "Help",
    "Söhbet", "AI gurallary", "Multfilm döret", "Profilim", "Modeli üýtget", "Kod we işläp düzmek", "Dil", "Tarifler", "Kömek",
}))
async def menu_button(message: Message):
    text = message.text
    user_id = message.from_user.id
    language = get_language(user_id)
    aliases = {
        "en": {
            "Chat": "Начать диалог", "AI tools": "AI-инструменты",
            "Create cartoon": "Создать мультфильм", "My profile": "Мой профиль",
            "Change model": "◼ Сменить модель", "Code & development": "◾️ Код и разработка",
            "Language": "⚙️ Язык / Language / Dil", "Plans": "Тарифы", "Help": "Помощь",
        },
        "tk": {
            "Söhbet": "Начать диалог", "AI gurallary": "AI-инструменты",
            "Multfilm döret": "Создать мультфильм", "Profilim": "Мой профиль",
            "Modeli üýtget": "◼ Сменить модель", "Kod we işläp düzmek": "◾️ Код и разработка",
            "Dil": "⚙️ Язык / Language / Dil", "Tarifler": "Тарифы", "Kömek": "Помощь",
        },
    }
    text = aliases.get(language, {}).get(text, text)
    user_id = message.from_user.id
    premium = is_premium(user_id)
    if text in ("Тарифы", "◈ Купить", "💳 Тарифы", "● Тарифы"):
        await show(message, plans_text, plans_keyboard)
    elif text in ("Мой профиль", "◈ Баланс", "Личный кабинет", "👤 Мой профиль", "● Мой профиль"):
        await message.answer(profile_text(user_id, premium))
    elif text in ("Начать диалог", "✦ Начать общение", "💬 Начать диалог", "● Начать диалог"):
        await message.answer(
            "💬 <b>NEVVA AI · ДИАЛОГ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "✍️ Напиши вопрос или опиши задачу обычным сообщением.\n"
            "💡 Я помогу с текстами, анализом, кодом, расчётами, обучением и идеями.\n\n"
            "🧹 <i>/reset — очистить историю диалога.</i>"
        )
    elif text in ("Создать мультфильм", "◆ Создать мультфильм"):
        PENDING_CARTOON_PROMPTS.add(user_id)
        await message.answer(
            "<b>СОЗДАНИЕ МУЛЬТФИЛЬМА</b>\\n━━━━━━━━━━━━━━━━━━━━\\nОпиши историю, героев и желаемый стиль. Я подготовлю режиссёрский prompt и отправлю задачу в видеомодель Runway для создания настоящего анимационного видео длительностью около 15 секунд.\\n\\nВажно: генерация использует платные кредиты Runway. Если кредитов недостаточно, бот честно сообщит об этом и не пришлёт вместо мультфильма схематичную заставку.\\n\\nОтправь описание мультфильма следующим сообщением."
        )
    elif text in ("AI-инструменты", "◈ AI-инструменты", "🧰 AI-инструменты", "◼ AI-инструменты"):
        await message.answer(
            "🧰 <b>NEVVA AI · 522 ИНСТРУМЕНТА</b>\n"
            "🧭 Выбери направление, затем отправь задачу или материал.",
            reply_markup=tools_keyboard(0),
        )
    elif text in ("Помощь", "Инструкции", "❔ Помощь", "◼ Помощь"):
        await help_command(message)
    elif text in ("Premium", "💎 Premium", "◆ Premium"):
        await show(message, premium_text, premium_keyboard)
    elif text == "◼ Сменить модель":
        await send_models_menu(message, user_id)
    elif text == "◾️ Код и разработка":
        await send_code_models_menu(message, user_id)
    elif text == "⚙️ Язык / Language / Dil":
        await language_command(message)
    elif text == "Поддержка":
        if SUPPORT_URL:
            await message.answer(f"💬 <a href=\"{escape(SUPPORT_URL)}\">Открыть поддержку</a>")
        else:
            await message.answer("💬 Напишите свой вопрос здесь — NEVVA AI постарается помочь.")
    elif text == "Установить":
        if WEBAPP_URL:
            await message.answer(f"📥 <a href=\"{escape(WEBAPP_URL)}\">Открыть приложение NEVVA AI</a>")
        else:
            await message.answer("📥 Ссылка на установку пока не настроена.")
    elif text == "Веб-сайт":
        if WEBAPP_URL:
            await message.answer(f"🌐 <a href=\"{escape(WEBAPP_URL)}\">Открыть сайт NEVVA AI</a>")
        else:
            await message.answer("🌐 Адрес сайта пока не настроен.")
    elif text == "Устройства":
        await message.answer("📱 Управление привязанными устройствами пока не подключено.")
    elif text == "Рефералы":
        await message.answer("🏆 Реферальная программа пока не подключена.")
    elif text == "Подарки":
        await message.answer("🎁 Раздел подарков скоро появится.")
    elif text == "Новости":
        if CHANNEL_URL:
            await message.answer(f"📰 <a href=\"{escape(CHANNEL_URL)}\">Новости NEVVA AI</a>")
        else:
            await message.answer("📰 Канал новостей пока не настроен.")

@router.message()
async def unknown_message(message: Message):
    if message.text and not message.text.startswith("/"):
        user_id = message.from_user.id
        if user_id in PENDING_CARTOON_PROMPTS:
            PENDING_CARTOON_PROMPTS.discard(user_id)
            await generate_runway_video(message, message.text.strip())
            return
        save_user(user_id, message.from_user.first_name or "друг")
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
