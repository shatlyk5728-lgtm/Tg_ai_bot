"""NEVVA AI interface strings: Russian, English and Turkmen."""

RU = {
    "language_name": "Русский",
    "language_prompt": "Выберите язык интерфейса:",
    "welcome_title": "NEVVA AI",
    "welcome_subtitle": "Ваш интеллектуальный помощник для работы, знаний и идей.",
    "welcome_features": ("Диалог и поиск", "Инструменты для работы и творчества", "Код, сайты и готовые файлы", "Фото, видео и голос"),
    "chat": "Начать диалог",
    "tools": "AI-инструменты",
    "profile": "Мой профиль",
    "premium": "Premium",
    "models": "Сменить модель",
    "coding_models": "Код и разработка",
    "language": "Язык",
    "plans": "Тарифы",
    "help": "Помощь",
    "try_free": "◆ Попробовать бесплатно",
    "back": "‹ Назад",
    "menu": "⌂ Меню",
}
EN = {
    "language_name": "English",
    "language_prompt": "Choose your interface language:",
    "welcome_title": "NEVVA AI",
    "welcome_subtitle": "Your intelligent assistant for work, knowledge and ideas.",
    "welcome_features": ("Chat and research", "Tools for work and creativity", "Code, websites and project files", "Photo, video and voice"),
    "chat": "Chat",
    "tools": "AI tools",
    "profile": "My profile",
    "premium": "Premium",
    "models": "Change model",
    "coding_models": "Code & development",
    "language": "Language",
    "plans": "Plans",
    "help": "Help",
    "try_free": "◆ Try for free",
    "back": "‹ Back",
    "menu": "⌂ Menu",
}
TK = {
    "language_name": "Türkmençe",
    "language_prompt": "Interfeýs dilini saýlaň:",
    "welcome_title": "NEVVA AI",
    "welcome_subtitle": "Iş, bilim we döredijilik üçin akylly kömekçiňiz.",
    "welcome_features": ("Söhbet we gözleg", "Iş we döredijilik gurallary", "Kod, web sahypalar we taýýar faýllar", "Surat, wideo we ses"),
    "chat": "Söhbet",
    "tools": "AI gurallary",
    "profile": "Profilim",
    "premium": "Premium",
    "models": "Modeli üýtget",
    "coding_models": "Kod we işläp düzmek",
    "language": "Dil",
    "plans": "Tarifler",
    "help": "Kömek",
    "try_free": "◆ Mugt synap görüň",
    "back": "‹ Yza",
    "menu": "⌂ Menýu",
}

def get_texts(language: str = "ru") -> dict:
    code = (language or "ru").lower()
    if code.startswith("en"):
        return EN
    if code.startswith("tk") or code.startswith("tkm"):
        return TK
    return RU
