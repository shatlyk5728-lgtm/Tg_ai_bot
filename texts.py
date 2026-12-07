"""Тексты интерфейса NEVVA AI на русском и английском."""
RU = {
    "welcome_title": "NEVVA AI",
    "welcome_subtitle": "Ваш интеллектуальный помощник для работы, знаний и идей.",
    "welcome_features": ("Диалог и интеллектуальный поиск", "Инструменты для работы и творчества", "Фото, видео и голос", "Расширенные возможности Premium"),
    "try_free": "◆ Попробовать бесплатно",
    "back": "‹ Назад",
    "menu": "⌂ Меню",
}
EN = {
    "welcome_title": "NEVVA AI",
    "welcome_subtitle": "Your intelligent assistant for work, knowledge and ideas.",
    "welcome_features": ("AI chat and research", "Tools for work and creativity", "Photo, video and voice", "Advanced Premium features"),
    "try_free": "◆ Try for free",
    "back": "‹ Back",
    "menu": "⌂ Menu",
}
def get_texts(language: str = "ru") -> dict:
    return EN if (language or "").lower().startswith("en") else RU
