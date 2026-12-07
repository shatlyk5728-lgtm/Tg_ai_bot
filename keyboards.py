"""Общие клавиатурные фабрики. Доменные клавиатуры переносятся поэтапно."""
from aiogram.types import InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton

def main_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="Новый чат"), KeyboardButton(text="Меню"), KeyboardButton(text="Premium")]], resize_keyboard=True, input_field_placeholder="Сообщение для NEVVA AI…")
